"""Drafts, checks before scheduling, and everything the owner can do to a planned post."""
import json
import time
from datetime import UTC, datetime

from . import media
from .rules import (LATE, MAX_ALT, MAX_MEDIA, MAX_TEXT, NETWORKS, count, fields, instant, late, price, similar, text,
                    title, wall, zone)
from .store import Problem, digest, first, get_meta, one, require, rows, uid

WAITING = ("scheduled", "retry", "preparing")
OPEN = (*WAITING, "blocked", "paused")
SENT = ("publishing", "published", "unconfirmed")
FINAL = ("published", "cancelled", "expired", "failed")
WEEK = 7*86400
LEAD, LEAD_VIDEO = 300, 1800
EMPTY = {"text": "", "media": [], "own": {}, "to": [], "when": {"mode": "pick", "local": "", "zone": "", "late": ""},
         "split": False, "at": {}}


def marks(values):
    return ",".join("?"*len(values))


def event(db, publication, kind, detail="", at=None):
    db.execute("INSERT INTO events(publication,at,kind,detail) VALUES(?,?,?,?)",
               (publication, time.time() if at is None else at, kind, detail))


def own_profile(db, user, profile):
    return one(db, "SELECT * FROM profiles WHERE id=? AND user=?", profile, user)


def own_post(db, user, key):
    return one(db, "SELECT p.* FROM posts p JOIN profiles f ON f.id=p.profile WHERE p.id=? AND f.user=?", key, user)


def own_publication(db, user, key):
    return one(db, """SELECT j.*,a.handle,a.health,a.name AS person,p.title FROM publications j
        JOIN profiles f ON f.id=j.profile JOIN accounts a ON a.id=j.account JOIN posts p ON p.id=j.post
        WHERE j.id=? AND f.user=?""", key, user)


# Drafts

def attachments(db, profile, value):
    require(isinstance(value, list) and len(value) <= MAX_MEDIA, f"Add up to {MAX_MEDIA} pictures or one video.",
            kind="media")
    result = []
    for item in value:
        fields(item, "id alt small")
        small = item.get("small", [])
        require(isinstance(small, list) and all(name in NETWORKS for name in small))
        one(db, "SELECT id FROM media WHERE id=? AND profile=?", item["id"], profile)
        result.append(dict(id=item["id"], alt=text(item.get("alt", ""), MAX_ALT, True, "description"), small=small))
    require(len({item["id"] for item in result}) == len(result), "This picture is already here.", kind="media")
    return result


def moment(value):
    fields(value, "local zone fold")
    text(value["local"], 16, True)
    require(value.get("fold") in (None, 0, 1) and type(value.get("fold")) is not bool)
    if value.get("zone"):
        zone(value["zone"])
    return dict(local=value["local"], zone=value.get("zone") or "", fold=value.get("fold"))


def clean_body(db, profile, body):
    """Check the shape of a draft. A draft may be unfinished, so limits come later."""
    fields(body, "text media own to when split at")
    accounts = {row["id"] for row in rows(db, "SELECT id FROM accounts WHERE profile=?", profile)}
    require(all(isinstance(body[name], kind) for name, kind in
                (("own", dict), ("to", list), ("when", dict), ("at", dict), ("split", bool))))
    require(len(body["to"]) <= 50 and all(isinstance(key, str) for key in body["to"]))
    require({*body["to"], *body["own"], *body["at"]} <= accounts, "An account here is gone. Reload the page.",
            409, "stale")
    own = {}
    for key, value in body["own"].items():
        fields(value, "text media")
        own[key] = {**({"text": text(value["text"], MAX_TEXT, True)} if "text" in value else {}),
                    **({"media": attachments(db, profile, value["media"])} if "media" in value else {})}
    when = fields(body["when"], "mode local zone fold late")
    require(when["mode"] in ("now", "pick"))
    if when.get("late"):
        late(when["late"])
    return dict(text=text(body["text"], MAX_TEXT, True), media=attachments(db, profile, body["media"]), own=own,
                to=list(dict.fromkeys(body["to"])), split=body["split"],
                when=dict(moment({k: v for k, v in when.items() if k not in ("mode", "late")}), mode=when["mode"],
                          late=when.get("late") or ""),
                at={key: moment(value) for key, value in body["at"].items()})


