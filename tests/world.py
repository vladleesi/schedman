"""A whole Schedmen in a temporary folder, with a fake internet behind the real HTTP client."""
import functools
import io
import json
import shutil
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

import httpx
from PIL import Image

from schedmen import auth, link, networks
from schedmen.store import get_meta, one, rows, set_meta, uid
from schedmen.web import Config, create

ORIGIN = "https://plan.example.com"
PASSWORD = "three random words"
HEADERS = {"Origin": ORIGIN, "X-Schedmen": "1"}
REAL_CLIENT = httpx.Client
FAST = dict(length=32, iterations=1, lanes=1, memory_cost=8)


class Internet:
    """Answers requests from rules added by each test, newest first, and remembers every request."""

    def __init__(self):
        self.rules, self.seen = [], []

    def on(self, method, part, answer):
        self.rules.insert(0, (method, part, answer))

    def handle(self, request):
        request.read()
        self.seen.append(request)
        for method, part, answer in self.rules:
            if request.method == method and part in str(request.url):
                result = answer(request) if callable(answer) else answer
                if isinstance(result, Exception):
                    raise result
                if isinstance(result, httpx.Response):
                    return result
                return httpx.Response(200, json=result)
        raise AssertionError(f"Unexpected request {request.method} {request.url}")

    def count(self, method, part):
        return sum(r.method == method and part in str(r.url) for r in self.seen)

    def last(self, method, part):
        return next(r for r in reversed(self.seen) if r.method == method and part in str(r.url))


