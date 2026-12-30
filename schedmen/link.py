"""Linking accounts: app codes, sign-in at the network, the "is this you?" step, renewal and unlinking."""
import base64
import hashlib
import logging
import re
import secrets
import threading
import time
from urllib.parse import urlencode

import httpx

from .networks import LI, META, SKY, X, RemoteError, bearer, call, sky_token
from .rules import NETWORKS, fields, text
from .store import Problem, audit, digest, first, notify, one, require, rows, uid

SCOPES = {"x": "tweet.read tweet.write users.read media offline.access",
          "threads": "threads_basic,threads_content_publish", "linkedin": "openid profile w_member_social"}
AUTHORIZE = {"x": "https://x.com/i/oauth2/authorize", "threads": "https://threads.com/oauth/authorize",
             "linkedin": "https://www.linkedin.com/oauth/v2/authorization"}
TOKEN = {"x": X+"/oauth2/token", "threads": META+"/oauth/access_token",
         "linkedin": "https://www.linkedin.com/oauth/v2/accessToken"}
MUST = {"x": "tweet.write", "linkedin": "w_member_social"}
TEN_MINUTES = 600
# One refresh token can work only once, so two threads must never renew the same account.
renewing: dict[str, threading.Lock] = {}
guard = threading.Lock()


def account_lock(key):
    with guard:
        return renewing.setdefault(key, threading.Lock())


def app_codes(store, network):
    with store.read() as db:
        row = first(db, "SELECT * FROM apps WHERE network=?", network)
    require(row, f"Set up {NETWORKS[network]['name']} in Settings first.", 409, "setup")
    return row["client"], store.unseal("app:"+network, row["secret"])


def save_app(store, data):
    fields(data, "network id secret")
    network = data["network"]
    require(network in NETWORKS and NETWORKS[network]["setup"])
    client = text(data["id"], 200, what="app ID").strip()
    secret = text(data["secret"], 400, what="app secret").strip()
    with store.write() as db:
        db.execute("INSERT OR REPLACE INTO apps VALUES(?,?,?,?)",
                   (network, client, store.seal("app:"+network, secret), time.time()))
        audit(db, "app codes saved", network)


def start(store, origin, session, data):
    """Begin linking. Returns {"go": address} for a network page, or {"pending": id} to confirm here."""
    fields(data, "network profile account name password")
    network, profile = data["network"], data["profile"]
    require(network in NETWORKS)
    if data.get("account"):
        with store.read() as db:
            one(db, "SELECT id FROM accounts WHERE id=? AND profile=? AND network=?", data["account"], profile, network)
    grant = dict(network=network, profile=profile, account=data.get("account") or "")
    if store.practice:
        name = text(data["name"], 60, what="name").strip().lstrip("@")
        return pending(store, session, grant, name.casefold(), "@"+name, name,
                       dict(access="practice", expires=time.time()+10**9))
    if network == "bluesky":
        name = text(data["name"], 253, what="Bluesky name").strip().lstrip("@")
        require(re.fullmatch(r"[a-z0-9]{4}(-[a-z0-9]{4}){3}", data["password"].strip()),
                "Use an app password from Bluesky’s settings. It looks like abcd-efgh-ijkl-mnop.", kind="password")
        try:
            answer, _ = call(network, "POST", SKY+"server.createSession",
                             json={"identifier": name, "password": data["password"].strip()})
        except RemoteError as exc:
            require(exc.meaning != "signin", "Bluesky doesn’t know this name and app password. Check both.",
                    kind="wrong")
            raise
        return pending(store, session, grant, answer["did"], "@"+answer["handle"], answer["handle"], sky_token(answer))
    client, _ = app_codes(store, network)
    state = secrets.token_urlsafe(32)
    query = dict(response_type="code", client_id=client, redirect_uri=f"{origin}/link/{network}", state=state,
                 scope=SCOPES[network])
    if network == "x":
        grant["verifier"] = secrets.token_urlsafe(48)
        challenge = hashlib.sha256(grant["verifier"].encode()).digest()
        query.update(code_challenge=base64.urlsafe_b64encode(challenge).decode().rstrip("="),
                     code_challenge_method="S256")
    keep(store, session, state, grant)
    return {"go": AUTHORIZE[network]+"?"+urlencode(query)}


