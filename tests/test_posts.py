import json
import time
import unittest
from datetime import UTC, datetime

from schedmen import posts
from schedmen.store import uid

from .world import World


def local(seconds):
    return datetime.fromtimestamp(time.time()+seconds, UTC).strftime("%Y-%m-%dT%H:%M")


class Drafts(World):
    def test_saving_twice_at_once_keeps_both(self):
        made = self.draft(self.body("First"))
        ok = self.post("/api/draft", id=made["id"], profile=self.profile, revision=1, body=self.body("From the computer"))
        self.assertEqual(ok["revision"], 2)
        clash = self.post("/api/draft", status=409, id=made["id"], profile=self.profile, revision=1,
                          body=self.body("From the phone"))
        self.assertEqual(clash["kind"], "clash")
        found = self.get("/api/post/"+made["id"])
        self.assertEqual((found["body"]["text"], found["other"]["body"]["text"]), ("From the computer", "From the phone"))
        made2 = self.post("/api/draft/keep", id=made["id"], keep="both")["made"]
        self.assertEqual(self.get("/api/post/"+made2)["body"]["text"], "From the phone")
        self.assertIsNone(self.get("/api/post/"+made["id"])["other"])

    def test_the_same_save_twice_is_no_clash(self):
        made, body = self.draft(self.body("First")), self.body("Second")
        for _ in range(2):
            self.post("/api/draft", id=made["id"], profile=self.profile, revision=1, body=body)

    def test_search_treats_wildcards_as_text(self):
        account = self.account("bluesky")
        self.draft(self.body("100% ready"))
        self.draft(self.body("Kitchen", own={account: {"text": "Only on Bluesky"}}))
        for search, wanted in (("%25", 1), ("kitchen", 1), ("_", 0), ("only on", 1), ("'", 0), ("", 2)):
            with self.subTest(search):
                self.assertEqual(len(self.get(f"/api/drafts?profile={self.profile}&q={search}")["items"]), wanted)

    def test_delete_and_undo(self):
        key = self.draft(self.body())["id"]
        self.post("/api/draft/delete", id=key)
        self.assertEqual(self.get(f"/api/drafts?profile={self.profile}")["items"], [])
        self.post("/api/draft/undo", id=key)
        self.assertEqual(len(self.get(f"/api/drafts?profile={self.profile}")["items"]), 1)