def save(db, user, data, device):
    """Save a draft. When it changed elsewhere, both versions are kept and the answer has "clash"."""
    fields(data, "id profile body revision")
    own_profile(db, user, data["profile"])
    body = clean_body(db, data["profile"], data["body"])
    now, packed, name = time.time(), json.dumps(body), title(body["text"])
    if not data.get("id"):
        key = uid()
        db.execute("INSERT INTO posts VALUES(?,?,'draft',?,?,1,?,?,NULL)", (key, data["profile"], name, packed, device, now))
        return dict(id=key, revision=1, at=now)
    row = own_post(db, user, data["id"])
    require(row["profile"] == data["profile"] and row["state"] == "draft",
            "This post is planned already. Open it again to change it.", 409, "planned")
    if row["revision"] != data["revision"]:
        if json.loads(row["body"]) == body:
            return dict(id=row["id"], revision=row["revision"], at=row["updated"])
        db.execute("UPDATE posts SET other=? WHERE id=?",
                   (json.dumps(dict(body=body, device=device, at=now)), row["id"]))
        return dict(id=row["id"], clash=True)
    db.execute("""UPDATE posts SET title=?,body=?,device=?,updated=?,revision=revision+1 WHERE id=?""",
               (name, packed, device, now, row["id"]))
    return dict(id=row["id"], revision=row["revision"]+1, at=now)


def settle_clash(db, user, data, device):
    fields(data, "id keep")
    row = own_post(db, user, data["id"])
    require(row["other"] and data["keep"] in ("saved", "other", "both"), "This draft has one version now.", 409, "stale")
    other, made = json.loads(row["other"]), None
    if data["keep"] == "both":
        made = uid()
        db.execute("INSERT INTO posts VALUES(?,?,'draft',?,?,1,?,?,NULL)", (
            made, row["profile"], title(other["body"]["text"]), json.dumps(other["body"]), other["device"], time.time()))
    if data["keep"] == "other":
        db.execute("UPDATE posts SET title=?,body=?,device=?,updated=? WHERE id=?",
                   (title(other["body"]["text"]), json.dumps(other["body"]), device, time.time(), row["id"]))
    db.execute("UPDATE posts SET other=NULL,revision=revision+1 WHERE id=?", (row["id"],))
    return {"id": row["id"], "made": made}


def drafts(db, user, profile, search, offset):
    own_profile(db, user, profile)
    pattern = "%"+search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")+"%"
    found = rows(db, """SELECT id,title,body,revision,device,updated,other FROM posts WHERE profile=? AND state='draft'
        AND body->>'$.text'||coalesce((SELECT group_concat(atom,' ') FROM json_tree(body,'$.own')
        WHERE json_tree.key='text'),'') LIKE ? ESCAPE '\\' ORDER BY updated DESC,id LIMIT 51 OFFSET ?""",
                 profile, pattern, offset)
    return dict(more=len(found) > 50, items=[dict(row, body=json.loads(row["body"]),
                other=json.loads(row["other"]) if row["other"] else None) for row in found[:50]])


def copy(db, user, key, device):
    """Duplicate any post into a new draft without its time."""
    row = own_post(db, user, key)
    body = json.loads(row["body"])
    body["when"] = dict(body["when"], mode="pick", local="", fold=None)
    body["at"], body["split"] = {}, False
    alive = {r["id"] for r in rows(db, "SELECT id FROM accounts WHERE profile=?", row["profile"])}
    body["to"] = [k for k in body["to"] if k in alive]
    made = uid()
    db.execute("INSERT INTO posts VALUES(?,?,'draft',?,?,1,?,?,NULL)",
               (made, row["profile"], row["title"], json.dumps(body), device, time.time()))
    return {"id": made}