def keep(store, session, state, grant):
    key = digest(state)
    with store.write() as db:
        db.execute("DELETE FROM grants WHERE expires<=?", (time.time(),))
        db.execute("INSERT INTO grants VALUES(?,?,?,?)",
                   (key, session, time.time()+TEN_MINUTES, store.seal("grant:"+key, grant)))


def take(store, session, state, remove=True):
    """Return a grant that belongs to this browser session. Each one works once."""
    require(isinstance(state, str), kind="late")
    key = digest(state)
    with store.write() as db:
        row = first(db, "SELECT * FROM grants WHERE state=? AND session=? AND expires>?", key, session, time.time())
        require(row, "For your safety, the sign-in ran out. Start it again.", 409, "late")
        if remove:
            db.execute("DELETE FROM grants WHERE state=?", (key,))
    return store.unseal("grant:"+key, row["body"])


def pending(store, session, grant, remote, handle, name, token):
    """Hold a finished sign-in until the owner says it's the right account."""
    ticket = secrets.token_urlsafe(24)
    found = dict(remote=str(remote), handle=handle, name=name, token=token)
    keep(store, session, ticket, {**grant, "found": found})
    return {"pending": ticket}


def ask_token(store, network, data):
    client, secret = app_codes(store, network)
    options = {"auth": (client, secret)} if network == "x" else {}
    if network != "x":
        data = {**data, "client_id": client, "client_secret": secret}
    answer, _ = call(network, "POST", TOKEN[network], data=data, **options)
    if network == "threads" and data["grant_type"] == "authorization_code":
        # The long-lived token call takes its secrets in the address. That is Meta's design.
        answer, _ = call(network, "GET", META+"/access_token", params=dict(
            grant_type="th_exchange_token", client_secret=secret, access_token=answer["access_token"]))
    return answer


def as_token(answer, old=None):
    return dict(access=answer["access_token"], expires=time.time()+int(answer["expires_in"]),
                refresh=answer.get("refresh_token") or (old or {}).get("refresh"))


def callback(store, origin, session, network, args):
    """Finish a sign-in at the network. Returns the ticket for the confirmation page."""
    grant = take(store, session, args.get("state"))
    require(grant["network"] == network and "found" not in grant, kind="late")
    require("error" not in args, "You stopped on the network’s page.", 409, "no")
    data = dict(grant_type="authorization_code", code=text(args.get("code"), 2000),
                redirect_uri=f"{origin}/link/{network}")
    if network == "x":
        data["code_verifier"] = grant["verifier"]
    answer = ask_token(store, network, data)
    given = re.split(r"[\s,]+", answer.get("scope", ""))
    require(not answer.get("scope") or MUST.get(network, given[0]) in given,
            "Permission to post was switched off.", 409, "scope")
    token = as_token(answer)
    headers = bearer(token["access"])
    if network == "x":
        me = call(network, "GET", X+"/users/me", headers=headers)[0]["data"]
        found = me["id"], "@"+me["username"], me["name"]
    elif network == "threads":
        me, _ = call(network, "GET", META+"/v1.0/me", headers=headers, params={"fields": "id,username"})
        try:
            call(network, "GET", f"{META}/v1.0/{me['id']}/threads_publishing_limit", headers=headers,
                 params={"fields": "quota_usage"})
        except RemoteError as exc:
            require(exc.meaning != "signin", "Permission to post was switched off.", 409, "scope")
            raise
        found = me["id"], "@"+me["username"], me["username"]
    else:
        me, _ = call(network, "GET", LI+"/v2/userinfo", headers=headers)
        found = me["sub"], me.get("name", "LinkedIn member"), me.get("name", "LinkedIn member")
    grant.pop("verifier", None)
    return pending(store, session, grant, *found, token)["pending"]


