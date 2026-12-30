"""Speed on a busy personal workload. Run on an idle computer: python -m tests.benchmark

Fills a practice folder with 5,000 past posts and 500 planned ones, serves it the way the real app does, and measures
answers over HTTP, how late posts leave, and what Schedmen uses while it waits. Contacts nobody.
"""
import http.client
import json
import math
import os
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

from waitress import create_server

from schedmen import auth
from schedmen.store import uid
from schedmen.web import Config, create

PAST, PLANNED, DUE = 5000, 500, 60


def memory():
    if sys.platform == "win32":
        import ctypes
        values = (ctypes.c_size_t*12)()
        if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), values, ctypes.sizeof(values)):
            raise OSError("memory")
        return values[2]/2**20
    return int(Path("/proc/self/statm").read_text(encoding="ascii").split()[1])*os.sysconf("SC_PAGE_SIZE")/2**20


def at(values, share):
    return sorted(values)[math.ceil(len(values)*share)-1]


def add(db, profile, account, network, due, state):
    post, key = uid(), uid()
    text = f"Post number {post[:6]} about something we made this week. https://example.com/{post[:4]}"
    body = dict(text=text, media=[], own={}, to=[account], split=False, at={},
                when=dict(mode="pick", local="2026-01-01T09:00", zone="", fold=None, late=""))
    db.execute("INSERT INTO posts VALUES(?,?,'planned',?,?,1,'Benchmark',?,NULL)",
               (post, profile, text[:60], json.dumps(body), due))
    done = due+1 if state == "published" else None
    db.execute("""INSERT INTO publications(id,post,profile,account,network,text,media,due,local,zone,late,state,reason,wake,
        sent,confirmed,created) VALUES(?,?,?,?,?,?,'[]',?,'2026-01-01T09:00','UTC','window',?,'',?,?,?,?)""",
               (key, post, profile, account, network, text, due, state, due, done, done, due-9000))
    db.execute("INSERT INTO events(publication,at,kind,detail) VALUES(?,?,?,'')", (key, due, state))
    return key


def main(folder):
    server = create_server(lambda *_: [], host="127.0.0.1", port=0, threads=6)
    port, origin = server.effective_port, f"http://127.0.0.1:{server.effective_port}"
    app = create(Config(Path(folder), os.urandom(32), origin, practice=True))
    server.application = app
    store, worker, lock = (app.extensions[name] for name in ("store", "worker", "lock"))
    assert lock.acquire()
    with store.write() as db:
        code = auth.new_code(db)
    web = app.test_client()

    def post(path, **data):
        answer = web.post("/api/"+path, json=data, base_url=origin, headers={"Origin": origin, "X-Schedmen": "1"})
        assert answer.status_code == 200, answer.get_json()
        return answer
    cookie = post("setup", code=code, email="me@example.com", password="three random words", zone="UTC").headers[
        "Set-Cookie"].split(";")[0]
    profile = web.get("/api/me", base_url=origin).get_json()["profiles"][0]["id"]
    accounts = []
    for network in ("x", "bluesky", "threads", "linkedin"):
        for name in "abcde":
            ticket = post("link", network=network, profile=profile, name=name+network).get_json()["pending"]
            accounts.append((post("link/confirm", pending=ticket, profile=profile).get_json()["account"], network))
    now, spread = time.time(), [account for account in accounts if account[1] != "x"]
    with store.write() as db:
        for index in range(PAST):
            add(db, profile, *accounts[index % len(accounts)], now-3600*(index % 2400)-60, "published")
        for index in range(PLANNED):
            add(db, profile, *accounts[index % len(accounts)], now+3600*(index % 700)+3600, "scheduled")
        first, wanted = time.time()+22, {}
        for index in range(DUE):
            due = first+index//10*2
            wanted[add(db, profile, *spread[index % len(spread)], due, "scheduled")] = due
    threads = [threading.Thread(target=target) for target in (server.run, worker.run)]
    for thread in threads:
        thread.start()
    try:
        connection, day = http.client.HTTPConnection("127.0.0.1", port, timeout=10), 86400
        headers = {"Cookie": cookie, "Accept-Encoding": "gzip"}
        query = f"profile={profile}&from={int(now-now%day)}&to={int(now-now%day+day)}"
        month = f"profile={profile}&from={int(now-20*day)}&to={int(now+20*day)}"
        for path in ("/", "/api/me", "/api/pulse", f"/api/today?{query}", f"/api/calendar?{month}",
                     f"/api/posts?{query}&tab=posted&offset=0", f"/api/results?{month}"):
            took, size = [], 0
            for _ in range(40):
                start = time.perf_counter()
                connection.request("GET", path, headers=headers)
                answer = connection.getresponse()
                size = len(answer.read())
                assert answer.status == 200, (path, answer.status)
                took.append(1000*(time.perf_counter()-start))
            assert at(took, .95) < 300, (path, at(took, .95))
            print(f"{path.split('?')[0]:15} median {statistics.median(took):6.1f} ms   p95 {at(took, .95):6.1f} ms   {size/1024:6.1f} KB")
        connection.close()
        busy = time.process_time()
        idle = max(1, first-6-time.time())
        time.sleep(idle)
        print(f"waiting         {100*(time.process_time()-busy)/idle:.2f}% of one processor, {memory():.0f} MB of memory")
        while time.time() < first+40:
            with store.read() as db:
                left = db.execute(f"SELECT count(*) FROM publications WHERE id IN ({','.join('?'*DUE)}) AND state!='published'",
                                  tuple(wanted)).fetchone()[0]
            if not left:
                break
            time.sleep(.2)
        with store.read() as db:
            sent = [(row["sent"]-wanted[row["id"]], row["state"]) for row in db.execute(
                f"SELECT id,sent,state FROM publications WHERE id IN ({','.join('?'*DUE)})", tuple(wanted))]
        late = [delay for delay, _ in sent]
        print(f"{DUE} due posts    median {statistics.median(late):.2f} s   p95 {at(late, .95):.2f} s   p99 {at(late, .99):.2f} s late")
        assert all(state == "published" for _, state in sent) and min(late) >= 0 and at(late, .99) < 5
    finally:
        worker.stop.set()
        worker.poke()
        server.close()
        for thread in threads:
            thread.join(timeout=5)
        store.close()
        lock.release()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
        main(place)
