"""What happens to a post between its plan and the network, including everything that can go wrong."""
import json
import threading
import time
import unittest
from datetime import UTC, datetime

import httpx

from schedmen import networks, posts
from schedmen.store import one, set_meta

from .world import World, movie, picture


def bluesky_ok(request):
    sent = json.loads(request.content)
    return {"uri": f"at://{sent['repo']}/app.bsky.feed.post/{sent['rkey']}", "cid": "c"}


class Sending(World):
    def setUp(self):
        super().setUp()
        self.net.on("POST", "/2/tweets", {"data": {"id": "111", "text": ""}})
        self.net.on("POST", "createRecord", bluesky_ok)
        self.net.on("POST", "/threads", {"id": "box1"})
        self.net.on("GET", "/v1.0/box1", {"status": "FINISHED"})
        self.net.on("POST", "threads_publish", {"id": "post1"})
        self.net.on("GET", "/v1.0/post1", {"permalink": "https://www.threads.com/@me/post/1"})
        self.net.on("POST", "/rest/posts", httpx.Response(201, headers={"x-restli-id": "urn:li:share:9"}))

    def test_all_networks(self):
        self.plan("Hello #tag (everyone)", [self.account(n) for n in ("x", "bluesky", "threads", "linkedin")])
        self.make_due()
        self.run_all()
        found = {p["network"]: p for p in self.parts()}
        self.assertEqual({p["state"] for p in found.values()}, {"published"})
        self.assertEqual(found["threads"]["url"], "https://www.threads.com/@me/post/1")
        self.assertEqual(found["x"]["url"], "https://x.com/i/status/111")
        self.assertIn(r"{hashtag|\#|tag} \(everyone\)", json.loads(self.net.last("POST", "/rest/posts").content)["commentary"])
        self.assertEqual(self.net.last("POST", "/2/tweets").headers["authorization"], "Bearer access-x")
        self.assertEqual([n["kind"] for n in self.notices()], ["posted"])
        self.assertEqual(self.notices()[0]["detail"]["total"], 4)

    def test_prepares_early_and_sends_on_time(self):
        self.plan(to=[self.account("bluesky")])
        self.assertIsNone(self.worker.claim())
        self.shift(120-86400)
        self.assertEqual(self.run_all(), 1)
        row = self.part()
        self.assertEqual((row["state"], row["ready"], self.net.count("POST", "createRecord")), ("scheduled", 1, 0))
        self.assertAlmostEqual(self.worker.next_due(), row["due"])
        self.shift(-121)
        self.run_all()
        self.assertEqual(self.part()["state"], "published")

    def test_silence_on_x_is_never_sent_again(self):
        self.net.on("POST", "/2/tweets", httpx.ReadTimeout("slow"))
        self.plan(to=[self.account("x")])
        self.make_due()
        self.run_all()
        self.shift(-90000)
        self.run_all()
        row = self.part()
        self.assertEqual((row["state"], self.net.count("POST", "/2/tweets")), ("unconfirmed", 1))
        self.assertEqual(self.notices()[0]["kind"], "unconfirmed")
        self.post(f"/api/publication/{row['id']}/look", status=400, revision=row["revision"])
        with self.store.read() as db:
            self.assertEqual(posts.spent(db), 15_000)
        # Sending again is the owner's explicit choice, and only from the page they are looking at.
        self.post(f"/api/publication/{row['id']}/again", status=409, revision=row["revision"]-1)
        self.net.on("POST", "/2/tweets", {"data": {"id": "2"}})
        self.post(f"/api/publication/{row['id']}/again", revision=row["revision"])
        self.run_all()
        self.assertEqual((self.part()["state"], self.net.count("POST", "/2/tweets")), ("published", 2))

    def test_server_errors_after_sending_count_as_silence(self):
        self.net.on("POST", "/2/tweets", httpx.Response(503))
        self.plan(to=[self.account("x")])
        self.make_due()
        self.run_all()
        self.assertEqual(self.part()["state"], "unconfirmed")

    def test_silence_on_bluesky_is_checked_and_found(self):
        self.net.on("POST", "createRecord", httpx.ReadError("cut"))
        self.net.on("GET", "getRecord", {"uri": "at://me/post/1", "cid": "c", "value": {}})
        self.plan(to=[self.account("bluesky")])
        self.make_due()
        self.run_all()
        self.assertEqual(self.part()["state"], "unconfirmed")
        self.shift(-40)
        self.run_all()
        self.assertEqual((self.part()["state"], self.net.count("POST", "createRecord")), ("published", 1))
        self.assertEqual([n["kind"] for n in self.notices()], ["posted"])

    def test_silence_on_bluesky_not_there_repeats_the_same_record(self):
        self.net.on("POST", "createRecord", httpx.ReadError("cut"))
        self.net.on("GET", "getRecord", httpx.Response(400, json={"error": "RecordNotFound", "message": "no"}))
        self.plan(to=[self.account("bluesky")])
        self.make_due()
        self.run_all()
        first = json.loads(self.net.last("POST", "createRecord").content)["rkey"]
        with self.store.write() as db:
            db.execute("UPDATE publications SET wake=0,sent=sent-60")
        self.net.on("POST", "createRecord", bluesky_ok)
        self.run_all()
        self.assertEqual(self.part()["state"], "retry")
        self.shift(-60)
        self.run_all()
        self.assertEqual(self.part()["state"], "published")
        self.assertEqual(json.loads(self.net.last("POST", "createRecord").content)["rkey"], first)

    def test_connection_error_proves_nothing_was_sent(self):
        self.net.on("POST", "/2/tweets", httpx.ConnectError("down"))
        self.plan(to=[self.account("x")])
        self.make_due()
        self.run_all()
        self.assertEqual(self.part()["state"], "retry")
        with self.store.read() as db:
            self.assertEqual(posts.spent(db), 0)
        self.net.on("POST", "/2/tweets", {"data": {"id": "2"}})
        self.shift(-30)
        self.run_all()
        self.assertEqual(self.part()["state"], "published")

    def test_content_refusal_is_final_and_explained_without_tokens(self):
        self.net.on("POST", "/2/tweets", httpx.Response(400, json={"detail": "Bad text "+"a"*40}))
        self.plan(to=[self.account("x")])
        self.make_due()
        self.run_all()
        self.assertEqual((self.part()["state"], self.part()["reason"]), ("failed", "content:Bad text …"))

    def test_slow_down_waits_for_the_whole_account(self):
        self.net.on("POST", "/2/tweets", httpx.Response(429, headers={"retry-after": "600"}))
        account = self.account("x")
        self.plan("One thing", [account])
        self.plan("Something else entirely", [account])
        self.make_due()
        self.run_all()
        self.assertEqual(sorted(p["state"] for p in self.parts()), ["retry", "scheduled"])
        self.assertEqual(self.net.count("POST", "/2/tweets"), 1)
        self.assertGreater(self.worker.next_due(), time.time()+500)

    def test_lost_access_holds_every_post_and_tells_once(self):
        self.net.on("POST", "/2/tweets", httpx.Response(401))
        account = self.account("x")
        self.plan("One thing", [account])
        self.plan("Something else entirely", [account])
        with self.store.write() as db:
            db.execute("UPDATE publications SET due=?,wake=0 WHERE text='One thing'", (time.time()-1,))
        self.run_all()
        self.assertEqual({(p["state"], p["reason"]) for p in self.parts()}, {("blocked", "signin")})
        self.assertEqual([(n["kind"], n["detail"]["count"]) for n in self.notices()], [("signin", 2)])

    def test_threads_errors_hide_in_a_400(self):
        self.net.on("POST", "/remote-threads/threads", httpx.Response(400, json={"error": {"code": 190, "message": "expired"}}))
        self.plan(to=[self.account("threads")])
        self.make_due()
        self.run_all()
        self.assertEqual(self.part()["reason"], "signin")

    def test_no_credit(self):
        self.net.on("POST", "/2/tweets", httpx.Response(402, json={"title": "CreditsDepleted"}))
        self.plan(to=[self.account("x")])
        self.make_due()
        self.run_all()
        self.assertEqual((self.part()["state"], self.part()["reason"]), ("blocked", "credit"))
        with self.store.write() as db:
            db.execute("UPDATE publications SET due=?", (time.time()+500,))
        self.post("/api/credit")
        self.assertEqual(self.part()["state"], "scheduled")