class Planning(World):
    def test_plan_keeps_time_zone_and_snapshot(self):
        key = self.account("bluesky")
        self.plan("Hi", [key], when={"local": "2030-07-01T09:00", "zone": "America/New_York"})
        row = self.part()
        self.assertEqual((row["local"], row["zone"]), ("2030-07-01T09:00", "America/New_York"))
        self.assertEqual(row["due"], datetime(2030, 7, 1, 13, tzinfo=UTC).timestamp())

    def test_zone_order_from_general_to_specific(self):
        keys = [self.account("bluesky", remote=str(n)) for n in range(4)]
        self.post(f"/api/account/{keys[1]}/zone", zone="Europe/London")
        self.post(f"/api/account/{keys[2]}/zone", zone="Europe/London")
        at = {key: {"local": "2030-07-01T09:00", "zone": "", "fold": None} for key in keys}
        at[keys[2]]["zone"] = "Asia/Tokyo"
        self.plan("Hi", keys[:3], split=True, at=at, when={"zone": ""})
        zones = {row["account"]: row["zone"] for row in self.parts()}
        self.assertEqual([zones[k] for k in keys[:3]], ["America/Costa_Rica", "Europe/London", "Asia/Tokyo"])

    def test_the_same_request_twice_plans_once(self):
        saved, key = self.draft(self.body(to=[self.account("bluesky")])), uid()
        answers = [self.post("/api/schedule", id=saved["id"], revision=1, key=key, skip=[]) for _ in range(2)]
        self.assertEqual(answers[0], answers[1])
        self.assertEqual(len(self.parts()), 1)
        self.post("/api/schedule", status=409, id=saved["id"], revision=2, key=key, skip=[])

    def test_one_bad_network_blocks_until_left_out(self):
        good, bad = self.account("linkedin"), self.account("x")
        saved = self.draft(self.body("word "*80, [good, bad]))
        data = dict(id=saved["id"], revision=1, skip=[])
        failed = self.post("/api/schedule", status=422, key=uid(), **data)
        self.assertEqual([(p["account"], p["kind"]) for p in failed["problems"]], [(bad, "long")])
        self.assertEqual(self.parts(), [])
        done = self.post("/api/schedule", key=uid(), **{**data, "skip": [bad]})
        self.assertEqual(done["count"], 1)
        rest = self.get("/api/post/"+done["rest"])
        self.assertEqual((rest["state"], rest["body"]["to"]), ("draft", [bad]))

    def test_times(self):
        key = self.account("bluesky")
        for when, kind in (({"local": local(-120)}, "past"), ({"local": ""}, "when"),
                           ({"local": "2030-03-10T02:30", "zone": "America/New_York"}, "gap"),
                           ({"local": "2030-11-03T01:30", "zone": "America/New_York"}, "twice")):
            with self.subTest(kind):
                self.assertEqual(self.plan(to=[key], status=422, when=when)["problems"][0]["kind"], kind)
        self.plan(to=[key], when={"local": "2030-11-03T01:30", "zone": "America/New_York", "fold": 1})
        self.assertEqual(self.part()["due"], datetime(2030, 11, 3, 6, 30, tzinfo=UTC).timestamp())

    def test_x_rules(self):
        key = self.account("x")
        self.plan("Weekly releases are up", [key])
        again = self.plan("Weekly releases are up!", [key], status=422)
        self.assertEqual(again["problems"][0]["kind"], "repeat")
        self.plan("Weekly releases are up!", [key], when={"local": local(8*86400+60)})
        self.meta("cap", "40000")
        over = self.plan("Read https://example.com", [key], status=422, when={"local": local(200*86400)})["problems"]
        self.assertEqual((over[0]["kind"], over[0]["left"]), ("cap", 40000))

    def test_undo(self):
        done = self.plan(to=[self.account("bluesky")])
        back = self.post("/api/schedule/undo", id=done["post"])
        self.assertEqual((self.parts(), self.get("/api/post/"+back["id"])["state"]), ([], "draft"))
        done = self.post("/api/schedule", id=back["id"], revision=back["revision"], key=uid(), skip=[])
        with self.store.write() as db:
            db.execute("UPDATE publications SET state='publishing',sent=1")
        self.post("/api/schedule/undo", status=409, id=done["post"])

    def test_needs_sign_in_waits_on_hold(self):
        key = self.account("threads")
        with self.store.write() as db:
            db.execute("UPDATE accounts SET health='signin'")
        self.assertEqual(self.plan(to=[key])["held"], [key])
        self.assertEqual(self.part()["state"], "blocked")


