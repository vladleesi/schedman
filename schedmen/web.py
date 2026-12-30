"""The HTTP side. Every address except sign-in, health and signed picture links needs the owner's session."""
import gzip
import hashlib
import ipaddress
import json
import logging
import re
import secrets
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlencode

import httpx
from flask import Flask, Response, g, redirect, request, send_file
from itsdangerous import BadData, BadSignature, URLSafeTimedSerializer
from werkzeug.exceptions import HTTPException

from . import __version__, auth, link, media, ops, posts, rules
from .networks import Networks, RemoteError, Skew
from .store import Lock, Problem, Store, audit, first, get_meta, one, require, rows, set_meta, uid
from .worker import Worker

JSON_BYTES = 256_000
YEAR = 365*86400
PAGES = ("today", "updates", "calendar", "posts", "results", "drafts", "write", "accounts", "link", "settings",
         "x-prices", "welcome")
TYPES = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".woff2": "font/woff2",
         ".html": "text/html", ".txt": "text/plain", ".webmanifest": "application/manifest+json"}
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; media-src 'self' blob:; "
          "font-src 'self'; connect-src 'self'; manifest-src 'self'; form-action 'self'; base-uri 'none'; "
          "frame-ancestors 'none'; require-trusted-types-for 'script'; trusted-types 'none'")


@dataclass
class Config:
    folder: Path
    key: bytes
    origin: str = "http://127.0.0.1:8787"
    practice: bool = False
    proxy: bool = False
    upload: int = 200*rules.MB
    backups: Path | None = None
    keep: int = 7
    hour: int = 3
    extra: dict = field(default_factory=dict)


def load_static(folder):
    """Read every page file once, compress it, and name the set by its content so browsers may keep it forever."""
    files, stamp = {}, hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            name, body = path.relative_to(folder).as_posix(), path.read_bytes()
            stamp.update(name.encode()+b"\0"+body)
            packed = gzip.compress(body, 9, mtime=0) if path.suffix not in (".woff2",) else None
            files[name] = (body, packed, TYPES.get(path.suffix, "application/octet-stream"))
    return files, stamp.hexdigest()[:16]


def device_name(agent):
    kind = "a phone" if re.search(r"Mobi|Android|iPhone", agent) else "a tablet" if "iPad" in agent else "a computer"
    browser = next((name for mark, name in (("Edg", "Edge"), ("Firefox", "Firefox"), ("Chrome", "Chrome"),
                                            ("Safari", "Safari")) if mark in agent), "")
    return f"{browser} on {kind}" if browser else kind