def discard(db, user, key, undo=False):
    """Delete a draft. It stays for a day so Undo works, then the nightly cleanup removes it."""
    row = own_post(db, user, key)
    wanted, target = ("trash", "draft") if undo else ("draft", "trash")
    require(row["state"] == wanted, "This draft already changed. Reload the page.", 409, "stale")
    db.execute("UPDATE posts SET state=?,revision=revision+1,updated=? WHERE id=?",
               (target, row["updated"] if undo else time.time(), key))


# Money

def month(at=None):
    return datetime.fromtimestamp(time.time() if at is None else at, UTC).strftime("%Y-%m")


def cap(db):
    return int(get_meta(db, "cap", 10_000_000))


def spent(db, when=None):
    return db.execute("SELECT coalesce(sum(micros),0) FROM charges WHERE month=?", (when or month(),)).fetchone()[0]


def promised(db, when, besides=()):
    """What posts already planned for a month will add. `besides` are being replaced right now."""
    planned = rows(db, f"""SELECT id,text,media,due FROM publications WHERE network='x'
        AND state IN ({marks(OPEN)})""", *OPEN)  # noqa: S608 only fixed names from the code
    return sum(price(row["text"], json.loads(row["media"])) for row in planned
               if row["id"] not in besides and month(row["due"]) == when)


# Checking and scheduling

def moment_for(body, key, account_zone, profile_zone, now):
    """Return (due, local, zone, fold) for one destination. More specific settings win."""
    when = body["when"]
    if when["mode"] == "now" and not body["split"]:
        name = when["zone"] or profile_zone
        return now, wall(now, name), name, None
    chosen = body["at"].get(key, {"local": "", "zone": "", "fold": None}) if body["split"] else when
    name = chosen["zone"] or when["zone"] or (account_zone if body["split"] else "") or profile_zone
    return instant(chosen["local"], name, chosen["fold"]), chosen["local"], name, chosen["fold"]


def content_problems(db, network, words, items):
    """Yield (kind, words) for everything that stops this content on this network."""
    rule = NETWORKS[network]
    files = {row["id"]: row for item in items for row in rows(db, "SELECT * FROM media WHERE id=?", item["id"])}
    if not words.strip() and not items:
        yield "empty", "Write something first."
    used = count(network, words)
    if used > rule["limit"]:
        yield "long", f"Too long by {used-rule['limit']}."
    elif len(words.encode()) > rule.get("bytes", 10**9):
        yield "long", f"The text is too long for {rule['name']}."
    if any(item["id"] not in files for item in items):
        yield "media", "A picture or video is gone."
    elif any(row["state"] != "ready" for row in files.values()):
        yield "uploading", "A picture or video is still uploading."
    else:
        yield from media.problems(network, items, files)


def check(db, user, profile, body, now, besides=()):
    """Work out every destination of a post. Each entry carries its snapshot and its problems."""
    profile_row = own_profile(db, user, profile)
    accounts = {row["id"]: row for row in rows(db, "SELECT * FROM accounts WHERE profile=?", profile)}
    result, extra = [], {}
    for key in body["to"]:
        account, own = accounts[key], body["own"].get(key, {})
        network = account["network"]
        item = dict(account=key, network=network, text=own.get("text", body["text"]),
                    media=own.get("media", body["media"]), late=body["when"]["late"] or profile_row["late"])
        problems = [dict(kind=kind, words=words) for kind, words in
                    content_problems(db, network, item["text"], item["media"])]
        try:
            item["due"], item["local"], item["zone"], item["fold"] = moment_for(
                body, key, account["zone"], profile_row["zone"], now)
            if item["due"] < now:
                problems.append(dict(kind="past", words="That time has already passed. Pick a later one."))
        except Problem as exc:
            item["due"] = None
            problems.append(dict(kind=exc.kind or "when", words=str(exc)))
        if network == "x" and item["due"] is not None:
            item["price"] = price(item["text"], item["media"])
            when = month(item["due"])
            extra[when] = extra.get(when, 0)+item["price"]
            used = (spent(db) if when == month(now) else 0)+promised(db, when, besides)
            if used+extra[when] > cap(db):
                problems.append(dict(kind="cap", words="This goes over your limit for X.",
                                     left=max(0, cap(db)-used-extra[when]+item["price"])))
            for other in rows(db, """SELECT id,text,media,due FROM publications WHERE network='x'
                    AND state NOT IN ('cancelled','failed','expired') AND abs(due-?)<?""", item["due"], WEEK-60):
                if other["id"] not in besides and similar(item["text"], other["text"]) and (
                        item["text"].strip() or [m["id"] for m in item["media"]] ==
                        [m["id"] for m in json.loads(other["media"])]):
                    problems.append(dict(kind="repeat", words="X doesn’t allow the same post twice within a week."))
                    break
        result.append(dict(item, problems=problems))
    return result


