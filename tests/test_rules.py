import json
import shutil
import subprocess
import unittest
from datetime import UTC, datetime
from pathlib import Path

from schedmen import rules
from schedmen.networks import facets, little_text
from schedmen.store import Problem

HERE = Path(__file__).parent


class Counting(unittest.TestCase):
    def test_server_matches_the_vectors(self):
        for case in json.loads((HERE/"vectors.json").read_text("utf-8")):
            for network, wanted in case["count"].items():
                with self.subTest(case["text"], network=network):
                    self.assertEqual(rules.count(network, case["text"]), wanted)
            self.assertEqual(rules.has_link(case["text"]), case["link"], case["text"])

    @unittest.skipUnless(shutil.which("node"), "Node runs the browser's version of the rules")
    def test_browser_matches_the_same_vectors(self):
        done = subprocess.run(["node", str(HERE/"vectors.mjs")], capture_output=True, text=True, timeout=60, check=False,
                              encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stdout+done.stderr)

    def test_price_depends_on_links_and_descriptions(self):
        self.assertEqual(rules.price("hello"), 15_000)
        self.assertEqual(rules.price("see example.com"), 200_000)
        self.assertEqual(rules.price("hello", [{"alt": "a cat"}, {"alt": ""}]), 20_000)

    def test_similar(self):
        self.assertTrue(rules.similar("Weekly releases are up!", "weekly releases are UP"))
        self.assertFalse(rules.similar("Weekly releases are up", "How search got faster"))


class Times(unittest.TestCase):
    def utc(self, *when):
        return datetime(*when, tzinfo=UTC).timestamp()

    def test_time_that_happens_twice_needs_a_choice(self):
        with self.assertRaises(Problem) as caught:
            rules.instant("2027-11-07T01:30", "America/Los_Angeles")
        self.assertEqual(caught.exception.kind, "twice")
        self.assertEqual(rules.instant("2027-11-07T01:30", "America/Los_Angeles", 0), self.utc(2027, 11, 7, 8, 30))
        self.assertEqual(rules.instant("2027-11-07T01:30", "America/Los_Angeles", 1), self.utc(2027, 11, 7, 9, 30))

    def test_time_that_does_not_exist_is_refused(self):
        with self.assertRaises(Problem) as caught:
            rules.instant("2027-03-14T02:30", "America/Los_Angeles", 0)
        self.assertEqual(caught.exception.kind, "gap")

    def test_bad_input(self):
        for local, zone in (("soon", "UTC"), ("2027-01-01T10:00", "Mars/Base"), ("2027-01-01T10:00", "../etc/passwd"),
                            ("9999-01-01T10:00", "UTC"), (None, "UTC")):
            with self.subTest(local=local, zone=zone), self.assertRaises(Problem):
                rules.instant(local, zone)


class Markup(unittest.TestCase):
    def test_bluesky_positions_are_bytes(self):
        text = "Привет @me.example.com #тег https://a.example/x). me@example.com"
        found = facets(text, {"me.example.com": "did:plc:me"}.get)
        cut = [text.encode()[f["index"]["byteStart"]:f["index"]["byteEnd"]].decode() for f in found]
        self.assertEqual(cut, ["@me.example.com", "#тег", "https://a.example/x"])
        self.assertEqual(found[0]["features"][0]["did"], "did:plc:me")

    def test_unknown_mention_stays_text(self):
        self.assertEqual(facets("@nobody.example.com", lambda _: None), [])

    def test_linkedin_escapes_everything_but_hashtags(self):
        self.assertEqual(little_text("Hi (you) #tag_one @x *b*"), r"Hi \(you\) {hashtag|\#|tag\_one} \@x \*b\*")


if __name__ == "__main__":
    unittest.main()
