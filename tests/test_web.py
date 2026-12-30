"""The boundary: who may ask for what, and what never gets out."""
import json
import time
import unittest
from unittest import mock

import httpx

from schedmen import auth
from schedmen.store import Problem, uid
from schedmen.web import POLICY, Config, create

from .world import HEADERS, ORIGIN, PASSWORD, World, picture


class SigningIn(World):
    def test_only_one_owner_ever(self):
        with self.store.write() as db:
            code = auth.new_code(db)
        answer = self.post("/api/setup", self.browser(), 409, code=code, email="b@example.com", password=PASSWORD, zone="UTC")
        self.assertEqual(answer["kind"], "claimed")

    def test_five_wrong_tries_then_a_pause_even_with_the_right_password(self):
        other = self.browser()
        for left in (4, 3, 2, 1, 0):
            answer = self.post("/api/sign-in", other, 401, email="me@example.com", password="wrong wrong wrong")
            self.assertEqual(answer["left"], left)
        self.post("/api/sign-in", other, 429, email="me@example.com", password=PASSWORD)
        with mock.patch.object(auth.time, "time", return_value=time.time()+901):
            self.post("/api/sign-in", other, email="me@example.com", password=PASSWORD)

    def test_a_made_up_address_never_gets_more_tries(self):
        def guess(browser, forwarded):
            return browser.post("/api/sign-in", json=dict(email="me@example.com", password="wrong wrong wrong"),
                                headers={**HEADERS, "X-Forwarded-For": forwarded}, base_url=ORIGIN).status_code
        found = [guess(self.browser(), f"10.0.0.{n}") for n in range(6)]
        self.assertEqual(found, [401]*5+[429])
        with self.store.write() as db:
            db.execute("DELETE FROM throttle")
        proxied = create(Config(self.folder/"data", bytes(range(32)), ORIGIN, proxy=True))
        self.addCleanup(proxied.extensions["store"].close)
        # The proxy adds the real address last, so everything before it is only the visitor's word.
        self.assertEqual([guess(proxied.test_client(), f"10.0.0.{n}, 203.0.113.7") for n in range(6)], [401]*5+[429])
        self.assertEqual(guess(proxied.test_client(), "203.0.113.8"), 401)

    def test_strangers_cannot_keep_the_owner_out(self):
        proxied = create(Config(self.folder/"data", bytes(range(32)), ORIGIN, proxy=True))
        self.addCleanup(proxied.extensions["store"].close)

        def enter(browser, address, password="wrong wrong wrong"):
            return browser.post("/api/sign-in", json=dict(email="me@example.com", password=password),
                                headers={**HEADERS, "X-Forwarded-For": address}, base_url=ORIGIN).status_code
        # Every address of one IPv6 customer counts as the same visitor.
        self.assertEqual([enter(proxied.test_client(), f"2001:db8:1:2::{n}") for n in range(6)], [401]*5+[429])
        owner = proxied.test_client()
        self.assertEqual(enter(owner, "203.0.113.1", PASSWORD), 200)
        owner.delete_cookie("__Host-schedmen", domain="plan.example.com")
        for n in range(80):
            enter(proxied.test_client(), f"198.51.100.{n}")
        self.assertEqual(enter(proxied.test_client(), "203.0.113.2", PASSWORD), 429)
        self.assertEqual(enter(owner, "203.0.113.2", PASSWORD), 200)

    def test_the_shared_pause_ends_on_time_whatever_strangers_do(self):
        def ends():
            with self.store.read() as db:
                return db.execute("SELECT until FROM throttle WHERE name='signin:*'").fetchone()[0]
        self.post("/api/sign-in", self.browser(), 401, email="me@example.com", password="wrong wrong wrong")
        first = ends()
        with mock.patch.object(auth.time, "time", return_value=time.time()+600):
            self.post("/api/sign-in", self.browser(), 401, email="me@example.com", password="wrong wrong wrong")
        self.assertEqual(ends(), first)

    def test_a_known_device_still_has_a_limit(self):
        tries = [self.http.post("/api/sign-in", json=dict(email="me@example.com", password="wrong wrong wrong"),
                                headers=HEADERS, base_url=ORIGIN).status_code for _ in range(6)]
        self.assertEqual(tries, [401]*5+[429])
        self.assertEqual(self.post("/api/sign-in", self.browser(), email="me@example.com", password=PASSWORD), {})
        faker = self.browser()
        faker.set_cookie("__Host-schedmen-device", "made.up.value", domain="plan.example.com", secure=True)
        for _ in range(5):
            self.post("/api/sign-in", faker, 401, email="me@example.com", password="wrong wrong wrong")
        self.post("/api/sign-in", self.browser(), 429, email="me@example.com", password=PASSWORD)

    def test_unknown_email_costs_the_same_work(self):
        with mock.patch.object(auth, "check_password", return_value=False) as check:
            a = self.post("/api/sign-in", self.browser(), 401, email="no@example.com", password="x")
            b = self.post("/api/sign-in", self.browser(), 401, email="me@example.com", password="x")
        self.assertEqual(check.call_count, 2)
        self.assertEqual(a["error"], b["error"])

    def test_cookie_and_stored_session(self):
        answer = self.browser().post("/api/sign-in", json=dict(email="ME@example.com", password=PASSWORD), headers=HEADERS,
                                     base_url=ORIGIN)
        cookie = answer.headers["Set-Cookie"]
        for part in ("__Host-schedmen=", "Secure", "HttpOnly", "SameSite=Lax", "Path=/"):
            self.assertIn(part, cookie)
        token = cookie.split("=", 1)[1].split(";")[0]
        with self.store.read() as db:
            self.assertNotIn(token, [row[0] for row in db.execute("SELECT id FROM sessions")])

    def test_password_change_signs_out_the_others(self):
        other = self.browser()
        self.post("/api/sign-in", other, email="me@example.com", password=PASSWORD)
        self.get("/api/me", other)
        self.post("/api/password", status=403, old="nope nope nope", new="four other random words")
        self.post("/api/password", old=PASSWORD, new="four other random words")
        self.assertEqual(self.get("/api/me", other, 401)["kind"], "signed out")
        self.get("/api/me")

    def test_sessions_end(self):
        with mock.patch.object(auth.time, "time", return_value=time.time()+auth.IDLE+1):
            self.get("/api/me", status=401)

    def test_sign_out(self):
        self.post("/api/sign-out")
        self.get("/api/me", status=401)