class Changing(World):
    def setUp(self):
        super().setUp()
        self.a, self.b, self.c = (self.account("bluesky", remote=n) for n in "abc")
        self.key = self.plan("Old", [self.a, self.b])["post"]

    def change(self, body, status=200):
        found = self.get("/api/post/"+self.key)
        return self.post("/api/schedule/change", status=status, id=self.key, revision=found["revision"], key=uid(),
                         body=body, skip=[])

    def test_change_replaces_adds_and_cancels(self):
        self.change(self.body("New", [self.a, self.c]))
        found = {p["account"]: (p["text"], p["state"]) for p in self.parts()}
        self.assertEqual(found, {self.a: ("New", "scheduled"), self.b: ("Old", "cancelled"), self.c: ("New", "scheduled")})

    def test_change_that_comes_too_late_becomes_a_draft(self):
        with self.store.write() as db:
            db.execute("UPDATE publications SET state='publishing' WHERE account=?", (self.a,))
        answer = self.change(self.body("New", [self.a, self.b]), 409)
        self.assertEqual(answer["kind"], "left")
        self.assertEqual(self.get("/api/post/"+answer["draft"])["body"]["text"], "New")
        self.assertEqual({p["text"] for p in self.parts()}, {"Old"})

    def test_change_leaves_posted_parts_alone(self):
        with self.store.write() as db:
            db.execute("UPDATE publications SET state='published' WHERE account=?", (self.a,))
        self.change(self.body("Old", [self.a, self.b], own={self.b: {"text": "Only here"}}))
        found = {p["account"]: (p["text"], p["state"]) for p in self.parts()}
        self.assertEqual(found, {self.a: ("Old", "published"), self.b: ("Only here", "scheduled")})

    def test_the_same_change_twice_is_made_once(self):
        found = self.get("/api/post/"+self.key)
        data = dict(id=self.key, revision=found["revision"], key=uid(), body=dict(found["body"], text="New"), skip=[])
        first = self.post("/api/schedule/change", **data)
        self.assertEqual(self.post("/api/schedule/change", **data), first)
        self.assertEqual({p["text"] for p in self.parts()}, {"New"})

    def test_edit_starts_from_what_is_planned_now(self):
        part = {p["account"]: p for p in self.parts()}
        self.post(f"/api/publication/{part[self.a]['id']}/cancel", revision=part[self.a]["revision"])
        found = self.get("/api/post/"+self.key)["body"]
        self.assertEqual((found["to"], found["split"]), ([self.b], False))
        self.change(dict(found, text="New"))
        self.assertEqual({p["account"]: p["state"] for p in self.parts()}, {self.a: "cancelled", self.b: "scheduled"})

    def test_edit_leaves_failed_and_missed_parts_alone(self):
        for state in ("failed", "expired"):
            with self.store.write() as db:
                db.execute("UPDATE publications SET state=?,due=due-900000 WHERE account=?", (state, self.a))
            found = self.get("/api/post/"+self.key)["body"]
            self.assertEqual(found["to"], [self.b])
            self.change(dict(found, text=state))
            self.assertEqual({p["account"]: p["state"] for p in self.parts()}, {self.a: state, self.b: "scheduled"})

    def test_edit_keeps_a_part_that_was_moved(self):
        part, when = {p["account"]: p for p in self.parts()}, local(5*86400)
        self.post(f"/api/publication/{part[self.a]['id']}/move", revision=part[self.a]["revision"], local=when, zone="UTC")
        found = self.get("/api/post/"+self.key)["body"]
        self.assertTrue(found["split"])
        self.change(dict(found, text="New"))
        after = {p["account"]: p for p in self.parts()}
        self.assertEqual(after[self.a]["local"], when)
        self.assertEqual(after[self.b]["due"], part[self.b]["due"])
        moved = after[self.b]
        self.post(f"/api/publication/{moved['id']}/move", revision=moved["revision"], local=when, zone="UTC")
        found = self.get("/api/post/"+self.key)["body"]
        self.assertEqual((found["split"], found["when"]["local"]), (False, when))

    def test_edit_of_a_plan_that_changed_meanwhile_becomes_a_draft(self):
        found = self.get("/api/post/"+self.key)
        part = self.parts()[0]
        self.post(f"/api/publication/{part['id']}/pause", revision=part["revision"])
        answer = self.post("/api/schedule/change", status=409, id=self.key, revision=found["revision"], key=uid(),
                           body=dict(found["body"], text="New"), skip=[])
        self.assertEqual((answer["kind"], answer["sent"]), ("left", False))
        self.assertEqual({p["text"] for p in self.parts()}, {"Old"})

    def test_actions_by_state(self):
        allowed = {"pause": "scheduled retry preparing", "start": "paused", "cancel": "scheduled retry preparing blocked paused",
                   "now": "scheduled retry preparing blocked paused expired failed",
                   "move": "scheduled retry preparing blocked paused expired failed", "found": "unconfirmed",
                   "again": "unconfirmed", "drop": "unconfirmed failed expired"}
        states = "scheduled retry preparing publishing published unconfirmed blocked paused failed expired cancelled".split()
        row = self.parts("account=?", self.a)[0]
        for action, good in allowed.items():
            for state in states:
                with self.subTest(action=action, state=state):
                    with self.store.write() as db:
                        db.execute("UPDATE publications SET state=?,revision=5,due=? WHERE id=?",
                                   (state, time.time()+9999, row["id"]))
                    data = {"local": local(7200), "zone": "UTC"} if action == "move" else {}
                    late = action == "cancel" and state == "publishing"
                    self.post(f"/api/publication/{row['id']}/{action}", revision=5, **data,
                              status=200 if late or state in good.split() else 409)

    def test_bulk_reports_what_had_left(self):
        rows = self.parts()
        with self.store.write() as db:
            db.execute("UPDATE publications SET state='publishing',revision=9 WHERE id=?", (rows[0]["id"],))
        answer = self.post("/api/bulk", action="pause", items=[{"id": r["id"], "revision": r["revision"]} for r in rows])
        self.assertEqual((answer["done"], len(answer["missed"])), (1, 1))

    def test_release_after_signing_in(self):
        with self.store.write() as db:
            db.execute("UPDATE publications SET account=?,post=post,state='blocked',reason='signin' WHERE account=?",
                       (self.c, self.a))
        row = self.parts("account=?", self.c)[0]
        self.post("/api/release", account=self.c, items=[dict(id=row["id"], revision=row["revision"], choice="new",
                                                              local="2031-01-01T10:00", zone="UTC")])
        after = self.parts("account=?", self.c)[0]
        self.assertEqual((after["state"], after["local"]), ("scheduled", "2031-01-01T10:00"))