def create(config):
    """Build the app. `app.extensions` holds the store, worker and lock for the caller to run and close."""
    local = re.fullmatch(r"http://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?", config.origin)
    if not local and not re.fullmatch(r"https://[^/\s]+", config.origin):
        raise SystemExit("SCHEDMEN_ORIGIN must start with https://, for example https://schedmen.example.com.")
    store = Store(config.folder, config.key, config.practice)
    signer = URLSafeTimedSerializer(store.signing, salt="picture")
    devices = URLSafeTimedSerializer(store.signing, salt="device")
    worker = Worker(store, Networks(store, config.origin, signer))
    lock = Lock(store.folder/"lock")
    backups = config.backups or store.folder/"backups"
    app = Flask(__name__, static_folder=None)
    app.json.sort_keys = False
    app.config["MAX_CONTENT_LENGTH"] = media.PIECE
    app.extensions.update(store=store, worker=worker, lock=lock, keeper=ops.Keeper(
        store, backups, config.keep, config.hour))
    files, build = load_static(Path(__file__).with_name("static"))
    index = files["index.html"][0].decode().replace("{{build}}", build).encode()
    secure = config.origin.startswith("https://")
    cookie = "__Host-schedmen" if secure else "schedmen"
    host = config.origin.split("//")[1]
    zones_ok = rules.zone
    failures = {"count": 0}

    def address():
        """The visitor's address. The proxy's word counts only when the owner said there is one."""
        forwarded = request.headers.get("X-Forwarded-For", "") if config.proxy else ""
        given = (forwarded.rsplit(",", 1)[-1].strip() or request.remote_addr or "?")[:64]
        try:
            found = ipaddress.ip_address(given)
        except ValueError:
            return given
        # One IPv6 customer gets at least 2^64 addresses, so the whole block counts as one visitor.
        return str(ipaddress.ip_network(f"{given}/64", strict=False)) if found.version == 6 else given

    @app.before_request
    def gate():
        if request.endpoint == "health":
            return
        require(request.host == host, "Open Schedmen at its own address.", 421)
        if request.method not in ("GET", "HEAD"):
            require(request.headers.get("Origin") == config.origin and request.headers.get("X-Schedmen") == "1"
                    and request.headers.get("Sec-Fetch-Site", "same-origin") == "same-origin",
                    "This request came from another page.", 403)
            if request.endpoint != "add_piece":
                require(request.content_length is not None and request.content_length <= JSON_BYTES,
                        "This is too much at once.", 413)
                g.body = request.get_json()
                require(isinstance(g.body, dict))
        if request.endpoint in ("page", "static_file", "asset", "sign_in", "setup"):
            return
        g.session = auth.session(store, request.cookies.get(cookie))
        if not g.session:
            with store.read() as db:
                raise Problem("Sign in again.", 401, "signed out" if auth.claimed(db) else "setup")
        g.user = g.session["user"]
        g.device = device_name(request.headers.get("User-Agent", ""))
        if request.method != "GET" or request.endpoint == "network_return":
            require(lock.held, "Another Schedmen is running. This one is waiting.", 503, "second")

    @app.after_request
    def protect(response):
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.update({
            "Content-Security-Policy": POLICY, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY", "Cross-Origin-Opener-Policy": "same-origin",
            "Cross-Origin-Resource-Policy": "cross-origin" if request.endpoint == "asset" else "same-origin",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()"})
        if secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if (response.mimetype == "application/json" and (response.content_length or 0) > 2000
                and "gzip" in request.headers.get("Accept-Encoding", "")):
            response.set_data(gzip.compress(response.get_data(), 5, mtime=0))
            response.headers["Content-Encoding"] = "gzip"
            response.headers["Vary"] = "Accept-Encoding"
        return response

    @app.errorhandler(Exception)
    def failed(exc):
        if isinstance(exc, Problem):
            return {"error": str(exc), "kind": exc.kind, **exc.more}, exc.status
        if isinstance(exc, HTTPException):
            return {"error": "That didn’t work. Reload the page.", "kind": ""}, exc.code or 500
        if isinstance(exc, RemoteError):
            words = {"slow": "The network asks us to wait a little. Try again in a few minutes.",
                     "down": "The network isn’t working right now. Try again in a few minutes.",
                     "signin": "The network didn’t accept this. Check it and try again."}
            return {"error": words.get(exc.meaning, "The network said no. "+exc.words), "kind": exc.meaning}, 502
        if isinstance(exc, httpx.HTTPError):
            return {"error": "We couldn’t reach the network. Try again in a few minutes.", "kind": "down"}, 502
        if isinstance(exc, (KeyError, TypeError, ValueError, AttributeError)):
            return {"error": "That request doesn’t look right. Reload the page.", "kind": "bad"}, 400
        failures["count"] += 1
        number = secrets.token_hex(2).upper()
        logging.error("Error %s in %s: %s", number, request.endpoint, type(exc).__name__)
        return {"error": f"It’s us, not you. Your posts are safe. Error {number}.", "kind": "broken", "number": number}, 500

    # Pages and files

    @app.get("/", defaults={"path": ""})
    @app.get("/<path:path>")
    def page(path):
        known = path == "" or path.split("/")[0] in PAGES
        # The browser fetches the screen's own script early instead of finding out about it later.
        name = path.split("/")[0]
        script = {"x-prices": "prices"}.get(name, name) if f"{name}.js" in files or name == "x-prices" else "today"
        return Response(index.replace(b"{{page}}", script.encode()), 200 if known else 404, mimetype="text/html")

    @app.get("/s/<version>/<path:name>")
    def static_file(version, name):
        require(name in files, "Not found.", 404)
        body, packed, kind = files[name]
        zipped = packed and "gzip" in request.headers.get("Accept-Encoding", "")
        response = Response(packed if zipped else body, mimetype=kind)
        if zipped:
            response.headers["Content-Encoding"] = "gzip"
        response.headers["Vary"] = "Accept-Encoding"
        if version == build:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response

    @app.get("/health")
    def health():
        """200 while the dispatcher is alive. A second copy that waits for the lock is healthy too."""
        with store.read() as db:
            get_meta(db, "schema")
        alive = not lock.held or (worker.pulse is not None and time.monotonic()-worker.pulse < 30)
        return {"ok": alive}, 200 if alive else 503

    @app.get("/asset/<signed>")
    def asset(signed):
        """A picture for a network to fetch. The address is signed and works for six hours."""
        try:
            key, name = signer.loads(signed, max_age=6*3600)
        except BadSignature as exc:
            raise Problem("Not found.", 404) from exc
        with store.read() as db:
            row = one(db, "SELECT * FROM media WHERE id=?", key)
        path, mime = media.variant(store, row, name)
        return send_file(path, mime, conditional=True, max_age=0)

    # Signing in

    def welcome(token):
        response = app.json.response({})
        response.set_cookie(cookie, token, secure=secure, httponly=True, samesite="Lax", max_age=auth.ABSOLUTE, path="/")
        response.set_cookie(cookie+"-device", devices.dumps(known_device() or uid()), secure=secure, httponly=True,
                            samesite="Strict", max_age=YEAR, path="/")
        return response

    def known_device():
        """A device that signed in before. It opens nothing, it only keeps strangers from using up its tries."""
        try:
            return devices.loads(request.cookies.get(cookie+"-device", ""), max_age=YEAR)
        except BadData:
            return None

    @app.post("/api/setup")
    def setup():
        require(lock.held, "Another Schedmen is running. This one is waiting.", 503, "second")
        return welcome(auth.setup(store, g.body, address(), device_name(request.headers.get("User-Agent", ""))))

    @app.post("/api/sign-in")
    def sign_in():
        known = known_device()
        return welcome(auth.sign_in(store, g.body, known or address(),
                                    device_name(request.headers.get("User-Agent", "")), bool(known)))

    @app.post("/api/sign-out")
    def sign_out():
        rules.fields(g.body, "others")
        with store.write() as db:
            if g.body.get("others"):
                db.execute("DELETE FROM sessions WHERE user=? AND id!=?", (g.user, g.session["id"]))
                audit(db, "other devices signed out")
                return {}
            db.execute("DELETE FROM sessions WHERE id=?", (g.session["id"],))
        response = app.json.response({})
        response.delete_cookie(cookie, secure=secure, httponly=True, samesite="Lax", path="/")
        return response

    @app.post("/api/password")
    def change_password():
        auth.change_password(store, g.session, g.body, address())
        return {}

    # Reading

    def alerts(db):
        """Things about the computer Schedmen runs on that need the owner."""
        found = []
        if not lock.held:
            found.append({"kind": "second"})
        if get_meta(db, "posting", "on") != "on":
            made = get_meta(db, "restored")
            found.append({"kind": "off", "restored": int(made) if made else None})
        if worker.clock.trouble:
            found.append({"kind": "clock", "seconds": round(Skew.value, 1), "stopped": not worker.clock.safe()})
        if get_meta(db, "backup_error"):
            last = float(get_meta(db, "backup", 0))
            if time.time()-last > 2*86400:
                found.append({"kind": "backup", "why": get_meta(db, "backup_error"), "last": last or None})
        if ops.space(store) < .1:
            old = [row for row in media.unused(db, time.time()-86400)]
            found.append({"kind": "space", "unused": len(old)})
        return found

    def is_set_up(db, network):
        return not rules.NETWORKS[network]["setup"] or config.practice or bool(
            first(db, "SELECT 1 FROM apps WHERE network=?", network))

    @app.get("/api/me")
    def me():
        with store.read() as db:
            profiles = rows(db, """SELECT id,name,about,zone,late,hidden FROM profiles WHERE user=?
                                   ORDER BY hidden,created,id""", g.user)
            accounts = rows(db, """SELECT a.id,a.profile,a.network,a.handle,a.name,a.health,a.zone,a.expires,
                (SELECT count(*) FROM publications j WHERE j.account=a.id AND j.state IN ('scheduled','retry','preparing',
                'paused','blocked')) AS planned,(SELECT count(*) FROM publications j WHERE j.account=a.id AND
                j.state='blocked') AS held FROM accounts a JOIN profiles f ON f.id=a.profile WHERE f.user=?
                AND (a.health!='unlinked' OR EXISTS(SELECT 1 FROM publications j WHERE j.account=a.id AND j.state='blocked'))
                ORDER BY a.created,a.id""", g.user)
            return dict(
                email=g.session["email"], profiles=profiles, accounts=accounts, practice=config.practice,
                networks={name: dict(name=rule["name"], limit=rule["limit"], bytes=rule.get("bytes"),
                                     images=min(rule["images"], rules.MAX_MEDIA), image=rule["image"], video=rule["video"],
                                     seconds=rule["seconds"], ready=is_set_up(db, name), needs=rule["setup"])
                          for name, rule in rules.NETWORKS.items()},
                limits=dict(text=rules.MAX_TEXT, alt=rules.MAX_ALT, media=rules.MAX_MEDIA, upload=config.upload,
                            image=media.IMAGE_BYTES, piece=media.PIECE, json=JSON_BYTES),
                money=dict(plain=rules.PRICE, link=rules.PRICE_LINK, alt=rules.PRICE_ALT, cap=posts.cap(db),
                           spent=posts.spent(db), planned=posts.promised(db, posts.month())),
                unread=db.execute("SELECT count(*) FROM notices WHERE read=0").fetchone()[0],
                alerts=alerts(db), version=store.version, now=time.time())

    @app.get("/api/pulse")
    def pulse():
        """A tiny answer the open page asks for every few seconds to learn whether anything changed."""
        return {"version": store.version, "now": time.time(), "held": lock.held}

    def span():
        start, end = float(request.args["from"]), float(request.args["to"])
        require(0 <= start < end <= 4_200_000_000)
        return start, end

    def offset():
        value = int(request.args.get("offset", 0))
        require(0 <= value <= 1_000_000)
        return value

    @app.get("/api/today")
    def today():
        with store.read() as db:
            return posts.today(db, g.user, request.args["profile"], *span())

    @app.get("/api/calendar")
    def calendar():
        with store.read() as db:
            return {"items": posts.board(db, g.user, request.args["profile"], *span())}

    @app.get("/api/posts")
    def post_list():
        with store.read() as db:
            return posts.tab(db, g.user, request.args["profile"], request.args["tab"], *span(), offset())

    @app.get("/api/publication/<key>")
    def publication(key):
        with store.read() as db:
            return posts.detail(db, g.user, key)

    @app.get("/api/results")
    def results():
        with store.read() as db:
            return posts.results(db, g.user, request.args["profile"], *span())

    @app.get("/api/drafts")
    def draft_list():
        search = rules.text(request.args.get("q", ""), 200, True)
        with store.read() as db:
            return posts.drafts(db, g.user, request.args["profile"], search, offset())

    @app.get("/api/post/<key>")
    def post(key):
        with store.read() as db:
            row = posts.own_post(db, g.user, key)
            body = posts.as_planned(db, row) if row["state"] == "planned" else json.loads(row["body"])
            other = json.loads(row["other"]) if row["other"] else None
            wanted = {item["id"] for item in every_file(body)} | {item["id"] for item in every_file(
                other["body"] if other else {})}
            pictures = [media.public(found) for name in wanted if (found := first(
                db, "SELECT * FROM media WHERE id=? AND profile=?", name, row["profile"]))]
            return dict(id=key, profile=row["profile"], state=row["state"], title=row["title"], revision=row["revision"],
                        device=row["device"], updated=row["updated"], body=body, other=other, media=pictures,
                        parts=rows(db, "SELECT id,account,network,state,due,late FROM publications WHERE post=?", key))

    def every_file(body):
        yield from body.get("media", [])
        for own in body.get("own", {}).values():
            yield from own.get("media", [])

    # Writing

    @app.post("/api/draft")
    def save_draft():
        with store.write() as db:
            answer = posts.save(db, g.user, g.body, g.device)
        return (dict(error="This draft changed somewhere else.", kind="clash", **answer), 409) if "clash" in answer else answer

    @app.post("/api/draft/<action>")
    def draft_action(action):
        with store.write() as db:
            if action == "keep":
                return posts.settle_clash(db, g.user, g.body, g.device)
            rules.fields(g.body, "id")
            if action == "copy":
                return posts.copy(db, g.user, g.body["id"], g.device)
            require(action in ("delete", "undo"), "Not found.", 404)
            posts.discard(db, g.user, g.body["id"], action == "undo")
            return {}

    @app.post("/api/check")
    def check():
        rules.fields(g.body, "profile body post")
        with store.read() as db:
            body = posts.clean_body(db, g.body["profile"], g.body["body"])
            besides = ()
            if g.body.get("post"):
                posts.own_post(db, g.user, g.body["post"])
                besides = {row["id"] for row in rows(db, "SELECT id FROM publications WHERE post=?", g.body["post"])}
            items = posts.check(db, g.user, g.body["profile"], body, time.time(), besides)
            return {"items": [dict(account=item["account"], due=item["due"], price=item.get("price"),
                                   problems=item["problems"]) for item in items]}

    @app.post("/api/schedule")
    def schedule():
        with store.write() as db:
            answer = posts.schedule(db, g.user, g.body, g.device)
        worker.poke()
        return answer

    @app.post("/api/schedule/undo")
    def unschedule():
        rules.fields(g.body, "id")
        with store.write() as db:
            return posts.undo(db, g.user, g.body["id"])

    @app.post("/api/schedule/change")
    def reschedule():
        with store.write() as db:
            answer = posts.replace(db, g.user, g.body, g.device)
        worker.poke()
        if "left" not in answer:
            return answer
        words = "This one just left." if answer["sent"] else "This post was changed somewhere else."
        return dict(error=words, kind="left", draft=answer["left"], sent=answer["sent"]), 409

    @app.post("/api/publication/<key>/look")
    def look(key):
        """Ask the network again about a post it never confirmed."""
        rules.fields(g.body, "revision")
        with store.write() as db:
            row = posts.own_publication(db, g.user, key)
            require(row["state"] == "unconfirmed" and row["revision"] == g.body.get("revision") and not row["owner"],
                    "Something changed. Look again.", 409, "stale")
            require(row["network"] in ("bluesky", "threads") and row["prepared"],
                    "This network can’t tell us. Look on its page.", kind="unable")
            owner = uid()
            db.execute("UPDATE publications SET owner=?,lease=?,revision=revision+1 WHERE id=?",
                       (owner, time.time()+120, key))
            job = dict(one(db, "SELECT * FROM publications WHERE id=?", key))
        worker.process(job)
        with store.read() as db:
            return {"state": posts.own_publication(db, g.user, key)["state"]}

    @app.post("/api/publication/<key>/<action>")
    def publication_action(key, action):
        with store.write() as db:
            answer = posts.act(db, g.user, key, action, g.body)
        worker.poke()
        return answer

    @app.post("/api/bulk")
    def bulk():
        with store.write() as db:
            answer = posts.bulk(db, g.user, g.body)
        worker.poke()
        return answer

    @app.post("/api/release")
    def release():
        with store.write() as db:
            posts.release(db, g.user, g.body)
        worker.poke()
        return {}

    # Pictures and video

    def own_media(key):
        with store.read() as db:
            return one(db, "SELECT m.* FROM media m JOIN profiles f ON f.id=m.profile WHERE m.id=? AND f.user=?",
                       key, g.user)

    @app.post("/api/media")
    def add_media():
        rules.fields(g.body, "profile name size")
        with store.read() as db:
            posts.own_profile(db, g.user, g.body["profile"])
            require(db.execute("SELECT count(*) FROM media WHERE state='uploading' AND created>?",
                               (time.time()-3600,)).fetchone()[0] < 50, "Too many uploads at once.", 429, "media")
        return media.begin(store, g.body["profile"], g.body, config.upload)

    @app.put("/api/media/<key>")
    def add_piece(key):
        require(request.content_length is not None, "The size is missing.", 411)
        return {"have": media.append(store, own_media(key), int(request.args["at"]), request.stream,
                                     request.content_length)}

    @app.post("/api/media/<key>/<action>")
    def media_action(key, action):
        row = own_media(key)
        if action == "finish":
            return media.finish(store, row)
        if action == "small":
            return media.shrink(store, row)
        require(action == "stop" and row["state"] == "uploading", "Not found.", 404)
        media.remove(store, row)
        return {}

    @app.get("/media/<key>/<name>")
    def picture(key, name):
        require(name in ("thumb", "clean", "small"), "Not found.", 404)
        path, mime = media.variant(store, own_media(key), name)
        response = send_file(path, mime, conditional=True)
        # Private to this browser, and the content behind an address never changes.
        response.headers["Cache-Control"] = "private, max-age=86400, immutable"
        return response

    @app.post("/api/media/sweep")
    def sweep():
        return {"deleted": media.sweep(store)}

    # Accounts and profiles

    @app.post("/api/link")
    def link_start():
        with store.read() as db:
            posts.own_profile(db, g.user, g.body["profile"])
        if g.body.get("network") == "bluesky":
            auth.attempt(store, address(), "link")
        answer = link.start(store, config.origin, g.session["id"], g.body)
        with store.write() as db:
            auth.forgive(db, address(), "link")
        return answer

    @app.get("/link/<network>")
    def network_return(network):
        """Where a network sends the browser after its own sign-in page."""
        require(network in link.AUTHORIZE, "Not found.", 404)
        try:
            query = {"pending": link.callback(store, config.origin, g.session["id"], network, request.args)}
        except Problem as exc:
            query = {"problem": exc.kind or "down", "network": network}
        except RemoteError as exc:
            query = {"problem": "codes" if exc.meaning in ("signin", "content") else "down", "network": network}
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            query = {"problem": "down", "network": network}
        return redirect("/link?"+urlencode(query), 303)

    @app.get("/api/link/<ticket>")
    def link_pending(ticket):
        return link.describe(store, g.session["id"], g.user, ticket)

    @app.post("/api/link/confirm")
    def link_confirm():
        answer = link.confirm(store, g.session["id"], g.user, g.body)
        worker.poke()
        return answer

    @app.post("/api/account/<key>/<action>")
    def account_action(key, action):
        with store.read() as db:
            row = one(db, "SELECT a.* FROM accounts a JOIN profiles f ON f.id=a.profile WHERE a.id=? AND f.user=?",
                      key, g.user)
        if action == "unlink":
            link.unlink(store, row)
        elif action == "zone":
            rules.fields(g.body, "zone")
            if g.body["zone"]:
                zones_ok(g.body["zone"])
            with store.write() as db:
                db.execute("UPDATE accounts SET zone=? WHERE id=?", (g.body["zone"], key))
        else:
            raise Problem("Not found.", 404)
        return {}

    @app.get("/api/held/<key>")
    def held(key):
        with store.read() as db:
            one(db, "SELECT a.id FROM accounts a JOIN profiles f ON f.id=a.profile WHERE a.id=? AND f.user=?", key, g.user)
            return {"items": posts.tidy(rows(db, posts.SHOW+"WHERE j.account=? AND j.state='blocked' ORDER BY j.due LIMIT 500",
                                             key))}

    @app.post("/api/profile")
    def save_profile():
        data = rules.fields(g.body, "id name about zone late")
        values = (rules.text(data["name"], 60, what="name").strip(),
                  rules.text(data.get("about", ""), 300, True), data["zone"], rules.late(data["late"]))
        rules.zone(data["zone"])
        with store.write() as db:
            if data.get("id"):
                posts.own_profile(db, g.user, data["id"])
                db.execute("UPDATE profiles SET name=?,about=?,zone=?,late=? WHERE id=?", (*values, data["id"]))
                return {"id": data["id"]}
            require(db.execute("SELECT count(*) FROM profiles WHERE user=?", (g.user,)).fetchone()[0] < 50,
                    "That’s the most profiles one Schedmen can have.")
            key = uid()
            db.execute("""INSERT INTO profiles(id,user,name,avatar,about,zone,late,created) VALUES(?,?,?,'',?,?,?,?)""",
                       (key, g.user, *values, time.time()))
            return {"id": key}

    @app.post("/api/profile/<key>/<action>")
    def profile_action(key, action):
        rules.fields(g.body, "")
        with store.write() as db:
            posts.own_profile(db, g.user, key)
            require(action in ("hide", "show", "delete"), "Not found.", 404)
            if action == "show":
                db.execute("UPDATE profiles SET hidden=0 WHERE id=?", (key,))
                return {}
            require(first(db, "SELECT id FROM profiles WHERE user=? AND hidden=0 AND id!=?", g.user, key),
                    "You need at least one profile.", 409)
            require(not first(db, "SELECT id FROM publications WHERE profile=? AND state='publishing'", key),
                    "A post is being sent right now. Try again in a moment.", 409, "busy")
            if action == "hide":
                db.execute("UPDATE profiles SET hidden=1 WHERE id=?", (key,))
                return {}
            accounts = rows(db, "SELECT * FROM accounts WHERE profile=? AND token IS NOT NULL", key)
            tokens = []
            for row in accounts:
                try:
                    tokens.append((row["network"], store.unseal("account:"+row["id"], row["token"])))
                except Problem:
                    continue
            db.execute("DELETE FROM profiles WHERE id=?", (key,))
            audit(db, "profile deleted")
        for network, token in tokens:
            link.revoke(store, network, token)
        return {}

    # Updates and settings

    @app.get("/api/updates")
    def updates():
        with store.read() as db:
            found = rows(db, "SELECT id,kind,profile,detail,at,read FROM notices ORDER BY at DESC,id DESC LIMIT 200")
            return {"items": [dict(row, detail=json.loads(row["detail"])) for row in found]}

    @app.post("/api/updates/read")
    def read_updates():
        rules.fields(g.body, "upto")
        with store.write() as db:
            db.execute("UPDATE notices SET read=1 WHERE at<=?", (float(g.body["upto"]),))
        return {}

    @app.get("/api/settings")
    def settings():
        with store.read() as db:
            copy = json.loads(get_meta(db, "export", "{}"))
            copy.pop("file", None)
            last = get_meta(db, "backup")
            charges = first(db, """SELECT coalesce(sum(link),0) AS links,count(*)-coalesce(sum(link),0) AS plain
                                   FROM charges WHERE month=?""", posts.month())
            return dict(
                sessions=rows(db, "SELECT device,seen,id=? AS here FROM sessions WHERE user=? ORDER BY seen DESC LIMIT 20",
                              g.session["id"], g.user),
                apps=rows(db, "SELECT network,client,updated FROM apps"), copy=copy or None, charges=charges,
                returns={name: f"{config.origin}/link/{name}" for name in link.AUTHORIZE},
                backup=dict(on=config.keep > 0, last=float(last) if last else None, error=get_meta(db, "backup_error"),
                            hour=config.hour, keep=config.keep),
                posting=get_meta(db, "posting", "on") == "on", origin=config.origin, https=secure, version=__version__,
                space=dict(free=shutil.disk_usage(store.folder).free, files=db.execute(
                    "SELECT coalesce(sum(size),0) FROM media").fetchone()[0]),
                errors=failures["count"])

    @app.post("/api/app")
    def save_app():
        link.save_app(store, g.body)
        return {}

    @app.post("/api/cap")
    def save_cap():
        rules.fields(g.body, "dollars")
        dollars = g.body["dollars"]
        require(type(dollars) in (int, float) and 0 < dollars <= 100_000, "Type an amount above zero, for example 10.",
                kind="cap")
        with store.write() as db:
            before = posts.cap(db)
            set_meta(db, "cap", round(dollars*1_000_000))
            audit(db, "X limit changed", f"{dollars:g}")
            if dollars*1_000_000 > before:
                db.execute("DELETE FROM notices WHERE topic LIKE 'cap:%'")
                posts.lift(db, "cap")
        worker.poke()
        return {}

    @app.post("/api/credit")
    def credit_added():
        rules.fields(g.body, "")
        with store.write() as db:
            db.execute("DELETE FROM notices WHERE topic='credit'")
            posts.lift(db, "credit")
        worker.poke()
        return {}

    @app.post("/api/posting")
    def posting():
        rules.fields(g.body, "on")
        require(type(g.body["on"]) is bool)
        with store.write() as db:
            set_meta(db, "posting", "on" if g.body["on"] else "off")
            if g.body["on"]:
                db.execute("DELETE FROM meta WHERE name='restored'")
            audit(db, "posting on" if g.body["on"] else "posting off")
        worker.poke()
        return {}

    @app.post("/api/copy")
    def copy_data():
        rules.fields(g.body, "")
        with store.write() as db:
            state = json.loads(get_meta(db, "export", "{}"))
            require(state.get("state") != "working" or time.time()-state["at"] > 3600, "We’re already on it.", 409, "busy")
            set_meta(db, "export", json.dumps(dict(state="working", at=time.time())))
            audit(db, "data copy requested")
        threading.Thread(target=ops.export, args=(store, g.user), name="copy", daemon=True).start()
        return {}

    @app.get("/api/copy")
    def download_copy():
        with store.read() as db:
            state = json.loads(get_meta(db, "export", "{}"))
        path = store.folder/"exports"/state.get("file", "missing")
        require(state.get("state") == "ready" and path.is_file(), "This copy is gone. Make a new one.", 404, "gone")
        return send_file(path, "application/zip", as_attachment=True, download_name="schedmen-copy.zip")

    @app.post("/api/delete-account")
    def delete_account():
        rules.fields(g.body, "password")
        auth.confirm(store, g.user, g.body["password"], address())
        code = ops.erase(store, g.user, backups)
        print_code(code)
        response = app.json.response({})
        response.delete_cookie(cookie, secure=secure, httponly=True, samesite="Lax", path="/")
        return response

    return app


def print_code(code):
    print(f"\n  Setup code: {code}\n  Type it on the first page to make this Schedmen yours.\n", flush=True)
