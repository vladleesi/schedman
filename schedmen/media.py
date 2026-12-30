"""Uploads in small pieces, content checks and copies without private metadata."""
import io
import json
import os
import re
import shutil
import struct
import threading
import time

from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError

from .rules import MB, NETWORKS, text
from .store import Problem, first, one, require, rows, uid

PIECE = 4*MB
IMAGE_BYTES = 25*MB
PIXELS = 50_000_000
# No network shows more than this. Larger pictures are made smaller early, which also keeps memory use down.
EDGE = 4096
SMALL = 1_900_000
KEEP_UNUSED = 86400
FORMATS = {"image/jpeg": "jpg", "image/png": "png", "video/mp4": "mp4"}
WRONG = "This isn’t a picture or a video we can use. Use JPG, PNG, WebP or MP4."
# Decoding a large picture takes a few hundred megabytes. One at a time keeps a small server alive.
decoding = threading.Lock()


def folder(store, key):
    require(isinstance(key, str) and re.fullmatch(r"[0-9a-f]{24}", key), "This file is gone.", 404, "gone")
    return store.media/key


def begin(store, profile, data, limit):
    name = text(data["name"], 200, what="file name")
    size = data["size"]
    require(type(size) is int and size > 0, "This file is empty.", kind="media")
    require(size <= limit, f"This file is too big. The limit here is {limit//MB} MB.", 413, "media")
    require(shutil.disk_usage(store.folder).free > size*3+200*MB,
            "There’s not enough space left on this computer.", 507, "space")
    key = uid()
    folder(store, key).mkdir(mode=0o700)
    (folder(store, key)/"original").touch(mode=0o600)
    with store.write() as db:
        db.execute("INSERT INTO media VALUES(?,?,?,'uploading','',?,'{}',?)", (key, profile, name, size, time.time()))
    return {"id": key, "piece": PIECE}


def append(store, row, at, stream, length):
    """Add one piece. Sending the same piece again after a dropped connection is safe."""
    require(row["state"] == "uploading", "This file is already here.", 409)
    require(0 < length <= PIECE and at+length <= row["size"], "This piece doesn’t fit.", kind="media")
    body = stream.read(length)
    require(len(body) == length, "The upload stopped early.", kind="media")
    path = folder(store, row["id"])/"original"
    with open(path, "r+b") as file:
        have = file.seek(0, os.SEEK_END)
        require(at <= have, "A piece is missing.", 409, "media", have=have)
        file.seek(at)
        file.write(body)
        have = max(have, at+length)
        if have == row["size"]:
            file.flush()
            os.fsync(file.fileno())
    return have


def finish(store, row):
    """Check the content and make the outgoing copy. A bad file is removed."""
    path = folder(store, row["id"])
    if row["state"] == "ready":
        return public(row)
    require((path/"original").stat().st_size == row["size"], "The upload stopped early.", 409, "media")
    try:
        with open(path/"original", "rb") as file:
            head = file.read(12)
        kind, info = ("video", video(path)) if head[4:8] == b"ftyp" else ("image", image(path))
    except Problem:
        remove(store, row)
        raise
    with store.write() as db:
        db.execute("UPDATE media SET state='ready',kind=?,info=? WHERE id=?", (kind, json.dumps(info), row["id"]))
        return public(one(db, "SELECT * FROM media WHERE id=?", row["id"]))


def public(row):
    info = json.loads(row["info"])
    return dict(id=row["id"], name=row["name"], kind=row["kind"], ready=row["state"] == "ready", size=row["size"],
                width=info.get("width"), height=info.get("height"), seconds=info.get("seconds"),
                sizes={name: info[name]["size"] for name in ("clean", "small") if name in info})


def save(path, name, body):
    with open(path/(name+".new"), "wb") as file:
        file.write(body)
        file.flush()
        os.fsync(file.fileno())
    os.replace(path/(name+".new"), path/name)