def receipt(db, key, data):
    """Return the earlier answer when a request arrives twice, so a retry can't schedule twice."""
    require(isinstance(key, str) and 16 <= len(key) <= 64)
    stamp = digest(json.dumps(data, sort_keys=True))
    row = first(db, "SELECT * FROM receipts WHERE id=?", key)
    require(not row or row["digest"] == stamp, "This request was already used.", 409, "stale")
    return stamp, json.loads(row["answer"]) if row else None


def wake_for(due, items, db):
    video = any(row["kind"] == "video" for item in items for row in
                rows(db, "SELECT kind FROM media WHERE id=?", item["id"]))
    return due-(LEAD_VIDEO if video else LEAD)


def schedule(db, user, data, device, now=None):
    """Plan a draft, or replace the plan of a post that hasn't left yet. All or nothing.

    `skip` names destinations the owner agreed to leave out. They stay behind as a new draft.
    """
    fields(data, "id revision key skip")
    stamp, before = receipt(db, data["key"], data)
    if before:
        return before
    now = time.time() if now is None else now
    post = own_post(db, user, data["id"])
    require(post["state"] == "draft" and post["revision"] == data["revision"],
            "This draft changed. Reload the page.", 409, "stale")
    body, skip = json.loads(post["body"]), data.get("skip", [])
    require(isinstance(skip, list) and set(skip) <= set(body["to"]))
    require(body["to"], "Choose at least one network.", kind="nowhere")
    going = [key for key in body["to"] if key not in skip]
    require(going, "Choose at least one network.", kind="nowhere")
    answer = plan(db, user, post, body, going, now)
    if skip:
        rest = uid()
        db.execute("INSERT INTO posts VALUES(?,?,'draft',?,?,1,?,?,NULL)", (
            rest, post["profile"], post["title"], json.dumps(dict(body, to=skip)), device, now))
        answer["rest"] = rest
    db.execute("INSERT INTO receipts VALUES(?,?,?,?)", (data["key"], stamp, json.dumps(answer), now))
    return answer


def plan(db, user, post, body, going, now, existing=None):
    existing = existing or {}
    items = check(db, user, post["profile"], dict(body, to=going), now, {row["id"] for row in existing.values()})
    bad = [dict(account=item["account"], **problem) for item in items for problem in item["problems"]]
    require(not bad, "Something still needs fixing.", 422, "problems", problems=bad)
    for item in items:
        account = one(db, "SELECT health FROM accounts WHERE id=?", item["account"])
        state, reason = ("scheduled", "") if account["health"] == "ok" else ("blocked", account["health"])
        old = existing.get(item["account"])
        key = old["id"] if old else uid()
        values = dict(id=key, post=post["id"], profile=post["profile"], account=item["account"],
                      network=item["network"], text=item["text"], media=json.dumps(item["media"]), due=item["due"],
                      local=item["local"], zone=item["zone"], fold=item["fold"], late=item["late"], state=state,
                      reason=reason, wake=wake_for(item["due"], item["media"], db), created=now)
        if old:
            if old["state"] == "paused":
                values["state"], values["reason"] = "paused", ""
            db.execute(f"""UPDATE publications SET {','.join(f'{name}=:{name}' for name in values)},owner=NULL,lease=NULL,
                prepared=NULL,staged=NULL,ready=0,tries=0,revision=revision+1 WHERE id=:id""", values)  # noqa: S608 only fixed names from the code
            event(db, key, "changed", at=now)
        else:
            db.execute(f"INSERT INTO publications({','.join(values)}) VALUES(:{',:'.join(values)})", values)
            event(db, key, "scheduled", at=now)
    db.execute("UPDATE posts SET state='planned',title=?,body=?,other=NULL,updated=?,revision=revision+1 WHERE id=?",
               (title(body["text"]) or title(items[0]["text"]) or "Picture", json.dumps(dict(body, to=going)), now,
                post["id"]))
    return dict(post=post["id"], count=len(items), first=min(item["due"] for item in items),
                held=[item["account"] for item in items if one(db, "SELECT health FROM accounts WHERE id=?",
                                                              item["account"])["health"] != "ok"])


