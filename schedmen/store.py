"""SQLite storage, sealing of secrets and the lock that keeps a second copy from posting."""
import hashlib
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

SCHEMA = 1


class Problem(Exception):
    """A failure that is safe to show. `kind` lets the page choose its own words."""

    def __init__(self, message, status=400, kind="", **more):
        super().__init__(message)
        self.status, self.kind, self.more = status, kind, more


def require(valid, message="That request doesn’t look right.", status=400, kind="", **more):
    if not valid:
        raise Problem(message, status, kind, **more)


def uid():
    return secrets.token_hex(12)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def rows(db, sql, *args):
    return [dict(row) for row in db.execute(sql, args)]


def first(db, sql, *args):
    """Return one row as a dict, or None when nothing matches."""
    row = db.execute(sql, args).fetchone()
    return dict(row) if row else None


def one(db, sql, *args):
    """Return one row. Missing and foreign records look the same to the caller."""
    row = first(db, sql, *args)
    require(row, "It belongs to somebody else, or it was deleted.", 404, "gone")
    return row


def get_meta(db, name, default=""):
    row = db.execute("SELECT value FROM meta WHERE name=?", (name,)).fetchone()
    return row[0] if row else default


def set_meta(db, name, value):
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (name, str(value)))


def audit(db, action, detail=""):
    """Record a sensitive action. Never pass secrets or post text."""
    db.execute("INSERT INTO audit(at,action,detail) VALUES(?,?,?)", (time.time(), action, detail))


def notify(db, topic, kind, profile=None, **detail):
    """Add an update, or refresh the existing one about the same thing."""
    db.execute("""INSERT INTO notices(topic,profile,kind,detail,at) VALUES(?,?,?,?,?)
        ON CONFLICT(topic) DO UPDATE SET kind=excluded.kind,detail=excluded.detail,at=excluded.at,
        read=CASE WHEN kind=excluded.kind AND detail=excluded.detail THEN read ELSE 0 END""",
               (topic, profile, kind, json.dumps(detail), time.time()))


class Lock:
    """An operating system lock on the data folder. It vanishes with the process that holds it."""

    def __init__(self, path):
        self.path, self.file, self.held = Path(path), None, False

    def acquire(self):
        if self.held:
            return True
        file = open(self.path, "a+b")  # noqa: SIM115 - stays open for as long as the lock is held
        try:
            if os.name == "nt":
                import msvcrt
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            file.close()
            return False
        self.file, self.held = file, True
        return True

    def release(self):
        if self.held:
            self.held = False
            self.file.close()


def load_key(path, create=True):
    """Read the master key, creating it on first use. The file never leaves this computer by itself."""
    path = Path(path)
    if not path.exists():
        if not create:
            raise SystemExit(f"The master key is missing. Put your own copy back at {path}. If it’s lost for good, "
                             "run “new-key” and link your accounts again.")
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
            file.write(secrets.token_hex(32))
            file.flush()
            os.fsync(file.fileno())
    try:
        key = bytes.fromhex(path.read_text().strip())
    except ValueError as exc:
        raise SystemExit(f"The key in {path} is damaged. Restore it from your own copy.") from exc
    if len(key) != 32:
        raise SystemExit(f"The key in {path} must be 64 hexadecimal characters.")
    return key


class Store:
    """Per-thread connections in WAL mode. Writers queue in this process instead of polling SQLite."""

    def __init__(self, folder, key, practice=False, new_key=False):
        self.folder = Path(folder)
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.media = self.folder/"media"
        self.media.mkdir(mode=0o700, exist_ok=True)
        self.path = self.folder/"schedmen.sqlite"
        self.practice = practice
        self.local = threading.local()
        self.writer = threading.RLock()
        self.opened = []
        self.changes = 0
        self.boot = secrets.token_hex(4)
        self.cipher = AESGCM(self.derive(key, b"seal"))
        self.signing = self.derive(key, b"links")
        with self.write() as db:
            found = get_meta(db, "schema") if db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone() else ""
            if found and int(found) > SCHEMA:
                raise SystemExit("This data was saved by a newer Schedmen. Install that version.")
            for statement in Path(__file__).with_name("schema.sql").read_text("utf-8").split(";\n"):
                db.execute(statement)
            set_meta(db, "schema", SCHEMA)
            mode = "practice" if practice else "real"
            if get_meta(db, "mode", mode) != mode:
                raise SystemExit("Practice and real data can’t share a folder. Choose another one.")
            set_meta(db, "mode", mode)
            check = self.derive(key, b"check").hex()
            if get_meta(db, "key", check) != check and not new_key:
                raise SystemExit("This master key belongs to other data. Put the right one back. If it’s lost for good, "
                                 "run “new-key” and link your accounts again.")
            set_meta(db, "key", check)

    @staticmethod
    def derive(key, purpose):
        return HKDF(SHA256(), 32, None, b"schedmen/"+purpose).derive(key)

    def connection(self):
        db = getattr(self.local, "db", None)
        if db is None:
            db = sqlite3.connect(self.path, timeout=5, isolation_level=None, check_same_thread=False)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA cache_size=-8000")
            db.execute("PRAGMA trusted_schema=OFF")
            self.local.db = db
            self.opened.append(db)
        return db

    @contextmanager
    def read(self):
        db = self.connection()
        db.execute("BEGIN")
        try:
            yield db
        finally:
            db.execute("ROLLBACK")

    @contextmanager
    def write(self):
        """Commit is durable before this returns. Never do network work inside."""
        with self.writer:
            db = self.connection()
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            self.changes += 1

    def close(self):
        for db in self.opened:
            db.close()
        self.opened.clear()
        self.local = threading.local()

    def release(self):
        """Close this thread's connection. Threads that end must call it, or their connections pile up."""
        db = getattr(self.local, "db", None)
        if db is not None:
            self.local.db = None
            self.opened.remove(db)
            db.close()

    @property
    def version(self):
        return f"{self.boot}.{self.changes}"

    def seal(self, purpose, data):
        """Encrypt JSON. `purpose` binds the value to one record, so rows can't be swapped."""
        nonce = secrets.token_bytes(12)
        return nonce+self.cipher.encrypt(nonce, json.dumps(data).encode(), purpose.encode())

    def unseal(self, purpose, blob):
        try:
            return json.loads(self.cipher.decrypt(blob[:12], blob[12:], purpose.encode()))
        except InvalidTag as exc:
            raise Problem("Saved access can’t be opened with this key. Sign in to the network again.",
                          409, "key") from exc