class Limits(Sending):
    """Inherits the working networks and checks the rules around time and money."""

    def test_spending_limit_stops_the_send_itself(self):
        self.plan("see https://example.com", [self.account("x")])
        self.meta("cap", "100000")
        self.make_due()
        self.run_all()
        self.assertEqual((self.part()["state"], self.part()["reason"]), ("blocked", "cap"))
        self.assertEqual(self.net.count("POST", "/2/tweets"), 0)
        with self.store.write() as db:
            db.execute("UPDATE publications SET due=?", (time.time()+100,))
        self.post("/api/cap", dollars=5)
        self.assertEqual(self.part()["state"], "scheduled")

    def test_missed_rules(self):
        for late, delay, wanted in (("window", 1700, "published"), ("window", 1900, "expired"), ("asap", 80000, "published"),
                                    ("skip", 400, "expired"), ("ask", 400, "expired"), ("skip", 20, "published")):
            with self.subTest(late=late, delay=delay):
                with self.store.write() as db:
                    db.execute("DELETE FROM posts")
                self.plan(to=[self.account("bluesky", remote=f"{late}{delay}")], when={"late": late})
                self.make_due(delay)
                self.run_all()
                self.assertEqual(self.part()["state"], wanted)

    def test_retries_end_with_the_allowed_delay(self):
        self.net.on("POST", "createRecord", httpx.ConnectError("down"))
        self.plan(to=[self.account("bluesky")])
        self.make_due(1799)
        self.run_all()
        self.assertEqual((self.part()["state"], self.part()["reason"]), ("failed", "gave up"))

    def test_posting_off_sends_nothing(self):
        self.plan(to=[self.account("bluesky")])
        self.make_due()
        self.post("/api/posting", on=False)
        self.assertEqual(self.run_all(), 0)
        self.assertEqual(self.get("/api/me")["alerts"][0]["kind"], "off")
        self.post("/api/posting", on=True)
        self.assertEqual(self.run_all(), 1)

    def test_wrong_clock_sends_nothing(self):
        self.plan(to=[self.account("bluesky")])
        self.make_due()
        networks.Skew.value = -240.0
        self.assertFalse(self.worker.clock.safe())
        self.worker.process(self.worker.claim())
        self.assertEqual((self.part()["state"], self.net.count("POST", "createRecord")), ("retry", 0))
        alert = self.get("/api/me")["alerts"][0]
        self.assertEqual((alert["kind"], alert["stopped"]), ("clock", True))

    def test_time_jump_needs_a_new_check(self):
        self.worker.clock.offset -= 3600
        self.assertFalse(self.worker.clock.safe())
        self.account("bluesky")
        now = datetime.now(UTC).strftime("%a, %d %b %Y %H:%M:%S GMT")
        self.net.on("HEAD", "bsky.social", httpx.Response(200, headers={"date": now}))
        self.assertTrue(self.worker.clock.measure())
        self.assertTrue(self.worker.clock.safe())

    def test_skew_is_a_bound_not_a_guess(self):
        stamp = "Tue, 29 Dec 2026 12:00:00 GMT"
        base = datetime(2026, 12, 29, 12, tzinfo=UTC).timestamp()
        for before, after, wanted in ((base+.1, base+.2, 0), (base-.4, base+.1, 0), (base+5, base+5.1, 4), (base-9, base-8, -8)):
            networks.Skew.sample(before, after, stamp)
            self.assertAlmostEqual(networks.Skew.value, wanted, places=3)


