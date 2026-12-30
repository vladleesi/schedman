"""Backups, restore, the data copy for the owner, and cleanup."""
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import media, posts
from .auth import new_code
from .link import revoke
from .store import Problem, audit, first, get_meta, notify, require, rows, set_meta, uid

# Backing up, packing a copy and deleting everything must never overlap, or deleted things could come back.
filing = threading.Lock()
COPY_DAYS = 7
NOTICE_DAYS = 30
STAMP = re.compile(r"schedmen-(\d{8}-\d{6})\.sqlite")


def intact(path):
    with closing(sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)) as db:
        return (db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                and not db.execute("PRAGMA foreign_key_check").fetchone())


def backup(store, target, keep=0):
    """Copy the database while posts keep going out, then the files it names.

    A file never changes once it is there, so all backups in a folder share one copy of each. The master key is
    left out on purpose: a stolen backup then holds no usable access to any network.
    """
    with filing:
        return save_backup(store, Path(target), keep)


def save_backup(store, target, keep):
    pool = target/"media"
    pool.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = target/f"schedmen-{datetime.now():%Y%m%d-%H%M%S}.sqlite"
    temporary = path.with_suffix(".new")
    temporary.unlink(missing_ok=True)
    os.close(os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    try:
        with closing(sqlite3.connect(store.path)) as source, closing(sqlite3.connect(temporary)) as copy:
            source.backup(copy, pages=256, sleep=.01)
            copy.execute("PRAGMA journal_mode=DELETE")
            copy.execute("DELETE FROM sessions")
            copy.execute("DELETE FROM grants")
            copy.commit()
            wanted = [row[0] for row in copy.execute("SELECT id FROM media WHERE state='ready'")]
        for key in wanted:
            source_folder, copy_folder = store.media/key, pool/key
            if source_folder.is_dir() and copy_folder.is_dir():
                # A smaller version may have been made since the last backup.
                for path_ in source_folder.iterdir():
                    if path_.suffix != ".new" and not (copy_folder/path_.name).exists():
                        shutil.copyfile(path_, copy_folder/(path_.name+".new"))
                        os.replace(copy_folder/(path_.name+".new"), copy_folder/path_.name)
            elif source_folder.is_dir():
                unfinished = pool/(key+".new")
                shutil.rmtree(unfinished, ignore_errors=True)
                shutil.copytree(source_folder, unfinished)
                os.replace(unfinished, copy_folder)
        if not intact(temporary):
            raise Problem("The backup didn’t pass its check.", 500)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    if keep:
        prune(target, keep)
    return path


def prune(target, keep):
    """Drop the oldest backups, then the shared files none of the rest needs."""
    found = sorted(path for path in target.iterdir() if STAMP.fullmatch(path.name))
    for path in found[:-keep]:
        path.unlink()
    needed = set()
    for path in found[-keep:]:
        with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as db:
            needed |= {row[0] for row in db.execute("SELECT id FROM media")}
    for folder in (target/"media").iterdir():
        if folder.name.removesuffix(".new") not in needed:
            shutil.rmtree(folder, ignore_errors=True)


def restore(folder, source):
    """Put a backup in place of the current data. Call only while holding the lock.

    Posting is off afterwards. Anything due since the backup was made may already be online, so it waits for
    the owner's check. The replaced database stays next to the new one.
    """
    folder, source = Path(folder), Path(source)
    match = STAMP.fullmatch(source.name)
    if not match or not source.is_file():
        raise SystemExit("Choose a file named like schedmen-20261231-030000.sqlite.")
    if not intact(source):
        raise SystemExit("This backup is damaged. Choose another one. Nothing was changed.")
    path = folder/"schedmen.sqlite"
    fresh = folder/"restore.new"
    shutil.copyfile(source, fresh)
    os.chmod(fresh, 0o600)
    (folder/"media").mkdir(mode=0o700, exist_ok=True)
    now, made = time.time(), datetime.strptime(match[1], "%Y%m%d-%H%M%S").timestamp()
    with closing(sqlite3.connect(fresh, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        for table in ("sessions", "grants"):
            db.execute("DELETE FROM "+table)  # noqa: S608 only fixed names from the code
        set_meta(db, "posting", "off")
        set_meta(db, "restored", int(made))
        for row in rows(db, """SELECT * FROM publications WHERE state='publishing' OR
                               (state IN ('scheduled','retry','preparing') AND due<=?)""", now):
            posts.finish(db, row, "unconfirmed", "restored", wake=now)
        db.execute("UPDATE publications SET owner=NULL,lease=NULL,state=CASE state WHEN 'preparing' THEN 'scheduled' "
                   "ELSE state END WHERE owner IS NOT NULL")
        audit(db, "backup restored", source.name)
        keys = [row["id"] for row in rows(db, "SELECT id FROM media WHERE state='ready'")]
        db.execute("COMMIT")
    missing = 0
    for key in keys:
        if not (folder/"media"/key).is_dir():
            if (source.parent/"media"/key).is_dir():
                shutil.copytree(source.parent/"media"/key, folder/"media"/key)
            else:
                missing += 1
    if path.exists():
        try:
            with closing(sqlite3.connect(path)) as old:
                old.execute("PRAGMA journal_mode=DELETE")
        except sqlite3.DatabaseError:
            pass  # A damaged database is a good reason to restore. It is kept as it is.
    for ending in ("", "-wal", "-shm"):
        # The new database must never meet the old one's journal.
        if Path(f"{path}{ending}").exists():
            os.replace(f"{path}{ending}", folder/f"before-restore-{int(now)}.sqlite{ending}")
    os.replace(fresh, path)
    return missing


def export(store, user):
    """Pack everything the owner made into one ZIP. Access tokens, app secrets and the password stay out."""
    try:
        with filing:
            with store.read() as db:
                if not first(db, "SELECT id FROM users WHERE id=?", user):
                    return  # Everything was deleted while this waited.
            pack_copy(store, user)
    finally:
        store.release()


def pack_copy(store, user):
    target = store.folder/"exports"
    target.mkdir(mode=0o700, exist_ok=True)
    path = target/(uid()+".zip")
    try:
        with store.read() as db:
            mine = "profile IN (SELECT id FROM profiles WHERE user=?)"
            data = {
                "about": "Everything you made in Schedmen. Times are seconds since 1970 in UTC.",
                "owner": first(db, "SELECT email,created FROM users WHERE id=?", user),
                "profiles": rows(db, "SELECT id,name,about,zone,late,hidden,created FROM profiles WHERE user=?", user),
                "accounts": rows(db, f"SELECT id,profile,network,remote,handle,name,created FROM accounts WHERE {mine}", user),  # noqa: S608 only fixed names from the code
                "posts": [dict(row, body=json.loads(row["body"])) for row in
                          rows(db, f"SELECT id,profile,state,title,body,updated FROM posts WHERE {mine}", user)],  # noqa: S608 only fixed names from the code
                "publications": [dict(row, media=json.loads(row["media"])) for row in rows(
                    db, f"""SELECT id,post,profile,account,network,text,media,due,local,zone,late,state,reason,remote,url,
                    sent,confirmed,created FROM publications WHERE {mine}""", user)],  # noqa: S608 only fixed names from the code
                "events": rows(db, f"""SELECT publication,at,kind,detail FROM events WHERE publication IN
                    (SELECT id FROM publications WHERE {mine})""", user),  # noqa: S608 only fixed names from the code
                "charges": rows(db, "SELECT * FROM charges"),
            }
            files = rows(db, f"SELECT id,name,size FROM media WHERE state='ready' AND {mine}", user)  # noqa: S608 only fixed names from the code
        data["files"] = files
        need = sum(row["size"] for row in files)
        require(shutil.disk_usage(target).free > need+200*media.MB, "There’s not enough space for a copy.", 507, "space")
        with zipfile.ZipFile(path.with_suffix(".new"), "w", zipfile.ZIP_STORED) as pack:
            pack.writestr("schedmen.json", json.dumps(data, ensure_ascii=False, indent=1), zipfile.ZIP_DEFLATED)
            for row in files:
                original = media.folder(store, row["id"])/"original"
                if original.is_file():
                    ending = Path(row["name"]).suffix[:8]
                    pack.write(original, f"media/{row['id']}{ending if re.fullmatch(r'[.]\w+', ending) else ''}")
        os.replace(path.with_suffix(".new"), path)
        with store.write() as db:
            for old in target.glob("*.zip"):
                if old != path:
                    old.unlink(missing_ok=True)
            set_meta(db, "export", json.dumps(dict(state="ready", file=path.name, size=path.stat().st_size, at=time.time())))
            notify(db, "export", "export", size=path.stat().st_size, at=int(time.time()))
    except (OSError, Problem, sqlite3.Error) as exc:
        logging.error("The data copy failed: %s", type(exc).__name__)
        path.with_suffix(".new").unlink(missing_ok=True)
        with store.write() as db:
            set_meta(db, "export", json.dumps(dict(state="failed", at=time.time())))


def erase(store, user, backups):
    """Delete the owner and everything they made, including backups. Returns a new setup code."""
    require(filing.acquire(timeout=20), "A backup is being made right now. Try again in a few minutes.", 409, "busy")
    try:
        return erase_all(store, user, backups)
    finally:
        filing.release()


def erase_all(store, user, backups):
    with store.write() as db:
        require(not first(db, "SELECT id FROM publications WHERE state='publishing'"),
                "A post is being sent right now. Try again in a moment.", 409, "busy")
        tokens = [(row["network"], store.unseal("account:"+row["id"], row["token"])) for row in
                  rows(db, "SELECT id,network,token FROM accounts WHERE token IS NOT NULL")]
        set_meta(db, "posting", "off")
    for network, token in tokens:
        revoke(store, network, token)
    with store.write() as db:
        db.execute("DELETE FROM users WHERE id=?", (user,))
        for table in ("apps", "charges", "notices", "receipts", "audit", "throttle"):
            db.execute("DELETE FROM "+table)  # noqa: S608 only fixed names from the code
        db.execute("DELETE FROM meta WHERE name IN ('cap','export','restored','posting','backup','backup_error')")
        code = new_code(db)
    store.connection().execute("VACUUM")
    store.connection().execute("PRAGMA wal_checkpoint(TRUNCATE)")
    found = [*store.media.iterdir(), *(store.folder/"exports").glob("*"), *store.folder.glob("before-restore-*.sqlite*")]
    if Path(backups).is_dir():
        found += [path for path in Path(backups).iterdir() if STAMP.fullmatch(path.name) or path.name == "media"]
    for path in found:
        try:
            shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
        except OSError as exc:
            # Windows refuses while something reads the file, for example a download that is still running.
            logging.error("Delete %s yourself, it was in use: %s", path, type(exc).__name__)
    return code


def space(store):
    usage = shutil.disk_usage(store.folder)
    return usage.free/usage.total


class Keeper:
    """Runs the nightly backup and the cleanup in the background."""

    def __init__(self, store, backups, keep, hour):
        self.store, self.backups, self.keep, self.hour = store, Path(backups), keep, hour
        self.stop = threading.Event()

    def due(self, now):
        """Whether the backup hour has passed since the last good backup, with an hour between failed tries."""
        with self.store.read() as db:
            last, tried = float(get_meta(db, "backup", 0)), float(get_meta(db, "backup_try", 0))
        moment = datetime.fromtimestamp(now)
        planned = moment.replace(hour=self.hour, minute=0, second=0, microsecond=0).timestamp()
        planned -= 86400 if planned > now else 0
        return last < planned and now-tried > 3600

    def once(self):
        now = time.time()
        with self.store.read() as db:
            if not first(db, "SELECT id FROM users"):
                return
        if self.keep and self.due(now):
            with self.store.write() as db:
                set_meta(db, "backup_try", now)
            try:
                backup(self.store, self.backups, self.keep)
                with self.store.write() as db:
                    set_meta(db, "backup", now)
                    db.execute("DELETE FROM meta WHERE name='backup_error'")
                    notify(db, "backup", "backup")
            except (OSError, sqlite3.Error, Problem) as exc:
                logging.error("Backup failed: %s", type(exc).__name__)
                with self.store.write() as db:
                    set_meta(db, "backup_error", "space" if getattr(exc, "errno", 0) == 28 else "other")
                    if now-float(get_meta(db, "backup", 0)) > 2*86400:
                        notify(db, "backup", "backup failed")
        self.clean(now)

    def clean(self, now):
        media.sweep(self.store)
        with self.store.write() as db:
            db.execute("DELETE FROM posts WHERE state='trash' AND updated<?", (now-86400,))
            db.execute("DELETE FROM notices WHERE at<?", (now-NOTICE_DAYS*86400,))
            db.execute("DELETE FROM receipts WHERE at<?", (now-7*86400,))
            db.execute("DELETE FROM grants WHERE expires<?", (now,))
            db.execute("DELETE FROM audit WHERE at<?", (now-365*86400,))
        for path in (self.store.folder/"exports").glob("*"):
            if now-path.stat().st_mtime > COPY_DAYS*86400:
                path.unlink(missing_ok=True)

    def run(self):
        while not self.stop.wait(20):
            try:
                self.once()
            except (OSError, sqlite3.Error, Problem) as exc:
                logging.error("Cleanup failed: %s", type(exc).__name__)
            self.stop.wait(580)
