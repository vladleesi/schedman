"""Command line: run Schedmen, back it up, restore it, check it, set a new password, or replace a lost key."""
import argparse
import getpass
import logging
import os
import re
import select
import signal
import sys
import threading
from pathlib import Path

from waitress import create_server

from . import __version__, auth, link, media, ops
from .store import Lock, Store, audit, first, load_key, require
from .web import Config, create, print_code


def number(name, default, low, high):
    value = os.getenv(name, str(default))
    if not value.isdecimal() or not low <= int(value) <= high:
        raise SystemExit(f"{name} must be a whole number from {low} to {high}.")
    return int(value)


def switch(name):
    value = os.getenv(name, "0")
    if value not in ("0", "1"):
        raise SystemExit(f"{name} must be 0 or 1.")
    return value == "1"


def settings(new_key=False):
    """Read the environment and refuse anything unclear, so mistakes show up at the start."""
    known = {"DATA", "KEY_FILE", "ORIGIN", "HOST", "PORT", "PRACTICE", "BEHIND_PROXY", "MAX_UPLOAD_MB", "BACKUPS",
             "BACKUPS_KEEP", "BACKUP_HOUR", "LINKEDIN_VERSION", "TAG"}
    for name in os.environ:
        if name.startswith("SCHEDMEN_") and name.removeprefix("SCHEDMEN_") not in known:
            raise SystemExit(f"{name} isn’t a setting. Check its spelling.")
    folder = Path(os.getenv("SCHEDMEN_DATA", "data/schedmen"))
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    port = number("SCHEDMEN_PORT", 8787, 1, 65535)
    origin = os.getenv("SCHEDMEN_ORIGIN", f"http://127.0.0.1:{port}").rstrip("/")
    if origin.startswith("https://") and not switch("SCHEDMEN_BEHIND_PROXY"):
        raise SystemExit("An https:// address needs a proxy such as Caddy in front of Schedmen. Set "
                         "SCHEDMEN_BEHIND_PROXY to 1, or all visitors would share one sign-in limit.")
    version = os.getenv("SCHEDMEN_LINKEDIN_VERSION", "202611")
    if not re.fullmatch(r"20\d{4}", version):
        raise SystemExit("SCHEDMEN_LINKEDIN_VERSION must look like 202611.")
    return Config(
        folder=folder, origin=origin,
        key=load_key(os.getenv("SCHEDMEN_KEY_FILE") or folder/"master.key",
                     create=new_key or not (folder/"schedmen.sqlite").exists()),
        practice=switch("SCHEDMEN_PRACTICE"), proxy=switch("SCHEDMEN_BEHIND_PROXY"),
        upload=number("SCHEDMEN_MAX_UPLOAD_MB", 200, 1, 1000)*media.MB,
        backups=Path(os.getenv("SCHEDMEN_BACKUPS") or folder/"backups"),
        keep=number("SCHEDMEN_BACKUPS_KEEP", 7, 0, 365), hour=number("SCHEDMEN_BACKUP_HOUR", 3, 0, 23),
        extra=dict(host=os.getenv("SCHEDMEN_HOST", "127.0.0.1"), port=port))


def serve(config):
    app = create(config)
    store, worker, lock, keeper = (app.extensions[name] for name in ("store", "worker", "lock", "keeper"))
    stopping = threading.Event()

    def post_when_alone():
        """Only the copy that holds the lock sends. A second one waits and takes over when the first stops."""
        said = False
        while not lock.acquire():
            if not said:
                logging.warning("Another Schedmen uses this data. This one waits and won’t post.")
                said = True
            if stopping.wait(5):
                return
        with store.write() as db:
            code = None if first(db, "SELECT id FROM users") else auth.new_code(db)
        if code:
            print_code(code)
        cleaner = threading.Thread(target=keeper.run, name="keeper")
        cleaner.start()
        worker.run()
        cleaner.join()
    sender = threading.Thread(target=post_when_alone, name="dispatcher")
    # Service managers stop with SIGTERM. Leaving through finally lets a send that is under way finish.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    server = create_server(app, host=config.extra["host"], port=config.extra["port"], threads=6, connection_limit=400,
                           asyncore_use_poll=hasattr(select, "poll"),
                           max_request_body_size=media.PIECE+1, channel_timeout=60, ident=None, expose_tracebacks=False,
                           clear_untrusted_proxy_headers=False)
    sender.start()
    print(f"Schedmen {__version__} is on at {config.origin}"+(" in practice mode" if config.practice else ""), flush=True)
    try:
        server.run()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        stopping.set()
        worker.stop.set()
        keeper.stop.set()
        worker.poke()
        sender.join()
        server.close()
        store.close()
        lock.release()


def alone(config):
    lock = Lock(config.folder/"lock")
    if not lock.acquire():
        raise SystemExit("Schedmen is running. Stop it first.")
    return lock


def main():
    parser = argparse.ArgumentParser(prog="schedmen", description="Plan posts for X, Bluesky, Threads and LinkedIn.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="run Schedmen")
    commands.add_parser("check", help="check the database")
    commands.add_parser("reset-password", help="set a new password for the owner")
    saving = commands.add_parser("backup", help="make a backup while Schedmen runs")
    saving.add_argument("--to", type=Path, help="folder for the backup")
    bringing = commands.add_parser("restore", help="replace the data with a backup")
    bringing.add_argument("file", type=Path)
    commands.add_parser("new-key", help="start over with a new master key when the old one is lost")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # Its request lines can contain tokens.
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    config = settings(args.command == "new-key")
    if args.command == "serve":
        serve(config)
        return
    if args.command == "restore":
        lock = alone(config)
        missing = ops.restore(config.folder, args.file)
        lock.release()
        print("The backup is in place. Posting is off until you check the posts and switch it on.")
        if missing:
            print(f"{missing} pictures or videos weren’t in the backup folder.")
        return
    if args.command == "new-key":
        lock = alone(config)
        store = Store(config.folder, config.key, config.practice, new_key=True)
        with store.write() as db:
            count = link.forget_all(db)
        store.close()
        lock.release()
        print(f"Done. {count} accounts need linking again, and the codes in Network setup are gone. "
              "Posts, drafts and pictures are safe.")
        return
    store = Store(config.folder, config.key, config.practice)
    if args.command == "backup":
        print("Saved", ops.backup(store, args.to or config.backups))
        print("The master key isn’t in it. Keep your own copy of", os.getenv("SCHEDMEN_KEY_FILE")
              or config.folder/"master.key")
    elif args.command == "check":
        if not ops.intact(store.path):
            raise SystemExit("The database is damaged. Restore a backup.")
        print("The database is fine.")
    else:
        with store.read() as db:
            require(first(db, "SELECT id FROM users"), "Nobody has set up this Schedmen yet.")
        secret = auth.password(getpass.getpass("New password, at least 12 characters: "))
        hashed = auth.hash_password(secret)
        with store.write() as db:
            db.execute("UPDATE users SET password=?", (hashed,))
            db.execute("DELETE FROM sessions")
            db.execute("DELETE FROM throttle")
            audit(db, "password reset on the server")
        print("Done. Everybody was signed out.")
    store.close()


if __name__ == "__main__":
    main()
