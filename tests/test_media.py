import io
import json
import unittest

from PIL import Image

from schedmen import media
from schedmen.store import one

from .world import HEADERS, ORIGIN, World, box, movie, picture


class Media(World):
    def row(self, key):
        with self.store.read() as db:
            return one(db, "SELECT * FROM media WHERE id=?", key)

    def test_location_never_leaves_and_original_stays(self):
        exif = Image.Exif()
        exif[0x010F] = "SecretCamera"
        exif.get_ifd(0x8825)[1] = "N"
        exif[0x0112] = 6
        raw = picture((60, 40), "JPEG", exif=exif)
        done = self.upload(raw, "photo.jpg")
        self.assertEqual((done["width"], done["height"]), (40, 60))
        path, _ = media.variant(self.store, self.row(done["id"]), "clean")
        with Image.open(path) as clean:
            self.assertEqual(len(clean.getexif()), 0)
        self.assertNotIn(b"SecretCamera", path.read_bytes())
        self.assertEqual((path.parent/"original").read_bytes(), raw)

    def test_transparency_survives(self):
        done = self.upload(picture(mode="RGBA"))
        with Image.open(media.variant(self.store, self.row(done["id"]), "clean")[0]) as clean:
            self.assertEqual((clean.format, clean.mode), ("PNG", "RGBA"))

    def test_wrong_files_are_refused_and_removed(self):
        out = io.BytesIO()
        frames = [Image.new("RGB", (8, 8), color) for color in ("red", "blue")]
        frames[0].save(out, "GIF", save_all=True, append_images=frames[1:])
        for name, raw in {"text": b"<svg onload=alert(1)>", "cut": picture()[:60], "gif": out.getvalue(),
                          "hevc": movie(codec=b"hvc1"), "short": movie()[:-50], "box": b"\0\0\0\x18ftypisom"+b"\xff"*40}.items():
            with self.subTest(name):
                self.assertEqual(self.upload(raw, name, 400)["kind"], "media")
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM media").fetchone()[0], 0)
        self.assertEqual(list(self.store.media.iterdir()), [])

    def test_too_many_pixels(self):
        self.assertIn("megapixels", self.upload(picture((9000, 9000)), status=413)["error"])

    def test_large_pictures_are_made_smaller_and_stay_upright(self):
        photo, out, turned = Image.new("RGB", (5000, 2500), "red"), io.BytesIO(), Image.Exif()
        turned[0x0112] = 6
        photo.save(out, "JPEG", exif=turned)
        done = self.upload(out.getvalue(), "large.jpg")
        self.assertEqual((done["width"], done["height"]), (2048, 4096))

    def test_video_loses_private_boxes_but_keeps_offsets(self):
        raw = movie(private=box(b"udta", b"+19.4326-099.1332/"), extra=box(b"trak", box(b"mdia", box(
            b"hdlr", bytes(8), b"meta", b"GPSLOG"))), tail=box(b"uuid", b"SecretCamera"))
        done = self.upload(raw, "clip.mp4")
        self.assertEqual((done["kind"], done["seconds"], done["width"]), ("video", 5.0, 640))
        clean = media.variant(self.store, self.row(done["id"]), "clean")[0].read_bytes()
        for secret in (b"19.4326", b"GPSLOG", b"SecretCamera"):
            self.assertIn(secret, raw)
            self.assertNotIn(secret, clean)
        self.assertEqual(len(clean), len(raw))
        self.assertEqual(clean.index(b"mdat"), raw.index(b"mdat"))

    def test_pieces_can_be_repeated_but_not_skipped(self):
        raw = picture((300, 300))
        key = self.post("/api/media", profile=self.profile, name="a.png", size=len(raw))["id"]

        def put(at, part):
            return self.http.put(f"/api/media/{key}?at={at}", data=part, headers=HEADERS, base_url=ORIGIN)
        self.assertEqual(put(0, raw[:100]).status_code, 200)
        self.assertEqual(put(200, raw[200:]).get_json()["have"], 100)
        self.assertEqual(put(0, raw[:100]).status_code, 200)
        self.post(f"/api/media/{key}/finish", status=409)
        self.assertEqual(put(100, raw[100:]).status_code, 200)
        self.assertEqual(put(len(raw), b"more").status_code, 400)
        self.post(f"/api/media/{key}/finish")

    def test_smaller_copy_only_after_agreement(self):
        noise = Image.effect_noise((2600, 2600), 90).convert("RGB")
        out = io.BytesIO()
        noise.save(out, "JPEG", quality=95)
        done = self.upload(out.getvalue(), "big.jpg")
        account = self.account("bluesky")
        body = self.body(to=[account], media=[{"id": done["id"], "alt": "", "small": []}])
        kinds = [p["kind"] for p in self.post("/api/check", profile=self.profile, body=body)["items"][0]["problems"]]
        self.assertEqual(kinds, ["big"])
        small = self.post(f"/api/media/{done['id']}/small")
        self.assertLessEqual(small["sizes"]["small"], 2_000_000)
        body["media"][0]["small"] = ["bluesky"]
        self.assertEqual(self.post("/api/check", profile=self.profile, body=body)["items"][0]["problems"], [])

    def test_cleanup_keeps_files_in_use(self):
        used, unused, trashed = (self.upload(picture((20+n, 20)))["id"] for n in range(3))
        self.draft(self.body(media=[{"id": used, "alt": "", "small": []}]))
        gone = self.draft(self.body(media=[{"id": trashed, "alt": "", "small": []}]))
        self.post("/api/draft/delete", id=gone["id"])
        with self.store.write() as db:
            db.execute("UPDATE media SET created=0")
        self.assertEqual(self.post("/api/media/sweep")["deleted"], 1)
        left = {path.name for path in self.store.media.iterdir()}
        self.assertEqual(left, {used, trashed})
        self.assertNotIn(unused, left)

    def test_other_browsers_see_nothing(self):
        key = self.upload(picture())["id"]
        with self.http.get(f"/media/{key}/thumb", base_url=ORIGIN) as answer:
            self.assertEqual(answer.status_code, 200)
        self.assertEqual(self.browser().get(f"/media/{key}/thumb", base_url=ORIGIN).status_code, 401)
        self.get("/media/../../etc/clean", status=404)

    def test_info_lists_no_paths(self):
        self.assertNotIn(str(self.folder), json.dumps(self.upload(picture())))


if __name__ == "__main__":
    unittest.main()
