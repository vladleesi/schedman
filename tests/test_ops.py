import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest import mock

from schedmen import link, ops
from schedmen.store import Lock, Store

from .world import ORIGIN, PASSWORD, World, picture


class Backups(World):
    def test_backup_and_restore(self):
        file = self.upload(picture())["id"]
        account = self.account("x")
        self.plan("Later", [account], media=[{"id": file, "alt": "", "small": []}])
        self.plan("Already due by the restore", [account])
        with self.store.write() as db:
            db.execute("UPDATE publications SET due=? WHERE text!='Later'", (time.time()-5,))
        target = self.folder/"copies"
        path = ops.backup(self.store, target)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sessions").fetchone()[0], 0)
        self.assertNotIn(bytes(range(32)).hex().encode(), path.read_bytes())
        new = self.folder/"new"
        new.mkdir()
        self.assertEqual(ops.restore(new, path), 0)
        store = Store(new, bytes(range(32)))
        self.addCleanup(store.close)
        with store.read() as db:
            found = dict(db.execute("SELECT text,state||' '||reason FROM publications").fetchall())
            self.assertEqual(db.execute("SELECT value FROM meta WHERE name='posting'").fetchone()[0], "off")
        self.assertEqual(found, {"Later": "scheduled ", "Already due by the restore": "unconfirmed restored"})
        self.assertTrue((new/"media"/file/"original").is_file())

    def test_restore_refuses_damage_and_keeps_the_old_data(self):
        bad = self.folder/"schedmen-20260101-000000.sqlite"
        good = ops.backup(self.store, self.folder/"c")
        raw = bytearray(good.read_bytes())
        raw[4096:12000] = os.urandom(12000-4096)
        bad.write_bytes(raw)
        before = self.store.path.read_bytes()
        with self.assertRaises((SystemExit, sqlite3.DatabaseError)):
            ops.restore(self.store.folder, bad)
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_restore_works_when_the_current_data_is_damaged(self):
        self.draft(self.body("Keep me"))
        path = ops.backup(self.store, self.folder/"c")
        for name, damage in (("no header", lambda raw: bytes(100)+raw[100:]), ("cut off", lambda raw: raw[:5000])):
            with self.subTest(name):
                broken = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
                spoiled = damage(path.read_bytes())
                (broken/"schedmen.sqlite").write_bytes(spoiled)
                self.assertEqual(ops.restore(broken, path), 0)
                self.assertTrue(ops.intact(broken/"schedmen.sqlite"))
                self.assertEqual(next(broken.glob("before-restore-*.sqlite")).read_bytes(), spoiled)

    def test_restore_never_meets_an_old_journal(self):
        """Someone deleted the broken database by hand and left its journal, which SQLite would play back."""
        self.draft(self.body("Keep me"))
        path = ops.backup(self.store, self.folder/"c")
        self.draft(self.body("Only in the journal"))
        broken = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        journal = Path(f"{self.store.path}-wal").read_bytes()
        self.assertGreater(len(journal), 4096)
        (broken/"schedmen.sqlite-wal").write_bytes(journal)
        ops.restore(broken, path)
        self.assertFalse((broken/"schedmen.sqlite-wal").exists())
        self.assertTrue(ops.intact(broken/"schedmen.sqlite"))
        with closing(sqlite3.connect(broken/"schedmen.sqlite")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM posts").fetchone()[0], 1)

    def test_a_smaller_picture_made_later_reaches_the_backup(self):
        key = self.upload(picture())["id"]
        ops.backup(self.store, self.folder/"c")
        self.post(f"/api/media/{key}/small")
        ops.backup(self.store, self.folder/"c")
        copy = self.folder/"c"/"media"/key/"small"
        self.assertEqual(copy.read_bytes(), (self.store.media/key/"small").read_bytes())
        (self.store.media/key/"small").unlink()
        self.post(f"/api/media/{key}/small")
        self.assertTrue((self.store.media/key/"small").is_file())

    def test_old_backups_go_and_shared_files_stay(self):
        target = self.folder/"copies"
        self.draft(self.body(media=[{"id": self.upload(picture())["id"], "alt": "", "small": []}]))
        path = ops.backup(self.store, target)
        for day in ("01", "02", "03"):
            (target/f"schedmen-202501{day}-030000.sqlite").write_bytes(path.read_bytes())
        (target/"media"/"nobody-needs-this").mkdir()
        (target/"my own file.txt").write_text("x")
        ops.prune(target, 2)
        self.assertEqual(sorted(p.name for p in target.glob("*.sqlite")), ["schedmen-20250103-030000.sqlite", path.name])
        self.assertEqual(len(list((target/"media").iterdir())), 1)
        self.assertTrue((target/"my own file.txt").exists())

    def test_nightly(self):
        keeper = self.app.extensions["keeper"]
        self.assertTrue(keeper.due(time.time()))
        keeper.once()
        self.assertFalse(keeper.due(time.time()))
        self.assertTrue(keeper.due(time.time()+86400))
        self.assertEqual([n["kind"] for n in self.notices()], ["backup"])


class LostKey(World):
    def test_accounts_wait_and_posts_stay(self):
        key = self.account("bluesky")
        self.plan(to=[key])
        with self.store.write() as db:
            self.assertEqual(link.forget_all(db), 1)
        self.assertEqual((self.part()["state"], self.part()["reason"]), ("blocked", "signin"))
        with self.store.read() as db:
            self.assertIsNone(db.execute("SELECT token FROM accounts").fetchone()[0])


class Leaving(World):
    def test_copy_has_everything_but_secrets(self):
        self.account("x")
        self.plan("My words", [self.get("/api/me")["accounts"][0]["id"]], media=[
            {"id": self.upload(picture())["id"], "alt": "", "small": []}])
        ops.export(self.store, self.user)
        with self.http.get("/api/copy", base_url=ORIGIN) as answer:
            raw = answer.get_data()
        path = self.folder/"copy.zip"
        path.write_bytes(raw)
        with zipfile.ZipFile(path) as pack:
            text = pack.read("schedmen.json").decode()
            self.assertEqual(len(pack.namelist()), 2)
        self.assertIn("My words", text)
        self.assertEqual(len(json.loads(text)["publications"]), 1)
        for secret in ("access-x", "refresh-x", "app-secret", "argon2", "token"):
            self.assertNotIn(secret, text)

    def test_delete_waits_for_a_backup_and_a_late_copy_makes_nothing(self):
        self.draft(self.body("Private words"))
        started, go = threading.Event(), threading.Event()
        real = ops.save_backup

        def slow(*args):
            started.set()
            go.wait(10)
            return real(*args)
        with mock.patch.object(ops, "save_backup", slow):
            saving = threading.Thread(target=self.app.extensions["keeper"].once)
            saving.start()
            started.wait(10)
            threading.Timer(.3, go.set).start()
            self.post("/api/delete-account", password=PASSWORD)
            saving.join(10)
        self.assertEqual(list((self.store.folder/"backups").iterdir()), [])
        ops.export(self.store, self.user)
        self.assertEqual(list((self.store.folder/"exports").glob("*")), [])

    def test_delete_everything(self):
        self.net.on("POST", "/2/oauth2/revoke", {})
        self.account("x")
        self.upload(picture())
        self.app.extensions["keeper"].once()
        self.post("/api/delete-account", status=403, password="not this one!")
        self.post("/api/delete-account", password=PASSWORD)
        self.assertEqual(self.get("/api/me", status=401)["kind"], "setup")
        for table in ("profiles", "accounts", "media", "apps", "sessions", "notices"):
            with self.store.read() as db:
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0, table)
        self.assertEqual(list(self.store.media.iterdir()), [])
        self.assertEqual(list((self.store.folder/"backups").iterdir()), [])