class World(unittest.TestCase):
    practice = False

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="schedmen-test-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.net = Internet()
        fake = functools.partial(REAL_CLIENT, transport=httpx.MockTransport(self.net.handle))
        for patch in (mock.patch.object(networks.httpx, "Client", fake), mock.patch.object(auth, "ARGON", FAST),
                      mock.patch.object(networks.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)
        networks.Skew.value, networks.Skew.checked = 0.0, 1.0
        self.app = create(Config(self.folder/"data", bytes(range(32)), ORIGIN, self.practice))
        self.store, self.worker, self.lock = (self.app.extensions[k] for k in ("store", "worker", "lock"))
        self.addCleanup(self.lock.release)
        self.addCleanup(self.store.close)
        self.lock.acquire()
        self.worker.clock.verified = True
        self.worker.clock.next_check = float("inf")
        self.http = self.browser()
        with self.store.write() as db:
            code = auth.new_code(db)
        self.post("/api/setup", code=code, email="me@example.com", password=PASSWORD, zone="America/Costa_Rica")
        self.profile = self.get("/api/me")["profiles"][0]["id"]
        with self.store.read() as db:
            self.user = one(db, "SELECT id FROM users")["id"]

    def browser(self):
        return self.app.test_client()

    def post(self, path, http=None, status=200, **data):
        answer = (http or self.http).post(path, json=data, headers=HEADERS, base_url=ORIGIN)
        self.assertEqual(answer.status_code, status, answer.get_data(as_text=True)[:500])
        return answer.get_json()

    def get(self, path, http=None, status=200):
        answer = (http or self.http).get(path, base_url=ORIGIN)
        self.assertEqual(answer.status_code, status, answer.get_data(as_text=True)[:500])
        return answer.get_json()

    def account(self, network, handle="@me", profile=None, remote=None, expires=30*86400, **token):
        key = uid()
        data = dict(access="access-"+network, refresh="refresh-"+network, expires=time.time()+expires, **token)
        with self.store.write() as db:
            db.execute("""INSERT INTO accounts(id,profile,network,remote,handle,name,token,expires,health,created)
                VALUES(?,?,?,?,?,?,?,?,'ok',?)""", (key, profile or self.profile, network, remote or "remote-"+network,
                handle, "Me", self.store.seal("account:"+key, data), data["expires"], time.time()))
            if network != "bluesky":
                db.execute("INSERT OR IGNORE INTO apps VALUES(?,?,?,?)",
                           (network, "client", self.store.seal("app:"+network, "app-secret"), time.time()))
        return key

    def body(self, text="Hello there", to=(), **more):
        soon = datetime.fromtimestamp(time.time()+86400, UTC).strftime("%Y-%m-%dT%H:%M")
        when = dict(mode="pick", local=soon, zone="UTC", fold=None, late="")
        when.update(more.pop("when", {}))
        return dict(text=text, media=[], own={}, to=list(to), split=False, at={}) | more | dict(when=when)

    def draft(self, body, profile=None):
        return self.post("/api/draft", profile=profile or self.profile, body=body)

    def plan(self, text="Hello there", to=(), status=200, skip=(), **more):
        saved = self.draft(self.body(text, to, **more))
        return self.post("/api/schedule", status=status, id=saved["id"], revision=saved["revision"],
                         key=uid(), skip=list(skip))

    def parts(self, where="1", *args):
        with self.store.read() as db:
            return rows(db, f"SELECT * FROM publications WHERE {where} ORDER BY created,id", *args)

    def part(self):
        found = self.parts()
        self.assertEqual(len(found), 1)
        return found[0]

    def shift(self, seconds, where="1", *args):
        """Move planned posts in time, as if the clock had moved the other way."""
        with self.store.write() as db:
            db.execute(f"UPDATE publications SET due=due+?,wake=wake+? WHERE {where}", (seconds, seconds, *args))

    def make_due(self, late=1):
        with self.store.write() as db:
            db.execute("UPDATE publications SET due=?,wake=0", (time.time()-late,))

    def run_all(self, limit=20):
        """Do everything that is ready right now, one step after another."""
        steps = 0
        while (job := self.worker.claim()) and steps < limit:
            self.worker.process(job)
            steps += 1
        return steps

    def meta(self, name, value=None):
        with self.store.write() as db:
            if value is not None:
                set_meta(db, name, value)
            return get_meta(db, name)

    def notices(self):
        return self.get("/api/updates")["items"]

    def upload(self, raw, name="picture.png", status=200, profile=None):
        begun = self.post("/api/media", profile=profile or self.profile, name=name, size=len(raw))
        for at in range(0, len(raw), begun["piece"]):
            answer = self.http.put(f"/api/media/{begun['id']}?at={at}", data=raw[at:at+begun["piece"]],
                                   headers=HEADERS, base_url=ORIGIN)
            self.assertEqual(answer.status_code, 200, answer.get_data(as_text=True))
        return self.post(f"/api/media/{begun['id']}/finish", status=status)


def picture(size=(64, 48), kind="PNG", mode="RGB", **save):
    out = io.BytesIO()
    Image.new(mode, size, "teal").save(out, kind, **save)
    return out.getvalue()


def box(kind, *content):
    body = b"".join(content)
    return (len(body)+8).to_bytes(4, "big")+kind+body


def movie(seconds=5, codec=b"avc1", private=b"", tail=b"", filler=100, extra=b""):
    """A tiny file with the real structure of an MP4, without any actual picture data."""
    head = box(b"mvhd", bytes(12), (1000).to_bytes(4, "big"), (seconds*1000).to_bytes(4, "big"), bytes(80))
    matrix = b"".join(v.to_bytes(4, "big") for v in (65536, 0, 0, 0, 65536, 0, 0, 0, 1 << 30))
    shape = box(b"tkhd", bytes(40), matrix, (640 << 16).to_bytes(4, "big"), (360 << 16).to_bytes(4, "big"))
    table = box(b"stsd", bytes(4), (1).to_bytes(4, "big"), box(codec, bytes(20)))
    track = box(b"trak", shape, box(b"mdia", box(b"hdlr", bytes(8), b"vide", bytes(12)), box(b"minf", box(b"stbl", table))))
    return box(b"ftyp", b"isom", bytes(4))+box(b"moov", head, track, extra, private)+box(b"mdat", bytes(filler))+tail


__all__ = ["HEADERS", "ORIGIN", "PASSWORD", "Internet", "World", "box", "json", "link", "movie", "picture"]
