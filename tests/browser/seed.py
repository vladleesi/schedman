"""Fill a new practice folder with posts in every state, so the browser tests can look at all of them.

Run as: python tests/browser/seed.py FOLDER PORT
"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from schedmen import auth
from schedmen.store import load_key, notify, uid
from schedmen.web import Config, create

folder, port = Path(sys.argv[1]), int(sys.argv[2])
origin = f"http://127.0.0.1:{port}"
app = create(Config(folder, load_key(folder/"master.key"), origin, practice=True))
store, lock = app.extensions["store"], app.extensions["lock"]
assert lock.acquire()
web = app.test_client()


def post(path, **data):
    answer = web.post("/api/"+path, json=data, base_url=origin, headers={"Origin": origin, "X-Schedmen": "1"})
    assert answer.status_code == 200, (path, answer.get_json())
    return answer.get_json()


with store.write() as db:
    code = auth.new_code(db)
post("setup", code=code, email="me@example.com", password="three random words", zone="America/Costa_Rica")
profile = web.get("/api/me", base_url=origin).get_json()["profiles"][0]["id"]
post("profile", id=profile, name="Personal", about="", zone="America/Costa_Rica", late="window")
work = post("profile", name="Side project", about="", zone="America/New_York", late="ask")["id"]
accounts = {}
for network, name in (("x", "sam"), ("bluesky", "sam.example"), ("threads", "sam"), ("linkedin", "Sam")):
    ticket = post("link", network=network, profile=profile, name=name)["pending"]
    accounts[network] = post("link/confirm", pending=ticket, profile=profile)["account"]
now = time.time()
TEXTS = {"Weekly releases": "Weekly releases. Pick your platforms and save the ones you want to be reminded about. https://example.com/weekly",
         "Price alerts are live": "Price alerts are live. Set the price you’d pay for a game and get a message when it drops that low.",
         "What’s fixed in 2.4": "What’s fixed in 2.4. Faster search, fewer duplicate reminders, and a calendar that remembers your filters.",
         "Your year in games": "Your year in games. Hours tracked, favourite genre, and the one you never finished."}
PARTS = [("Weekly releases", "x", -4000, "published", ""), ("Weekly releases", "bluesky", -4000, "published", ""),
         ("Weekly releases", "threads", -3700, "published", ""), ("Weekly releases", "linkedin", -3300, "published", ""),
         ("Price alerts are live", "x", -900, "unconfirmed", "silent"), ("Price alerts are live", "bluesky", -900, "published", ""),
         ("Price alerts are live", "threads", -600, "blocked", "signin"), ("Price alerts are live", "linkedin", 3600, "scheduled", ""),
         ("What’s fixed in 2.4", "x", 5400, "paused", ""), ("What’s fixed in 2.4", "bluesky", 5400, "scheduled", ""),
         ("What’s fixed in 2.4", "linkedin", -500, "failed", "content:the image is too large"),
         ("Your year in games", "x", 86400*2, "scheduled", ""), ("Your year in games", "bluesky", -300, "expired", "ask"),
         ("Your year in games", "threads", 86400*3, "blocked", "signin"), ("Your year in games", "linkedin", -200, "cancelled", "you")]
with store.write() as db:
    keys = {}
    for name, text in TEXTS.items():
        keys[name] = uid()
        to = [accounts[network] for title, network, *_ in PARTS if title == name]
        body = {"text": text, "media": [], "own": {}, "to": to, "split": False, "at": {},
                "when": {"mode": "pick", "local": time.strftime("%Y-%m-%dT%H:%M", time.gmtime(now+80000)), "zone": "", "fold": None, "late": ""}}
        db.execute("INSERT INTO posts VALUES(?,?,'planned',?,?,1,'Chrome on a computer',?,NULL)", (keys[name], profile, name, json.dumps(body), now))
    for name, network, due, state, reason in PARTS:
        key, at = uid(), now+due
        db.execute("""INSERT INTO publications(id,post,profile,account,network,text,media,due,local,zone,late,state,reason,wake,sent,
            confirmed,created) VALUES(?,?,?,?,?,?,'[]',?,?,'America/Costa_Rica','window',?,?,?,?,?,?)""",
                   (key, keys[name], profile, accounts[network], network, TEXTS[name], at, time.strftime("%Y-%m-%dT%H:%M", time.gmtime(at-21600)),
                    state, reason, now+10**6 if state == "unconfirmed" else at-60, at+2 if state in ("published", "unconfirmed") else None,
                    at+3 if state == "published" else None, now-9000))
        db.execute("INSERT INTO events(publication,at,kind,detail) VALUES(?,?,'scheduled','')", (key, now-9000))
        db.execute("INSERT INTO events(publication,at,kind,detail) VALUES(?,?,?,?)", (key, min(now, at+2), state, reason))
        if state == "unconfirmed":
            notify(db, "sent:"+key, "unconfirmed", profile, network=network, id=key, title=name)
        if (name, network) == ("Weekly releases", "x"):
            db.execute("INSERT INTO charges VALUES(?,strftime('%Y-%m','now'),200000,1)", (key,))
            notify(db, "post:"+keys[name], "posted", profile, title=name, id=key, networks=list(accounts), total=4)
    db.execute("UPDATE accounts SET health='signin' WHERE network='threads'")
for text in ("Community questions. Ask us anything about the tracker.", "Reading list, December. Five things worth reading."):
    post("draft", profile=profile, body={"text": text, "media": [], "own": {}, "to": [accounts["bluesky"]], "split": False, "at": {},
                                         "when": {"mode": "pick", "local": "", "zone": "", "fold": None, "late": ""}})
clash = post("draft", profile=profile, body={"text": "Five demos worth an evening. The list has links.", "media": [], "own": {}, "to": [], "split": False,
                                             "at": {}, "when": {"mode": "pick", "local": "", "zone": "", "fold": None, "late": ""}})
with store.write() as db:
    body = json.loads(db.execute("SELECT body FROM posts WHERE id=?", (clash["id"],)).fetchone()[0])
    other = dict(body, text="Five demos worth an evening. The list has links and download sizes.")
    db.execute("UPDATE posts SET other=? WHERE id=?", (json.dumps({"body": other, "device": "Safari on a phone", "at": now-400}), clash["id"]))
store.close()
lock.release()
print(json.dumps({"accounts": accounts, "profile": profile, "work": work}), flush=True)
os._exit(0)