def describe(store, session, user, ticket):
    """What the confirmation page needs to know. The token never leaves the server."""
    grant = take(store, session, ticket, remove=False)
    found = grant["found"]
    with store.read() as db:
        expected = first(db, "SELECT remote,handle FROM accounts WHERE id=?", grant["account"])
        others = [dict(row) for row in db.execute("""SELECT a.profile,p.name,a.health FROM accounts a
            JOIN profiles p ON p.id=a.profile WHERE p.user=? AND a.network=? AND a.remote=?""",
            (user, grant["network"], found["remote"]))]
    return dict(network=grant["network"], handle=found["handle"], name=found["name"], profile=grant["profile"],
                account=grant["account"], expected=expected["handle"] if expected else "",
                other=bool(expected and expected["remote"] != found["remote"]), linked=others)


def confirm(store, session, user, data):
    """Save the account in the chosen profile, or renew the access of the one already there."""
    fields(data, "pending profile")
    grant = take(store, session, data["pending"], remove=False)
    found, network = grant["found"], grant["network"]
    with store.write() as db:
        one(db, "SELECT id FROM profiles WHERE id=? AND user=?", data["profile"], user)
        old = first(db, "SELECT * FROM accounts WHERE profile=? AND network=? AND remote=?",
                    data["profile"], network, found["remote"])
        key = old["id"] if old else uid()
        sealed = store.seal("account:"+key, found["token"])
        if old:
            db.execute("""UPDATE accounts SET token=?,expires=?,handle=?,name=?,health='ok',blocked=0 WHERE id=?""",
                       (sealed, found["token"]["expires"], found["handle"], found["name"], key))
        else:
            db.execute("""INSERT INTO accounts(id,profile,network,remote,handle,name,token,expires,health,created)
                VALUES(?,?,?,?,?,?,?,?,'ok',?)""", (key, data["profile"], network, found["remote"], found["handle"],
                                                    found["name"], sealed, found["token"]["expires"], time.time()))
        require(db.execute("DELETE FROM grants WHERE state=?", (digest(data["pending"]),)).rowcount, kind="late")
        db.execute("DELETE FROM notices WHERE topic=?", ("account:"+key,))
        held = db.execute("SELECT count(*) FROM publications WHERE account=? AND state='blocked'", (key,)).fetchone()[0]
        audit(db, "account linked", f"{network} {found['handle']}")
    return {"account": key, "held": held}


def forget_all(db):
    """Drop everything sealed with a key that is gone. Posts wait until their accounts are linked again."""
    for table in ("apps", "grants"):
        db.execute("DELETE FROM "+table)  # noqa: S608 only fixed names from the code
    found = rows(db, "SELECT * FROM accounts WHERE token IS NOT NULL")
    db.execute("UPDATE accounts SET token=NULL,expires=NULL")
    for account in found:
        hold(db, account, "signin")
    audit(db, "new master key")
    return len(found)


def hold(db, account, reason):
    """Put everything still waiting for this account on hold, and tell the owner once."""
    db.execute("UPDATE accounts SET health=? WHERE id=?", (reason, account["id"]))
    for row in db.execute("""SELECT id FROM publications WHERE account=? AND state IN ('scheduled','retry','preparing')""",
                          (account["id"],)).fetchall():
        db.execute("""UPDATE publications SET state='blocked',reason=?,owner=NULL,lease=NULL,revision=revision+1
                      WHERE id=?""", (reason, row["id"]))
        db.execute("INSERT INTO events(publication,at,kind,detail) VALUES(?,?,'blocked',?)",
                   (row["id"], time.time(), reason))
    count = db.execute("SELECT count(*) FROM publications WHERE account=? AND state='blocked'",
                       (account["id"],)).fetchone()[0]
    if reason == "signin":
        notify(db, "account:"+account["id"], "signin", account["profile"], network=account["network"],
               handle=account["handle"], count=count)