def encode(picture, mime, quality=92):
    out = io.BytesIO()
    if mime == "image/png":
        picture.save(out, "PNG", optimize=False, compress_level=6)
    else:
        picture.convert("RGB").save(out, "JPEG", quality=quality, optimize=True, progressive=True)
    return out.getvalue()


def image(path):
    try:
        with decoding, Image.open(path/"original", formats=["JPEG", "PNG", "WEBP", "GIF"]) as source:
            require((path/"original").stat().st_size <= IMAGE_BYTES,
                    f"This picture is too big. The limit is {IMAGE_BYTES//MB} MB.", 413, "media")
            # Only a JPEG can be read at a smaller size. The others need memory for every pixel.
            limit = PIXELS if source.format in ("JPEG", "MPO") else PIXELS//2
            require(source.width*source.height <= limit and min(source.size) > 0,
                    f"This picture is too large. The limit is {limit//1_000_000} megapixels.", 413, "media")
            require(not getattr(source, "is_animated", False),
                    "Moving pictures don’t work yet. Save it as an MP4 video.", kind="media")
            photo = source.format in ("JPEG", "MPO")
            profile = source.info.get("icc_profile")
            clear = source.has_transparency_data
            # Only these kinds scale well as they are. A JPEG is even read at the smaller size right away.
            picture = source if source.mode in ("RGB", "RGBA", "L", "CMYK") else source.convert("RGBA" if clear else "RGB")
            picture.thumbnail((EDGE, EDGE), reducing_gap=None)
            picture = ImageOps.exif_transpose(picture)
            picture = picture.convert("RGBA" if clear else "RGB")
            if profile:
                try:
                    picture = ImageCms.profileToProfile(picture, io.BytesIO(profile), ImageCms.createProfile("sRGB"))
                except (ImageCms.PyCMSError, OSError):
                    pass  # A broken colour profile only shifts colours slightly.
            # A fresh image carries pixels only, so location and camera details stay behind.
            plain = Image.new(picture.mode, picture.size)
            plain.paste(picture)
            mime = "image/jpeg" if photo else "image/png"
            body = encode(plain, mime)
            if not photo and not clear and len(body) > 5*MB:
                mime, body = "image/jpeg", encode(plain, "image/jpeg")
            save(path, "clean", body)
            plain.thumbnail((640, 640))
            save(path, "thumb", encode(plain, "image/png" if clear else "image/jpeg", 82))
            return dict(width=picture.width, height=picture.height, clean=dict(size=len(body), mime=mime),
                        thumb=dict(mime="image/png" if clear else "image/jpeg"))
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise Problem(WRONG, kind="media") from exc


def shrink(store, row):
    """Make a smaller copy after the owner agreed to it. The original stays."""
    info = json.loads(row["info"])
    require(row["kind"] == "image" and row["state"] == "ready", "Only pictures can be made smaller.", kind="media")
    path = folder(store, row["id"])
    if "small" not in info or not (path/"small").is_file():
        with decoding, Image.open(path/"clean") as source:
            picture = source.convert("RGBA")
        white = Image.new("RGBA", picture.size, "white")
        picture = Image.alpha_composite(white, picture).convert("RGB")
        for edge, quality in ((4096, 88), (3000, 85), (2048, 82), (1600, 78), (1200, 70)):
            picture.thumbnail((edge, edge))
            body = encode(picture, "image/jpeg", quality)
            if len(body) <= SMALL:
                break
        require(len(body) <= SMALL, "We couldn’t make this picture small enough.", kind="media")
        save(path, "small", body)
        info["small"] = dict(size=len(body), mime="image/jpeg")
        with store.write() as db:
            db.execute("UPDATE media SET info=? WHERE id=?", (json.dumps(info), row["id"]))
    return public(dict(row, info=json.dumps(info)))


