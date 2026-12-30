"""The owner's account: setup code, password, sessions and limits on guessing."""
import re
import secrets
import threading
import time

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from .rules import fields, text, zone
from .store import audit, digest, first, get_meta, one, require, set_meta, uid

IDLE, ABSOLUTE = 14*86400, 60*86400
TRIES, PAUSE = 5, 900
# Guesses from many addresses together also hit a ceiling. Devices that signed in before are counted on their own, so
# strangers can't use it to keep the owner out.
TRIES_TOTAL = 60
ARGON = dict(length=32, iterations=3, lanes=1, memory_cost=65536)
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
# Each hash needs 64 MB. A small server must not run many at once.
hashing = threading.BoundedSemaphore(2)


def hash_password(password):
    with hashing:
        return Argon2id(salt=secrets.token_bytes(16), **ARGON).derive_phc_encoded(password.encode())


# Verified when the email is unknown, so both answers take the same time.
DECOY = "$argon2id$v=19$m=65536,t=3,p=1$c2NoZWRtZW4tZGVjb3kh$"+"A"*43


def check_password(stored, password):
    with hashing:
        try:
            Argon2id.verify_phc_encoded(password.encode(), stored)
            return True
        except InvalidKey:
            return False


def new_code(db):
    """Make the one-time setup code. Only its hash is stored."""
    code = "".join(secrets.choice(ALPHABET) for _ in range(12))
    set_meta(db, "setup", digest(code))
    return "-".join(code[i:i+4] for i in range(0, 12, 4))


def claimed(db):
    return bool(first(db, "SELECT id FROM users"))


def attempt(store, address, kind, known=False):
    """Count a guess before checking it, so parallel guesses can't slip past the limit."""
    now = time.time()
    with store.write() as db:
        db.execute("DELETE FROM throttle WHERE until<=?", (now,))
        limits = [(f"{kind}:{address}", TRIES, True)]
        if kind == "signin" and not known:
            limits.append(("signin:*", TRIES_TOTAL, False))
        for name, limit, _ in limits:
            row = first(db, "SELECT * FROM throttle WHERE name=?", name)
            require(not row or row["tries"] < limit, "That’s too many tries. You can try again in 15 minutes.",
                    429, "locked")
        for name, _, longer in limits:
            # The shared count ends on time whatever happens, or one guess now and then would keep it going.
            db.execute("""INSERT INTO throttle VALUES(?1,1,?2) ON CONFLICT(name) DO UPDATE SET
                          tries=tries+1,until=CASE WHEN ?3 THEN ?2 ELSE until END""", (name, now+PAUSE, int(longer)))
        return TRIES-one(db, "SELECT tries FROM throttle WHERE name=?", f"{kind}:{address}")["tries"]


def forgive(db, address, kind):
    db.execute("DELETE FROM throttle WHERE name=?", (f"{kind}:{address}",))


def email(value):
    value = text(value, 254, what="email").strip()
    require(re.fullmatch(r"^[^@\s]+@[^@\s][^@\s.]*\.[^@\s]+", value),
            "This email looks incomplete. It should look like name@example.com.", kind="email")
    return value


def password(value):
    require(isinstance(value, str) and 12 <= len(value) <= 200, "Use at least 12 characters.", kind="password")
    return value


def open_session(db, user, device):
    token = secrets.token_urlsafe(32)
    now = time.time()
    db.execute("DELETE FROM sessions WHERE seen<? OR created<?", (now-IDLE, now-ABSOLUTE))
    db.execute("INSERT INTO sessions VALUES(?,?,?,?,?)", (digest(token), user, now, now, device))
    return token


def setup(store, data, address, device):
    fields(data, "code email password zone")
    with store.read() as db:
        require(not claimed(db), "This Schedmen already has an owner. Sign in instead.", 409, "claimed")
    code = re.sub(r"[^A-Z0-9]", "", text(data["code"], 40, True).upper())
    address_email, secret = email(data["email"]), password(data["password"])
    zone(data["zone"])
    attempt(store, address, "setup")
    with store.read() as db:
        expected = get_meta(db, "setup")
    require(expected and secrets.compare_digest(digest(code), expected),
            "That’s not the code. Look in the window where Schedmen started.", 400, "code")
    hashed, user = hash_password(secret), uid()
    with store.write() as db:
        require(not claimed(db), "This Schedmen already has an owner. Sign in instead.", 409, "claimed")
        db.execute("INSERT INTO users(id,email,password,created) VALUES(?,?,?,?)",
                   (user, address_email, hashed, time.time()))
        db.execute("INSERT INTO profiles VALUES(?,?,'Personal','','',?,'window',0,?)",
                   (uid(), user, data["zone"], time.time()))
        db.execute("DELETE FROM meta WHERE name='setup'")
        forgive(db, address, "setup")
        audit(db, "account created")
        return open_session(db, user, device)


def sign_in(store, data, address, device, known=False):
    fields(data, "email password")
    given, secret = text(data["email"], 254, True).strip(), text(data["password"], 200, True)
    left = attempt(store, address, "signin", known)
    with store.read() as db:
        user = first(db, "SELECT * FROM users WHERE email=? COLLATE NOCASE", given)
    valid = check_password(user["password"] if user else DECOY, secret)
    require(user and valid, "That email and password don’t match.", 401, "wrong", left=left)
    with store.write() as db:
        forgive(db, address, "signin")
        audit(db, "signed in", device)
        return open_session(db, user["id"], device)


def session(store, token):
    """Return the signed-in session with its user, or None. Activity is written at most hourly."""
    if not token:
        return None
    now = time.time()
    with store.read() as db:
        found = first(db, """SELECT s.id,s.user,s.seen,u.email FROM sessions s JOIN users u ON u.id=s.user
            WHERE s.id=? AND s.seen>? AND s.created>?""", digest(token), now-IDLE, now-ABSOLUTE)
    if found and now-found["seen"] > 3600:
        with store.write() as db:
            db.execute("UPDATE sessions SET seen=? WHERE id=?", (now, found["id"]))
    return found


def confirm(store, user, secret, address):
    """Ask for the password again before something that can't be undone."""
    left = attempt(store, address, "confirm")
    with store.read() as db:
        stored = one(db, "SELECT password FROM users WHERE id=?", user)["password"]
    require(isinstance(secret, str) and len(secret) <= 200 and check_password(stored, secret),
            "That’s not your password.", 403, "wrong", left=left)
    with store.write() as db:
        forgive(db, address, "confirm")


def change_password(store, session_row, data, address):
    fields(data, "old new")
    new = password(data["new"])
    confirm(store, session_row["user"], data["old"], address)
    hashed = hash_password(new)
    with store.write() as db:
        db.execute("UPDATE users SET password=? WHERE id=?", (hashed, session_row["user"]))
        db.execute("DELETE FROM sessions WHERE user=? AND id!=?", (session_row["user"], session_row["id"]))
        audit(db, "password changed")