class Running(unittest.TestCase):
    """The real program in its own process."""

    def test_lock_between_processes(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        lock = Lock(folder/"lock")
        self.assertTrue(lock.acquire())
        script = "import sys;from schedmen.store import Lock;sys.exit(0 if Lock(sys.argv[1]).acquire() else 7)"

        def other():
            return subprocess.run([sys.executable, "-c", script, str(folder/"lock")], timeout=30, check=False).returncode
        self.assertEqual(other(), 7)
        lock.release()
        self.assertEqual(other(), 0)

    def run_command(self, folder, *words):
        env = {**os.environ, "SCHEDMEN_DATA": str(folder), "PYTHONUTF8": "1"}
        return subprocess.run([sys.executable, "-m", "schedmen", *words], env=env, capture_output=True, text=True,
                              encoding="utf-8", timeout=30, check=False)

    def test_a_lost_or_wrong_key_never_goes_unnoticed(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assertEqual(self.run_command(folder, "check").returncode, 0)
        key = (folder/"master.key").read_text()
        (folder/"master.key").unlink()
        lost = self.run_command(folder, "check")
        self.assertIn("The master key is missing", lost.stderr)
        self.assertFalse((folder/"master.key").exists())
        (folder/"master.key").write_text("ab"*32)
        self.assertIn("belongs to other data", self.run_command(folder, "check").stderr)
        (folder/"master.key").write_text(key)
        self.assertEqual(self.run_command(folder, "check").returncode, 0)
        (folder/"master.key").unlink()
        self.assertIn("Posts, drafts and pictures are safe", self.run_command(folder, "new-key").stdout)
        self.assertNotEqual((folder/"master.key").read_text(), key)
        self.assertEqual(self.run_command(folder, "check").returncode, 0)

    def test_settings_mistakes_stop_the_start(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, value, words in (("SCHEDMEN_ORGIN", "x", "isn’t a setting"), ("SCHEDMEN_PORT", "abc", "whole number"),
                                       ("SCHEDMEN_ORIGIN", "http://example.com", "https://"),
                                       ("SCHEDMEN_ORIGIN", "https://example.com", "SCHEDMEN_BEHIND_PROXY")):
                with self.subTest(name):
                    env = {**os.environ, "SCHEDMEN_DATA": folder, "PYTHONUTF8": "1", name: value}
                    done = subprocess.run([sys.executable, "-m", "schedmen", "serve"], env=env, capture_output=True,
                                          text=True, encoding="utf-8", timeout=30, check=False)
                    self.assertNotEqual(done.returncode, 0)
                    self.assertIn(words, done.stderr)


if __name__ == "__main__":
    unittest.main()