def undo(db, user, key):
    """Take back a fresh plan. Refused as soon as any part of it has left."""
    post = own_post(db, user, key)
    parts = rows(db, "SELECT id,state,sent FROM publications WHERE post=?", key)
    require(post["state"] == "planned" and all(row["state"] in OPEN and not row["sent"] for row in parts),
            "It already started going out.", 409, "left")
    db.execute("DELETE FROM publications WHERE post=?", (key,))
    db.execute("UPDATE posts SET state='draft',revision=revision+1,updated=? WHERE id=?", (time.time(), key))
    return dict(id=key, revision=post["revision"]+1)


def replace(db, user, data, device, now=None):
    """Save changes to a planned post. Parts that already left keep their version.

    When the change came too late for one of them, nothing changes and "left" names a new draft with the edit.
    """
    fields(data, "id revision key body skip")
    stamp, before = receipt(db, data["key"], data)
    if before:
        return before
    now = time.time() if now is None else now
    post = own_post(db, user, data["id"])
    require(post["state"] == "planned", "This post isn’t planned any more.", 409, "stale")
    body = clean_body(db, post["profile"], data["body"])
    parts = {row["account"]: row for row in rows(db, "SELECT * FROM publications WHERE post=?", post["id"])}
    fixed = {key for key, row in parts.items() if row["state"] in SENT}
    before_edit = json.loads(post["body"])
    went = [key for key in fixed if version(body, key) != version(before_edit, key)]
    if went or post["revision"] != data["revision"]:
        made = uid()
        db.execute("INSERT INTO posts VALUES(?,?,'draft',?,?,1,?,?,NULL)",
                   (made, post["profile"], title(body["text"]), json.dumps(body), device, now))
        return dict(left=made, sent=bool(went))
    skip = data.get("skip", [])
    require(isinstance(skip, list))
    going = [key for key in body["to"] if key not in fixed and key not in skip]
    keep = {key: row for key, row in parts.items() if key in going}
    require(going or fixed, "Choose at least one network.", kind="nowhere")
    if going:
        answer = plan(db, user, post, body, going, now, keep)
    else:
        answer = dict(post=post["id"], count=0, first=None, held=[])
    for key, row in parts.items():
        if key not in going and key not in fixed and row["state"] not in FINAL:
            finish(db, row, "cancelled", "you")
    db.execute("UPDATE posts SET body=? WHERE id=?",
               (json.dumps(dict(body, to=[key for key in body["to"] if key in going or key in fixed])), post["id"]))
    db.execute("INSERT INTO receipts VALUES(?,?,?,?)", (data["key"], stamp, json.dumps(answer), now))
    return answer