class Boundary(World):
    def test_every_address_needs_the_owner(self):
        stranger, seen = self.browser(), 0
        open_ones = {"page", "static_file", "asset", "health", "sign_in", "setup"}
        for rule in self.app.url_map.iter_rules():
            if rule.endpoint in open_ones:
                continue
            path = rule.rule
            for name in rule.arguments:
                path = path.replace(f"<{name}>", "x").replace(f"<path:{name}>", "x")
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                with self.subTest(method=method, path=path):
                    answer = stranger.open(path, method=method, base_url=ORIGIN, headers=HEADERS,
                                           json={} if method == "POST" else None, data=b"x" if method == "PUT" else None)
                    self.assertEqual(answer.status_code, 401)
                    seen += 1
        self.assertGreater(seen, 40)

    def test_other_pages_cannot_write(self):
        for headers in ({}, {"Origin": "https://evil.example", "X-Schedmen": "1"}, {"Origin": ORIGIN},
                        {**HEADERS, "Sec-Fetch-Site": "cross-site"}):
            with self.subTest(headers=headers):
                answer = self.http.post("/api/cap", json={"dollars": 1}, headers=headers, base_url=ORIGIN)
                self.assertEqual(answer.status_code, 403)
        self.assertEqual(self.http.get("/api/me", base_url="https://evil.example").status_code, 421)

    def test_large_and_broken_bodies(self):
        self.assertEqual(self.http.post("/api/cap", data=b" "*300_000, headers=HEADERS, base_url=ORIGIN,
                                        content_type="application/json").status_code, 413)
        for raw in (b"{", b"[]", b'{"dollars": "ten"}', b'{"dollars": true}', b'{"dollars": -1}', b'{"dollars": NaN}', b'{}'):
            with self.subTest(raw):
                self.assertEqual(self.http.post("/api/cap", data=raw, headers=HEADERS, base_url=ORIGIN,
                                                content_type="application/json").status_code, 400)

    def test_another_owner_sees_nothing(self):
        """Instances have one owner, but every query must still check whose record it is."""
        key = self.account("bluesky")
        post = self.plan(to=[key])["post"]
        part, file, draft = self.part()["id"], self.upload(picture())["id"], self.draft(self.body())["id"]
        with self.store.write() as db:
            db.execute("DROP TABLE users")
            db.execute("CREATE TABLE users(id TEXT PRIMARY KEY, single, email, password, created)")
            db.execute("INSERT INTO users VALUES('other',1,'o@example.com','',0)")
            token = auth.open_session(db, "other", "x")
        other = self.browser()
        other.set_cookie("__Host-schedmen", token, domain="plan.example.com", secure=True)
        profile, span = self.profile, "&from=1&to=4000000"
        for path in (f"/api/today?profile={profile}{span}", f"/api/calendar?profile={profile}{span}",
                     f"/api/posts?profile={profile}&tab=today{span}", f"/api/results?profile={profile}{span}",
                     f"/api/drafts?profile={profile}", f"/api/publication/{part}", f"/api/post/{post}", f"/media/{file}/thumb",
                     f"/api/held/{key}"):
            with self.subTest(path):
                self.get(path, other, 404)
        calls = {f"/api/publication/{part}/cancel": dict(revision=1), "/api/draft/delete": dict(id=draft),
                 "/api/draft/copy": dict(id=draft), "/api/schedule/undo": dict(id=post),
                 f"/api/account/{key}/unlink": {}, f"/api/profile/{profile}/delete": {},
                 "/api/media": dict(profile=profile, name="a", size=1), f"/api/media/{file}/small": {},
                 "/api/link": dict(network="x", profile=profile),
                 "/api/release": dict(account=key, items=[]),
                 "/api/draft": dict(profile=profile, body=self.body()),
                 "/api/profile": dict(id=profile, name="x", zone="UTC", late="asap"),
                 "/api/schedule": dict(id=draft, revision=1, key=uid(), skip=[])}
        for path, data in calls.items():
            with self.subTest(path):
                self.post(path, other, 404, **data)
        self.assertEqual(self.get("/api/me", other)["accounts"], [])

    def test_headers_and_page(self):
        answer = self.browser().get("/calendar", base_url=ORIGIN)
        self.assertEqual((answer.status_code, answer.headers["Content-Security-Policy"]), (200, POLICY))
        self.assertNotIn("unsafe", POLICY)
        self.assertIn("max-age", answer.headers["Strict-Transport-Security"])
        page = answer.get_data(as_text=True)
        self.assertNotIn("style=", page)
        self.assertNotIn("{{", page)
        self.assertEqual(self.browser().get("/nothing", base_url=ORIGIN).status_code, 404)
        address = page.split('src="')[1].split('"')[0]
        script = self.browser().get(address, base_url=ORIGIN, headers={"Accept-Encoding": "gzip"})
        self.assertIn("immutable", script.headers["Cache-Control"])
        self.assertEqual(script.headers["Content-Encoding"], "gzip")

    def test_errors_hide_the_inside(self):
        with mock.patch("schedmen.posts.today", side_effect=RuntimeError("secret path")), self.assertLogs(level="ERROR") as logs:
            answer = self.get(f"/api/today?profile={self.profile}&from=1&to=2", status=500)
        self.assertNotIn("secret", json.dumps(answer)+"".join(logs.output))
        self.assertIn(answer["number"], logs.output[0])

    def test_a_second_copy_does_not_write(self):
        self.lock.release()
        self.assertEqual(self.post("/api/cap", status=503, dollars=5)["kind"], "second")
        self.assertEqual(self.get("/api/me")["alerts"][0]["kind"], "second")
        self.lock.acquire()

    def test_health(self):
        answer = self.browser().get("/health", base_url="http://127.0.0.1:8787")
        self.assertEqual(answer.status_code, 503)
        self.worker.pulse = time.monotonic()
        self.assertEqual(self.browser().get("/health", base_url="http://127.0.0.1:8787").status_code, 200)

    def test_plain_http_only_on_this_computer(self):
        for origin in ("http://plan.example.com", "ftp://x", "https://a/b"):
            with self.subTest(origin), self.assertRaises(SystemExit):
                create(Config(self.folder/"b", bytes(32), origin))