def access(store, key):
    """Return (account, usable access token), renewing it first when it ends soon."""
    with account_lock(key):
        with store.read() as db:
            account = one(db, "SELECT * FROM accounts WHERE id=?", key)
        require(account["token"] and account["health"] == "ok", "Sign in to this network again.", 409, "signin")
        token = store.unseal("account:"+key, account["token"])
        margin = 7*86400 if account["network"] == "threads" else 3600
        if store.practice or token["expires"] > time.time()+margin:
            return account, token["access"]
        try:
            fresh = renew(store, account, token)
        except RemoteError as exc:
            # Networks answer 400 to a renewal they no longer accept. That is about the sign-in, not the post.
            if exc.meaning in ("content", "signin"):
                raise Problem("Sign in to this network again.", 409, "signin") from exc
            raise
        if fresh is token:
            return account, token["access"]
        with store.write() as db:
            saved = db.execute("UPDATE accounts SET token=?,expires=?,handle=? WHERE id=? AND token=?",
                               (store.seal("account:"+key, fresh), fresh["expires"],
                                fresh.get("handle", account["handle"]), key, account["token"])).rowcount
        if saved:
            return account, fresh["access"]
        # The owner signed in again meanwhile, so what they brought is newer than ours.
        with store.read() as db:
            account = one(db, "SELECT * FROM accounts WHERE id=?", key)
        require(account["token"] and account["health"] == "ok", "Sign in to this network again.", 409, "signin")
        return account, store.unseal("account:"+key, account["token"])["access"]


def renew(store, account, token):
    """Trade a token that ends soon for a new one. Returns the same object when that isn't possible yet."""
    network, now = account["network"], time.time()
    alive = token["expires"] > now+60
    if network == "threads":
        require(alive, "Sign in to Threads again.", 409, "signin")
        answer, _ = call(network, "GET", META+"/refresh_access_token",
                         params=dict(grant_type="th_refresh_token", access_token=token["access"]))
        return as_token(answer, token)
    if network == "bluesky":
        answer, _ = call(network, "POST", SKY+"server.refreshSession", headers=bearer(token["refresh"]))
        require(answer["did"] == account["remote"], "Another account answered. Sign in again.", 409, "signin")
        return {**sky_token(answer), "handle": "@"+answer["handle"]}
    if token.get("refresh"):
        return as_token(ask_token(store, network, dict(grant_type="refresh_token", refresh_token=token["refresh"])),
                        token)
    require(alive, "Sign in to LinkedIn again.", 409, "signin")
    return token


def revoke(store, network, token):
    """Ask the network to end access. Best effort: unlinking here must work even when the network is down."""
    try:
        if store.practice:
            return
        if network == "x":
            for value in filter(None, (token.get("refresh"), token["access"])):
                call(network, "POST", X+"/oauth2/revoke", data={"token": value}, auth=app_codes(store, network))
        elif network == "bluesky":
            call(network, "POST", SKY+"server.deleteSession", headers=bearer(token["refresh"]))
    except (RemoteError, httpx.HTTPError, Problem) as exc:
        logging.warning("Couldn’t end access at %s: %s", network, type(exc).__name__)


def unlink(store, account):
    """Forget the access. Planned posts wait on hold until the same account is linked again."""
    with account_lock(account["id"]):
        try:
            token = store.unseal("account:"+account["id"], account["token"]) if account["token"] else None
        except Problem:
            token = None  # Sealed with a key that's gone, so there is nothing to end.
        with store.write() as db:
            require(not first(db, "SELECT id FROM publications WHERE account=? AND state='publishing'", account["id"]),
                    "A post is being sent right now. Try again in a moment.", 409, "busy")
            db.execute("UPDATE accounts SET token=NULL,expires=NULL WHERE id=?", (account["id"],))
            hold(db, account, "unlinked")
            db.execute("DELETE FROM notices WHERE topic=?", ("account:"+account["id"],))
            audit(db, "account unlinked", f"{account['network']} {account['handle']}")
        if token:
            revoke(store, account["network"], token)