def as_planned(db, post):
    """The body of a planned post as it stands now. Parts may have been cancelled or moved one by one since it was
    planned, and an edit must not quietly bring those back.
    The same goes for parts that failed or missed their time: the owner adds them again on purpose."""
    body = json.loads(post["body"])
    parts = {row["account"]: row for row in rows(db, """SELECT j.account,j.state,j.due,j.local,j.zone,j.fold,a.zone AS own,
        f.zone AS usual FROM publications j JOIN accounts a ON a.id=j.account JOIN profiles f ON f.id=j.profile
        WHERE j.post=? AND j.state NOT IN ('cancelled','failed','expired')""", post["id"])}
    body["to"] = [key for key in body["to"] if key in parts]
    now, waiting = time.time(), {key: row for key, row in parts.items() if row["state"] not in SENT}
    times = {key: dict(local=row["local"], zone=row["zone"], fold=row["fold"]) for key, row in waiting.items()}
    if body["when"]["mode"] == "now" and not body["split"]:
        moved = any(row["due"] > now for row in waiting.values())
    else:
        moved = any(moment_for(body, key, row["own"], row["usual"], now)[1:] != (row["local"], row["zone"], row["fold"])
                    for key, row in waiting.items())
    if not moved:
        return body
    if len({tuple(value.values()) for value in times.values()}) == 1:
        body["when"].update(next(iter(times.values())), mode="pick")
        return dict(body, split=False, at={})
    body["when"]["mode"] = "pick"
    return dict(body, split=True, at={**body["at"], **times})


def version(body, key):
    own = body["own"].get(key, {})
    return own.get("text", body["text"]), [m["id"] for m in own.get("media", body["media"])]


# Actions on one publication

def finish(db, row, state, reason="", **more):
    """Move a publication to a state and take it away from any worker holding it."""
    values = dict(state=state, reason=reason, owner=None, lease=None, **more)
    db.execute(f"UPDATE publications SET {','.join(name+'=?' for name in values)},revision=revision+1 WHERE id=?",  # noqa: S608 only fixed names from the code
               (*values.values(), row["id"]))
    event(db, row["id"], state, reason)


def requeue(db, row, due, local=None, name=None, fold=None, reset=True):
    """Put a publication back in line for a new time."""
    healthy = one(db, "SELECT health FROM accounts WHERE id=?", row["account"])["health"]
    now = time.time()
    name = name or row["zone"]
    more = dict(prepared=None, staged=None, ready=0) if reset else {}
    finish(db, row, "scheduled" if healthy == "ok" else "blocked", "" if healthy == "ok" else healthy, due=due,
           local=local or wall(due, name), zone=name, fold=fold, tries=0, sent=None, remote=None, url=None,
           wake=max(now, wake_for(due, json.loads(row["media"]), db)), **more)


def act(db, user, key, action, data, now=None):
    """Do one thing to one publication. The revision stops a stale page from acting on news it hasn't seen."""
    fields(data, "revision local zone fold")
    now = time.time() if now is None else now
    row = own_publication(db, user, key)
    if action == "cancel" and row["state"] == "publishing":
        event(db, key, "cancel too late")
        return {"late": True}
    require(row["revision"] == data.get("revision"), "Something changed. Look again.", 409, "stale")
    state = row["state"]

    def allow(*states):
        require(state in states, "That isn’t possible any more. Look again.", 409, "stale")
    if action == "pause":
        allow(*WAITING)
        finish(db, row, "paused")
    elif action == "cancel":
        allow(*OPEN)
        finish(db, row, "cancelled", "you")
    elif action == "start":
        allow("paused")
        require(row["due"] > now, "Its time has passed. Pick a new time.", 409, "past")
        requeue(db, row, row["due"], row["local"], row["zone"], row["fold"])
    elif action == "now":
        allow(*OPEN, "expired", "failed")
        recheck(db, user, row, now)
        requeue(db, row, now)
    elif action == "move":
        allow(*OPEN, "expired", "failed")
        name = data.get("zone") or row["zone"]
        due = instant(data["local"], name, data.get("fold"))
        require(due > now, "That time has already passed. Pick a later one.", kind="past")
        recheck(db, user, row, due)
        requeue(db, row, due, data["local"], name, data.get("fold"))
        if state == "paused":
            db.execute("UPDATE publications SET state='paused' WHERE id=?", (key,))
    elif action == "found":
        allow("unconfirmed")
        finish(db, row, "published", "you", confirmed=now)
    elif action == "again":
        # The owner looked and accepts the risk of a duplicate.
        allow("unconfirmed")
        event(db, key, "owner asked to send again")
        requeue(db, row, now)
    elif action == "drop":
        allow("unconfirmed", "failed", "expired")
        finish(db, row, "cancelled", "you")
    else:
        raise Problem("Unknown action.", 404)
    # Whoever has this post open for editing now holds an old version of the plan.
    db.execute("UPDATE posts SET revision=revision+1 WHERE id=?", (row["post"],))
    return {}