def boxes(data, start, end):
    """Yield (type, box start, content start, box end) for ISO media boxes inside bytes."""
    at = start
    while at < end:
        require(end-at >= 8, WRONG, kind="media")
        size, kind = struct.unpack_from(">I4s", data, at)
        head = 8
        if size == 1:
            require(end-at >= 16, WRONG, kind="media")
            size, head = struct.unpack_from(">Q", data, at+8)[0], 16
        elif size == 0:
            size = end-at
        require(head <= size <= end-at, WRONG, kind="media")
        yield kind, at, at+head, at+size
        at += size


def find(data, start, end, *names):
    for name in names:
        match = next((box for box in boxes(data, start, end) if box[0] == name), None)
        if not match:
            return None
        start, end = match[2], match[3]
    return start, end


def video(path):
    """Read an H.264 MP4 without decoding it, and blank the boxes that carry location and device details."""
    size = (path/"original").stat().st_size
    outer, movie, private = set(), None, []
    with open(path/"original", "rb") as file:
        at = 0
        while at < size:
            file.seek(at)
            head = file.read(16)
            require(len(head) >= 8, WRONG, kind="media")
            length, kind = struct.unpack_from(">I4s", head)
            skip = 8
            if length == 1:
                require(len(head) == 16, WRONG, kind="media")
                length, skip = struct.unpack_from(">Q", head, 8)[0], 16
            elif length == 0:
                length = size-at
            require(skip <= length <= size-at, WRONG, kind="media")
            outer.add(kind)
            if kind == b"moov":
                require(length <= 32*MB and movie is None, WRONG, kind="media")
                file.seek(at)
                movie = (at, bytearray(file.read(length)))
            elif kind in (b"uuid", b"meta", b"udta"):
                private.append((at, skip, length))
            at += length
    require(movie and b"mdat" in outer and b"moof" not in outer, WRONG, kind="media")
    start, data = movie
    info, dirty = {}, bool(private)
    inside = next(boxes(data, 0, len(data)))[2]
    try:
        for kind, box, body, end in list(boxes(data, inside, len(data))):
            if kind == b"mvhd":
                version = data[body]
                scale, duration = struct.unpack_from(">IQ" if version else ">II", data, body+(20 if version else 12))
                require(scale, WRONG, kind="media")
                info["seconds"] = round(duration/scale, 1)
            elif kind in (b"udta", b"meta", b"uuid"):
                blank(data, box, body, end)
                dirty = True
            elif kind == b"trak":
                for inner, inner_box, inner_body, inner_end in list(boxes(data, body, end)):
                    if inner in (b"udta", b"meta", b"uuid"):
                        blank(data, inner_box, inner_body, inner_end)
                        dirty = True
                handler = find(data, body, end, b"mdia", b"hdlr")
                role = bytes(data[handler[0]+8:handler[0]+12]) if handler else b""
                if role == b"vide":
                    table = find(data, body, end, b"mdia", b"minf", b"stbl", b"stsd")
                    require(table and data[table[0]+12:table[0]+16] in (b"avc1", b"avc3"),
                            "Use an MP4 with H.264 video. Most phones and editors can save one.", kind="media")
                    shape = find(data, body, end, b"tkhd")
                    width, height = (edge >> 16 for edge in struct.unpack_from(">II", data, shape[1]-8))
                    if struct.unpack_from(">i", data, shape[1]-44)[0] == 0:
                        width, height = height, width  # Phones store portrait video sideways.
                    info.update(width=width, height=height)
                elif role != b"soun":
                    blank(data, box, body, end)
                    dirty = True
    except (struct.error, IndexError, TypeError) as exc:
        raise Problem(WRONG, kind="media") from exc
    require(info.get("width") and info.get("height") and info.get("seconds"), WRONG, kind="media")
    if dirty:
        shutil.copyfile(path/"original", path/"clean.new")
        with open(path/"clean.new", "r+b") as file:
            file.seek(start)
            file.write(data)
            for at, skip, length in private:
                file.seek(at+4)
                file.write(b"free")
                file.seek(at+skip)
                left = length-skip
                while left:
                    left -= file.write(bytes(min(left, MB)))
            file.flush()
            os.fsync(file.fileno())
        os.replace(path/"clean.new", path/"clean")
    info["clean"] = dict(size=size, mime="video/mp4")
    return info