class Lists(World):
    def test_tabs_and_results(self):
        account = self.account("x")
        states = [("published", ""), ("published", ""), ("failed", "gave up"), ("unconfirmed", "silent"), ("blocked", "signin"),
                  ("paused", ""), ("expired", "skip"), ("expired", "ask"), ("scheduled", "")]
        now = time.time()
        with self.store.write() as db:
            for n, (state, reason) in enumerate(states):
                post = uid()
                db.execute("INSERT INTO posts VALUES(?,?,'planned','T','{}',1,'',0,NULL)", (post, self.profile))
                db.execute("""INSERT INTO publications(id,post,profile,account,network,text,media,due,local,zone,late,state,
                    reason,wake,sent,created) VALUES(?,?,?,?,'x','t','[]',?,'','UTC','window',?,?,0,?,0)""",
                           (uid(), post, self.profile, account, now-60, state, reason, now-58+n))
        answer = self.get(f"/api/posts?profile={self.profile}&tab=trouble&from={now-100}&to={now+100}")
        self.assertEqual(answer["counts"], {"today": 9, "trouble": 4, "coming": 1, "paused": 1, "posted": 2, "stopped": 2})
        self.assertEqual({i["state"] for i in answer["items"]}, {"failed", "unconfirmed", "blocked", "expired"})
        found = self.get(f"/api/results?profile={self.profile}&from={now-100}&to={now+100}")
        self.assertEqual(found["table"], [{"network": "x", "posted": 2, "failed": 3, "unsure": 1, "held": 1}])
        self.assertAlmostEqual(found["slowest"], 3, delta=.01)
        empty = self.get(f"/api/results?profile={self.profile}&from=1&to=2")
        self.assertIsNone(empty["typical"])

    def test_pages_are_bounded(self):
        key = self.account("bluesky")
        with self.store.write() as db:
            for n in range(posts.PAGE+5):
                post = uid()
                db.execute("INSERT INTO posts VALUES(?,?,'draft','T',?,1,'',?,NULL)",
                           (post, self.profile, json.dumps(self.body(str(n), [key])), n))
        first = self.get(f"/api/drafts?profile={self.profile}")
        self.assertEqual((len(first["items"]), first["more"]), (50, True))
        self.assertEqual(len(self.get(f"/api/drafts?profile={self.profile}&offset=50")["items"]), 5)


if __name__ == "__main__":
    unittest.main()