def recheck(db, user, row, due):
    """Content rules may have changed since the post was planned, or a picture may be gone."""
    found = [words for _, words in content_problems(db, row["network"], row["text"], json.loads(row["media"]))]
    require(not found, found[0] if found else "", 422, "content")


def bulk(db, user, data):
    """Pause several posts, or try failed ones again. Reports the ones that had already moved on."""
    fields(data, "action items")
    require(data["action"] in ("pause", "now") and isinstance(data["items"], list) and 0 < len(data["items"]) <= 500)
    done, missed = 0, []
    for item in data["items"]:
        fields(item, "id revision")
        try:
            act(db, user, item["id"], data["action"], {"revision": item["revision"]})
            done += 1
        except Problem:
            row = first(db, """SELECT j.network,j.state,p.title FROM publications j JOIN posts p ON p.id=j.post
                JOIN profiles f ON f.id=j.profile WHERE j.id=? AND f.user=?""", item["id"], user)
            if row:
                missed.append(row)
    return dict(done=done, missed=missed)


def release(db, user, data, now=None):
    """After signing in again, decide what happens to each post that was on hold."""
    fields(data, "account items")
    now = time.time() if now is None else now
    account = one(db, """SELECT a.* FROM accounts a JOIN profiles f ON f.id=a.profile WHERE a.id=? AND f.user=?""",
                  data["account"], user)
    require(account["health"] == "ok", "Sign in to this network first.", 409, "signin")
    require(isinstance(data["items"], list) and len(data["items"]) <= 500)
    for item in data["items"]:
        fields(item, "id revision choice local zone fold")
        choice = item["choice"]
        row = own_publication(db, user, item["id"])
        require(row["account"] == account["id"] and row["state"] == "blocked", "Something changed. Look again.",
                409, "stale")
        moving = {name: item[name] for name in ("revision", "local", "zone", "fold") if name in item}
        if choice == "keep" and row["due"] > now:
            require(row["revision"] == item["revision"], "Something changed. Look again.", 409, "stale")
            requeue(db, row, row["due"], row["local"], row["zone"], row["fold"])
        elif choice in ("keep", "new", "skip"):
            act(db, user, item["id"], {"keep": "now", "new": "move", "skip": "cancel"}[choice], moving, now)
        else:
            raise Problem("Choose what happens to each post.")
    return {}


def lift(db, reason, now=None):
    """Money is fine again, so posts held for it go back in line unless their time has passed."""
    now = time.time() if now is None else now
    for row in rows(db, "SELECT * FROM publications WHERE state='blocked' AND reason=? AND due>?", reason, now):
        requeue(db, row, row["due"], row["local"], row["zone"], row["fold"])


# Lists

SHOW = """SELECT j.id,j.post,j.profile,j.account,j.network,j.text,j.media,j.due,j.local,j.zone,j.late,j.state,
  j.reason,j.wake,j.tries,j.url,j.sent,j.confirmed,j.revision,a.handle,a.name AS person,p.title,p.state AS post_state
  FROM publications j JOIN accounts a ON a.id=j.account JOIN posts p ON p.id=j.post """
TROUBLE = "(j.state IN ('unconfirmed','failed','blocked') OR (j.state='expired' AND j.reason='ask'))"
TABS = {"today": "j.due>=:start AND j.due<:end AND j.state!='cancelled'", "trouble": TROUBLE,
        "coming": "j.state IN ('scheduled','retry','preparing','publishing')", "paused": "j.state='paused'",
        "posted": "j.state='published'", "stopped": "j.state IN ('cancelled','expired')"}