class Linking(World):
    def ready(self, network):
        self.post("/api/app", network=network, id="client-id", secret="very-secret")

    def start(self, network, **more):
        go = self.post("/api/link", network=network, profile=self.profile, **more)["go"]
        return dict(httpx.URL(go).params)

    def back(self, network, http=None, **query):
        answer = (http or self.http).get(f"/link/{network}", query_string=query, base_url=ORIGIN)
        return dict(httpx.URL(answer.headers["Location"]).params) if answer.status_code == 303 else answer.status_code

    def x_answers(self, scope="tweet.read tweet.write users.read media offline.access"):
        self.net.on("POST", "/2/oauth2/token", {"access_token": "tok-a", "refresh_token": "tok-r", "expires_in": 7200, "scope": scope})
        self.net.on("GET", "/2/users/me", {"data": {"id": "42", "username": "sam", "name": "Sam"}})

    def test_x_from_start_to_linked(self):
        self.ready("x")
        self.x_answers()
        query = self.start("x")
        self.assertEqual((query["code_challenge_method"], query["redirect_uri"]), ("S256", ORIGIN+"/link/x"))
        back = self.back("x", state=query["state"], code="c1")
        sent = dict(httpx.QueryParams(self.net.last("POST", "/token").content.decode()))
        self.assertGreater(len(sent["code_verifier"]), 43)
        shown = self.get("/api/link/"+back["pending"])
        self.assertEqual((shown["handle"], shown["linked"]), ("@sam", []))
        self.assertNotIn("tok-", json.dumps(shown))
        self.post("/api/link/confirm", pending=back["pending"], profile=self.profile)
        self.post("/api/link/confirm", status=409, pending=back["pending"], profile=self.profile)
        me = self.get("/api/me")
        self.assertEqual(me["accounts"][0]["handle"], "@sam")
        self.assertNotIn("tok-", json.dumps(me))
        self.assertNotIn(b"tok-", self.store.path.read_bytes()+(self.store.path.parent/"schedmen.sqlite-wal").read_bytes())

    def test_state_belongs_to_one_browser_and_works_once(self):
        self.ready("x")
        self.x_answers()
        state = self.start("x")["state"]
        other = self.browser()
        self.post("/api/sign-in", other, email="me@example.com", password=PASSWORD)
        self.assertEqual(self.back("x", other, state=state, code="c")["problem"], "late")
        self.assertIn("pending", self.back("x", state=state, code="c"))
        self.assertEqual(self.back("x", state=state, code="c")["problem"], "late")
        self.assertEqual(self.back("x", self.browser(), state=state, code="c"), 401)

    def test_problems_on_the_way_back(self):
        self.ready("x")
        self.x_answers("tweet.read users.read")
        self.assertEqual(self.back("x", state=self.start("x")["state"], code="c")["problem"], "scope")
        self.assertEqual(self.back("x", state=self.start("x")["state"], error="access_denied")["problem"], "no")
        self.net.on("POST", "/2/oauth2/token", httpx.Response(401))
        self.assertEqual(self.back("x", state=self.start("x")["state"], code="c")["problem"], "codes")
        self.net.on("POST", "/2/oauth2/token", httpx.ConnectError("x"))
        self.assertEqual(self.back("x", state=self.start("x")["state"], code="c")["problem"], "down")

    def test_bluesky_wants_an_app_password(self):
        ask = dict(network="bluesky", profile=self.profile, name="me.bsky.social")
        self.assertEqual(self.post("/api/link", status=400, password="my real password", **ask)["kind"], "password")
        self.assertEqual(self.net.seen, [])
        self.net.on("POST", "createSession", {"did": "did:plc:me", "handle": "me.bsky.social", "accessJwt": "a.eyJleHAiOjk5OTk5OTk5OTl9.c",  # gitleaks:allow - made up
                                              "refreshJwt": "r"})
        self.assertIn("pending", self.post("/api/link", password="abcd-efgh-ijkl-mnop", **ask))

    def test_signing_in_as_somebody_else_never_moves_posts(self):
        self.ready("x")
        self.x_answers()
        old = self.account("x", remote="7", handle="@other")
        ticket = self.back("x", state=self.start("x", account=old)["state"], code="c")["pending"]
        shown = self.get("/api/link/"+ticket)
        self.assertEqual((shown["other"], shown["expected"]), (True, "@other"))
        self.post("/api/link/confirm", pending=ticket, profile=self.profile)
        self.assertEqual(sorted(a["handle"] for a in self.get("/api/me")["accounts"]), ["@other", "@sam"])

    def test_unlink_ends_access_and_keeps_posts(self):
        self.net.on("POST", "/2/oauth2/revoke", {})
        key = self.account("x")
        self.plan(to=[key])
        self.post(f"/api/account/{key}/unlink")
        self.assertEqual(self.net.count("POST", "revoke"), 2)
        self.assertEqual((self.part()["state"], self.part()["reason"]), ("blocked", "unlinked"))
        with self.store.read() as db:
            self.assertIsNone(db.execute("SELECT token FROM accounts").fetchone()[0])

    def test_app_secrets_never_come_back(self):
        self.ready("linkedin")
        text = json.dumps([self.get("/api/settings"), self.get("/api/me")])
        self.assertNotIn("very-secret", text)
        self.assertIn(ORIGIN+"/link/linkedin", text)

    def test_sealed_values_are_bound_to_their_record(self):
        blob = self.store.seal("account:a", {"access": "x"})
        with self.assertRaises(Problem):
            self.store.unseal("account:b", blob)

    def test_secrets_stay_out_of_logs(self):
        self.ready("x")
        self.x_answers()
        self.net.on("GET", "/2/users/me", httpx.ReadTimeout("token tok-a"))
        with self.assertLogs(level="DEBUG") as logs:
            import logging
            logging.info("start")
            self.back("x", state=self.start("x")["state"], code="private-code")
        self.assertNotIn("tok-a", "".join(logs.output))
        self.assertNotIn("very-secret", "".join(logs.output))


class Profiles(World):
    def test_make_hide_delete(self):
        data = dict(name="Work", about="", zone="UTC", late="ask")
        key = self.post("/api/profile", **data)["id"]
        self.post(f"/api/profile/{self.profile}/hide")
        self.post(f"/api/profile/{key}/hide", status=409)
        self.post(f"/api/profile/{self.profile}/show")
        self.post(f"/api/profile/{key}/delete")
        self.post(f"/api/profile/{self.profile}/delete", status=409)
        for bad in (dict(data, name=""), dict(data, zone="Mars"), dict(data, late="never"), dict(data, extra=1)):
            with self.subTest(bad):
                self.post("/api/profile", status=400, **bad)


if __name__ == "__main__":
    unittest.main()