class Races(Sending):
    """A worker may freeze at any step. Whoever owns the row decides."""

    def claimed(self, network="bluesky"):
        self.plan(to=[self.account(network)])
        self.make_due()
        return self.worker.claim()

    def test_two_workers_never_take_the_same_account(self):
        account = self.account("bluesky")
        self.plan("One thing", [account])
        self.plan("Something else entirely", [account])
        self.make_due()
        self.assertIsNotNone(self.worker.claim())
        self.assertIsNone(self.worker.claim())

    def test_parallel_claims(self):
        for n in range(8):
            self.plan(f"Post {n}", [self.account("bluesky", remote=f"r{n}")])
        self.make_due()
        taken = []

        def take():
            while job := self.worker.claim():
                taken.append(job["id"])
        threads = [threading.Thread(target=take) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual((len(taken), len(set(taken))), (8, 8))

    def test_pause_during_preparation_wins(self):
        job = self.claimed()
        self.post(f"/api/publication/{job['id']}/pause", revision=job["revision"])
        self.worker.process(job)
        self.assertEqual((self.part()["state"], self.net.count("POST", "createRecord")), ("paused", 0))

    def test_cancel_while_sending_is_too_late(self):
        def answer(request):
            self.assertEqual(self.post(f"/api/publication/{self.part()['id']}/cancel", revision=0), {"late": True})
            return bluesky_ok(request)
        self.net.on("POST", "createRecord", answer)
        self.worker.process(self.claimed())
        self.assertEqual(self.part()["state"], "published")

    def test_crash_while_sending(self):
        job = self.claimed("x")
        with self.store.write() as db:
            db.execute("UPDATE publications SET state='publishing',sent=? WHERE id=?", (time.time(), job["id"]))
        self.worker.recover(everything=True)
        self.assertEqual(self.part()["state"], "unconfirmed")
        self.run_all()
        self.assertEqual(self.net.count("POST", "/2/tweets"), 0)

    def test_crash_while_preparing(self):
        self.claimed()
        self.worker.recover(everything=True)
        self.assertEqual(self.part()["state"], "retry")
        self.run_all()
        self.assertEqual(self.part()["state"], "published")

    def test_frozen_worker_reports_success_after_recovery(self):
        def answer(request):
            with self.store.write() as db:
                db.execute("UPDATE publications SET lease=0")
            self.worker.recover()
            self.assertEqual(self.part()["state"], "unconfirmed")
            return bluesky_ok(request)
        self.net.on("POST", "createRecord", answer)
        self.worker.process(self.claimed())
        self.assertEqual((self.part()["state"], self.part()["reason"]), ("published", "late"))
        self.assertEqual([n for n in self.notices() if n["kind"] == "unconfirmed"], [])

    def test_proof_after_the_owner_decided_does_not_undo_it(self):
        def answer(request):
            with self.store.write() as db:
                row = one(db, "SELECT * FROM publications")
                posts.finish(db, row, "cancelled", "you")
            return bluesky_ok(request)
        self.net.on("POST", "createRecord", answer)
        self.worker.process(self.claimed())
        self.assertEqual(self.part()["state"], "cancelled")
        detail = self.get("/api/publication/"+self.part()["id"])
        self.assertEqual(detail["events"][-1]["kind"], "confirmed late")

    def test_dispatcher_wakes_on_time(self):
        self.plan(to=[self.account("bluesky")])
        self.shift(120-86400)
        self.run_all()
        with self.store.write() as db:
            db.execute("UPDATE publications SET due=?,wake=?", (time.time()+1.2, time.time()+1.2))
        thread = threading.Thread(target=self.worker.run)
        thread.start()
        try:
            deadline = time.monotonic()+10
            while self.part()["state"] != "published" and time.monotonic() < deadline:
                time.monotonic()
            row = self.part()
        finally:
            self.worker.stop.set()
            self.worker.poke()
            thread.join()
        self.assertEqual(row["state"], "published")
        self.assertGreaterEqual(row["sent"], row["due"])
        self.assertLess(row["sent"]-row["due"], 1)

    def test_absence_is_reported_once(self):
        self.plan(to=[self.account("bluesky")])
        self.make_due(600)
        self.meta("beat", str(time.time()-3600))
        self.worker.absence()
        self.worker.absence()
        self.assertEqual([(n["kind"], n["detail"]["count"]) for n in self.notices()], [("off", 1)])


class Pictures(Sending):
    def planned(self, network, *raw, alt="A clock"):
        media = [{"id": self.upload(r, f"{n}.png")["id"], "alt": alt, "small": []} for n, r in enumerate(raw)]
        self.plan(to=[self.account(network)], media=media)
        self.make_due()
        self.run_all()
        self.assertEqual(self.part()["state"], "published", self.part()["reason"])

    def test_x_sends_descriptions(self):
        self.net.on("POST", "/2/media/upload", {"data": {"id": "m1"}})
        self.net.on("POST", "/2/media/metadata", {"data": {}})
        self.planned("x", picture())
        self.assertEqual(json.loads(self.net.last("POST", "metadata").content),
                         {"id": "m1", "metadata": {"alt_text": {"text": "A clock"}}})
        self.assertEqual(json.loads(self.net.last("POST", "/2/tweets").content)["media"], {"media_ids": ["m1"]})
        with self.store.read() as db:
            self.assertEqual(posts.spent(db), 20_000)

    def test_x_video_goes_in_parts(self):
        self.net.on("POST", "/initialize", {"data": {"id": "v1"}})
        self.net.on("POST", "/append", {})
        self.net.on("POST", "/finalize", {"data": {"id": "v1", "processing_info": {"state": "pending", "check_after_secs": 1}}})
        self.net.on("GET", "/2/media/upload", {"data": {"processing_info": {"state": "succeeded"}}})
        self.planned("x", movie(filler=5_000_000))
        self.assertEqual(self.net.count("POST", "/append"), 2)

    def test_bluesky_shape_and_description(self):
        self.net.on("POST", "uploadBlob", {"blob": {"ref": "b"}})
        self.planned("bluesky", picture(), picture((30, 30)))
        images = json.loads(self.net.last("POST", "createRecord").content)["record"]["embed"]["images"]
        self.assertEqual((len(images), images[0]["alt"], images[0]["aspectRatio"]), (2, "A clock", {"width": 64, "height": 48}))

    def test_threads_fetches_a_signed_address_that_only_shows_that_picture(self):
        self.planned("threads", picture())
        form = dict(httpx.QueryParams(next(r for r in self.net.seen if r.url.path.endswith("/remote-threads/threads")).content.decode()))
        self.assertEqual(form["alt_text"], "A clock")
        path = httpx.URL(form["image_url"]).path
        with self.browser().get(path, base_url="https://plan.example.com") as answer:
            self.assertEqual((answer.status_code, answer.mimetype), (200, "image/png"))
        self.assertEqual(self.browser().get(path[:-2]+"xx", base_url="https://plan.example.com").status_code, 404)

    def test_linkedin_only_uploads_to_linkedin(self):
        self.net.on("POST", "initializeUpload", {"value": {"uploadUrl": "https://www.linkedin.com/up", "image": "urn:li:image:1"}})
        self.net.on("PUT", "linkedin.com/up", {})
        self.planned("linkedin", picture())
        self.assertEqual(json.loads(self.net.last("POST", "/rest/posts").content)["content"],
                         {"media": {"id": "urn:li:image:1", "altText": "A clock"}})
        self.net.on("POST", "initializeUpload", {"value": {"uploadUrl": "https://evil.example/up", "image": "i"}})
        with self.store.write() as db:
            db.execute("DELETE FROM posts")
        self.plan("Another one", to=[self.account("linkedin", remote="b")],
                  media=[{"id": self.upload(picture())["id"], "alt": "", "small": []}])
        self.make_due()
        self.run_all()
        self.assertEqual(self.part()["state"], "failed")
        self.assertEqual(self.net.count("PUT", "evil"), 0)


class Access(World):
    def test_x_renewal_saves_the_new_single_use_token(self):
        self.net.on("POST", "/2/oauth2/token", {"access_token": "new", "refresh_token": "new-r", "expires_in": 7200})
        self.net.on("POST", "/2/tweets", {"data": {"id": "1"}})
        self.plan(to=[self.account("x", expires=60)])
        self.make_due()
        self.run_all()
        self.assertEqual(self.net.last("POST", "/2/tweets").headers["authorization"], "Bearer new")
        with self.store.read() as db:
            row = one(db, "SELECT * FROM accounts")
        self.assertEqual(self.store.unseal("account:"+row["id"], row["token"])["refresh"], "new-r")
        self.assertNotIn(b"new-r", row["token"])

    def test_renewal_refused_holds_the_account(self):
        self.net.on("POST", "/2/oauth2/token", httpx.Response(401))
        self.account("x", expires=60)
        self.worker.renewals()
        self.assertEqual(self.get("/api/me")["accounts"][0]["health"], "signin")

    def test_a_dead_renewal_code_holds_posts_instead_of_failing_them(self):
        """X and LinkedIn answer 400, which for a post would mean its content is wrong."""
        for network, part, error in (("x", "/2/oauth2/token", "invalid_request"),
                                     ("linkedin", "/oauth/v2/accessToken", "invalid_grant")):
            with self.subTest(network):
                self.net.on("POST", part, httpx.Response(400, json={"error": error}))
                account = self.account(network, expires=60)
                self.plan("For "+network, to=[account])
                self.make_due()
                self.run_all()
                part = self.parts("account=?", account)[0]
                self.assertEqual((part["state"], part["reason"]), ("blocked", "signin"))
                health = {a["id"]: a["health"] for a in self.get("/api/me")["accounts"]}
                self.assertEqual(health[account], "signin")

    def test_a_network_that_is_down_during_renewal_blames_nobody(self):
        self.net.on("POST", "/2/oauth2/token", httpx.Response(503))
        self.plan(to=[self.account("x", expires=60)])
        self.make_due()
        self.run_all(1)
        self.assertEqual((self.part()["state"], self.part()["reason"]), ("retry", "down"))
        self.assertEqual(self.get("/api/me")["accounts"][0]["health"], "ok")

    def test_signing_in_again_during_a_renewal_wins(self):
        account = self.account("x", expires=60)

        def renewed(request):
            fresh = dict(access="brought", refresh="r", expires=time.time()+7200)
            with self.store.write() as db:
                db.execute("UPDATE accounts SET token=?,expires=? WHERE id=?",
                           (self.store.seal("account:"+account, fresh), fresh["expires"], account))
            return {"access_token": "old line", "refresh_token": "x", "expires_in": 7200}
        self.net.on("POST", "/2/oauth2/token", renewed)
        self.net.on("POST", "/2/tweets", {"data": {"id": "1"}})
        self.plan(to=[account])
        self.make_due()
        self.run_all()
        self.assertEqual(self.part()["state"], "published")
        self.assertEqual(self.net.last("POST", "/2/tweets").headers["authorization"], "Bearer brought")

    def test_clock_checks_leave_no_connections_behind(self):
        self.account("bluesky")
        self.net.on("HEAD", "bsky.social", httpx.ConnectError("off"))
        self.net.on("GET", "bsky.social", httpx.ConnectError("off"))
        before = len(self.store.opened)
        for _ in range(5):
            self.worker.clock.next_check = -1.0
            self.worker.clock.refresh(lambda: None)
            for thread in threading.enumerate():
                if thread.name == "clock":
                    thread.join(10)
        self.assertEqual(len(self.store.opened), before)

    def test_bluesky_must_answer_for_the_same_person(self):
        self.net.on("POST", "refreshSession", {"did": "did:plc:other", "handle": "x", "accessJwt": "a.b.c", "refreshJwt": "r"})
        self.account("bluesky", expires=60)
        self.worker.renewals()
        self.assertEqual(self.get("/api/me")["accounts"][0]["health"], "signin")

    def test_posting_switch_is_checked_again_before_sending(self):
        self.net.on("POST", "createRecord", bluesky_ok)
        self.plan(to=[self.account("bluesky")])
        self.make_due()
        job = self.worker.claim()
        with self.store.write() as db:
            set_meta(db, "posting", "off")
        self.worker.process(job)
        self.assertEqual(self.net.count("POST", "createRecord"), 0)


class Practice(World):
    practice = True

    def test_nothing_leaves_and_every_answer_says_practice(self):
        ticket = self.post("/api/link", network="x", profile=self.profile, name="me")["pending"]
        account = self.post("/api/link/confirm", pending=ticket, profile=self.profile)["account"]
        self.plan(to=[account])
        self.make_due()
        self.run_all()
        self.assertEqual((self.part()["state"], self.part()["remote"]), ("published", "practice"))
        self.assertTrue(self.get("/api/me")["practice"])
        self.assertEqual(self.net.seen, [])
        with self.store.read() as db:
            self.assertEqual(posts.spent(db), 0)


if __name__ == "__main__":
    unittest.main()