def blank(data, box, body, end):
    """Turn a box into empty space of the same length, so every offset in the file stays right."""
    data[box+4:box+8] = b"free"
    data[body:end] = bytes(end-body)


def variant(store, row, name):
    """Return (path, mime) of a stored copy."""
    info = json.loads(row["info"])
    require(row["state"] == "ready" and name in info, "This file is gone.", 404, "gone")
    path = folder(store, row["id"])/name
    if name == "clean" and not path.exists():
        path = folder(store, row["id"])/"original"
    return path, info[name]["mime"]


def pick(network, item, row):
    """Choose the copy one network gets, as (variant, size, mime)."""
    info = json.loads(row["info"])
    name = "small" if network in item.get("small", ()) and "small" in info else "clean"
    return name, info[name]["size"], info[name]["mime"]


def problems(network, items, files):
    """List why these files can't go to a network. Each entry is (kind, words)."""
    rule = NETWORKS[network]
    videos = sum(files[item["id"]]["kind"] == "video" for item in items)
    if videos and len(items) > 1:
        yield "media", f"{rule['name']} takes one video or several pictures, not both."
    elif len(items) > rule["images"]:
        yield "media", f"{rule['name']} takes up to {rule['images']} pictures."
    for item in items:
        row = files[item["id"]]
        _, size, _ = pick(network, item, row)
        info = json.loads(row["info"])
        if row["kind"] == "image":
            if size > rule["image"]:
                yield "big", f"{row['name']} is too big for {rule['name']}."
            if network == "threads" and max(info["width"], info["height"]) > 10*min(info["width"], info["height"]):
                yield "media", "This picture is too long and narrow for Threads."
        elif size > rule["video"]:
            yield "media", f"This video is too big for {rule['name']}. The limit is {rule['video']//MB} MB."
        elif size < rule.get("smallest", 0):
            yield "media", f"This video is too small for {rule['name']}."
        elif info["seconds"] > rule["seconds"]:
            yield "media", f"This video is too long for {rule['name']}. The limit is {rule['seconds']} seconds."


def remove(store, row):
    with store.write() as db:
        db.execute("DELETE FROM media WHERE id=?", (row["id"],))
    shutil.rmtree(folder(store, row["id"]), ignore_errors=True)


USED = """SELECT atom FROM posts p, json_tree(p.body) WHERE key='id' UNION
  SELECT atom FROM posts p, json_tree(p.other) WHERE key='id' AND p.other IS NOT NULL UNION
  SELECT atom FROM publications p, json_tree(p.media) WHERE key='id'"""


def unused(db, before):
    """Files no draft or post uses, uploaded before the given time."""
    return rows(db, f"SELECT * FROM media WHERE created<? AND id NOT IN ({USED})", before)  # noqa: S608 only fixed names from the code


def sweep(store):
    """Delete unused files, then folders whose row is gone, such as after a crash or a deleted profile."""
    now = time.time()
    with store.read() as db:
        old = unused(db, now-KEEP_UNUSED)
    for row in old:
        # Checked again in the same transaction, because a draft may have started using it.
        with store.write() as db:
            gone = db.execute(f"DELETE FROM media WHERE id=? AND id NOT IN ({USED})", (row["id"],)).rowcount  # noqa: S608 only fixed names from the code
        if gone:
            shutil.rmtree(folder(store, row["id"]), ignore_errors=True)
    for path in list(store.media.iterdir()):
        if path.is_dir() and now-path.stat().st_mtime > 3600:
            with store.read() as db:
                known = first(db, "SELECT id FROM media WHERE id=?", path.name)
            if not known:
                shutil.rmtree(path, ignore_errors=True)
    return len(old)