NEWEST = ("posted", "stopped", "trouble")
PAGE = 50


def tidy(items):
    return [dict(row, media=json.loads(row["media"])) for row in items]


def board(db, user, profile, start, end):
    """Everything the calendar shows between two instants."""
    own_profile(db, user, profile)
    require(0 < end-start <= 63*86400)
    return tidy(rows(db, SHOW+"WHERE j.profile=? AND j.due>=? AND j.due<? AND j.state!='cancelled' "
                     "ORDER BY j.due,j.id LIMIT 2000", profile, start, end))


def today(db, user, profile, start, end):
    next_one = rows(db, SHOW+"WHERE j.profile=? AND j.state IN ('scheduled','retry') ORDER BY j.due,j.id LIMIT 1", profile)
    return dict(items=board(db, user, profile, start, end), next=tidy(next_one)[0] if next_one else None,
                trouble=tidy(rows(db, SHOW+f"WHERE j.profile=? AND {TROUBLE} ORDER BY j.due DESC,j.id LIMIT 100", profile)))


def tab(db, user, profile, name, start, end, offset):
    own_profile(db, user, profile)
    require(name in TABS and 0 <= offset <= 1_000_000)
    values = dict(profile=profile, start=start, end=end)
    order = "DESC" if name in NEWEST else "ASC"
    found = [dict(row) for row in db.execute(SHOW+f"WHERE j.profile=:profile AND {TABS[name]} ORDER BY j.due {order},j.id "
                                             f"LIMIT {PAGE+1} OFFSET {int(offset)}", values)]
    counts = {key: db.execute(f"SELECT count(*) FROM publications j WHERE j.profile=:profile AND {rule}",  # noqa: S608 only fixed names from the code
                              values).fetchone()[0] for key, rule in TABS.items()}
    return dict(items=tidy(found[:PAGE]), more=len(found) > PAGE, counts=counts)


def detail(db, user, key):
    own_publication(db, user, key)
    row = tidy(rows(db, SHOW+"WHERE j.id=?", key))[0]
    row["events"] = rows(db, "SELECT at,kind,detail FROM events WHERE publication=? ORDER BY id DESC LIMIT 100", key)[::-1]
    row["siblings"] = rows(db, "SELECT id,network,state FROM publications WHERE post=? ORDER BY due,id", row["post"])
    row["grace"] = LATE[row["late"]]
    return row


def results(db, user, profile, start, end):
    """Counts by network. Open posts stay out of the success rate, and missing numbers stay missing."""
    own_profile(db, user, profile)
    table = rows(db, """SELECT network,sum(state='published') AS posted,sum(state IN ('failed','expired')) AS failed,
        sum(state='unconfirmed') AS unsure,sum(state='blocked') AS held FROM publications
        WHERE profile=? AND due>=? AND due<? AND due<=? GROUP BY network""", profile, start, end, time.time())
    delays = [row[0] for row in db.execute("""SELECT max(0,sent-due) AS wait FROM publications WHERE profile=? AND due>=?
        AND due<? AND sent IS NOT NULL AND state='published' ORDER BY wait""", (profile, start, end))]
    again = first(db, """SELECT count(*) AS n,coalesce(sum(state='published'),0) AS ok FROM publications j
        WHERE profile=? AND due>=? AND due<? AND EXISTS(SELECT 1 FROM events e WHERE e.publication=j.id AND e.kind='retry')""",
                  profile, start, end)
    wrong = rows(db, """SELECT network,state,reason,count(*) AS n,min(id) AS id,min(account) AS account FROM publications
        WHERE profile=? AND due>=? AND due<? AND state IN ('failed','expired','unconfirmed','blocked')
        GROUP BY network,state,reason ORDER BY n DESC""", profile, start, end)
    return dict(table=table, typical=delays[len(delays)//2] if delays else None, slowest=delays[-1] if delays else None,
                again=again, wrong=wrong)
