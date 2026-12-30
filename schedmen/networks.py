"""The four networks. Preparing a post is repeatable. `send` makes the single request that publishes it."""
import base64
import json
import os
import re
import secrets
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlsplit

import httpx

from . import media as files
from .rules import LINK, trim
from .store import Problem, require, rows

X = "https://api.x.com/2"
META = "https://graph.threads.com"
LI = "https://api.linkedin.com"
SKY = "https://bsky.social/xrpc/com.atproto."
HOSTS = {"x": "https://api.x.com/", "bluesky": "https://bsky.social/", "threads": "https://graph.threads.com/",
         "linkedin": "https://api.linkedin.com/"}
POST = "app.bsky.feed.post"
ANSWER = 2_000_000
TIMES = httpx.Timeout(30, connect=10)
# A hashtag needs a letter. URLs come first so a fragment isn't taken for a hashtag.
TOKENS = re.compile(r"""https?://[^\s<>"]+|(?<!\w)\#(?=\w*[^\W\d_])\w+
                    |(?<![\w@./])@(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]""", re.I | re.X)


class RemoteError(Exception):
    """The network answered with an error. `meaning` says what it calls for."""

    def __init__(self, status, meaning, wait=0, words=""):
        self.status, self.meaning, self.wait, self.words = status, meaning, wait, words
        super().__init__(f"HTTP {status} {meaning}")


class Skew:
    """This computer's clock error in seconds, measured from answers the networks send anyway."""
    value, checked = 0.0, None

    @classmethod
    def sample(cls, before, after, header):
        try:
            stamp = parsedate_to_datetime(header).timestamp()
        except (TypeError, ValueError):
            return
        # The header has whole seconds, so the true time lies somewhere in [stamp, stamp+1).
        cls.value = after-stamp if after < stamp else before-stamp-1 if before > stamp+1 else 0.0
        cls.checked = time.monotonic()


def redact(words):
    """Keep a network's explanation, without anything shaped like a token."""
    words = " ".join(str(words).split())
    return re.sub(r"[\w\-.~+/=]{32,}", "…", words)[:200]


def explain(network, status, body):
    """Map a network's error to: signin, credit, slow, content or down."""
    data = body if isinstance(body, dict) else {}
    inner = data.get("error") if isinstance(data.get("error"), dict) else {}
    words = inner.get("error_user_msg") or inner.get("message") or data.get("detail") or data.get("message") or ""
    label = str(data.get("title", ""))+str(data.get("type", ""))+str(data.get("error", ""))
    if status == 429 or (network == "threads" and inner.get("code") in (4, 17, 32, 613)):
        meaning = "slow"
    elif status == 402 or "CreditsDepleted" in label or "credits" in label.lower():
        meaning = "credit"
    elif network == "threads" and inner.get("code") in (10, 102, 190, 200):
        meaning = "signin"
    elif network == "bluesky" and data.get("error") in ("ExpiredToken", "InvalidToken", "AuthMissing",
                                                        "AccountTakedown", "AccountDeactivated"):
        meaning = "signin"
    elif status == 403 and "duplicate" in str(words).lower():
        meaning = "content"
    elif status in (401, 403):
        meaning = "signin"
    elif status >= 500 or status in (408, 425):
        meaning = "down"
    else:
        meaning = "content"
    return meaning, redact(words)


def call(network, method, url, **options):
    """One request over a fresh connection. A connection error therefore proves nothing was sent."""
    before = time.time()
    with httpx.Client(trust_env=False, timeout=TIMES, follow_redirects=False) as client, \
            client.stream(method, url, **options) as response:
        Skew.sample(before, time.time(), response.headers.get("date"))
        body = bytearray()
        for part in response.iter_bytes():
            body += part
            if len(body) > ANSWER:
                raise httpx.ReadError("Answer too large")
    try:
        data = json.loads(bytes(body)) if body else {}
    except ValueError:
        data = {}
    if 200 <= response.status_code < 300:
        return data, response.headers
    wait, reset = response.headers.get("retry-after", ""), response.headers.get("x-rate-limit-reset", "")
    reset = reset or response.headers.get("ratelimit-reset", "")
    delay = max(float(wait) if wait.isdecimal() else 0, float(reset)-time.time() if reset.isdecimal() else 0)
    meaning, words = explain(network, response.status_code, data)
    raise RemoteError(response.status_code, meaning, min(delay, 86400), words)


def measure_clock(network):
    """Ask a network's server for the time. Any answer will do, and nothing about the owner is sent."""
    before = time.time()
    with httpx.Client(trust_env=False, timeout=10, follow_redirects=False) as client, \
            client.stream("HEAD", HOSTS[network]) as response:
        Skew.sample(before, time.time(), response.headers.get("date"))


def bearer(access):
    return {"Authorization": "Bearer "+access}


def tid():
    alphabet = "234567abcdefghijklmnopqrstuvwxyz"
    value = ((time.time_ns()//1000) << 10) | secrets.randbits(10)
    return "".join(alphabet[value >> i & 31] for i in range(60, -1, -5))


def facets(text, resolve):
    """Bluesky needs links, tags and mentions marked by byte position. Unknown names stay plain text."""
    result = []
    for match in TOKENS.finditer(text):
        token = trim(match.group()) if LINK.match(match.group()) else match.group()
        if token[0] == "#":
            feature = {"$type": "app.bsky.richtext.facet#tag", "tag": token[1:]}
        elif token[0] == "@":
            did = resolve(token[1:])
            if not did:
                continue
            feature = {"$type": "app.bsky.richtext.facet#mention", "did": did}
        else:
            feature = {"$type": "app.bsky.richtext.facet#link", "uri": token}
        start = len(text[:match.start()].encode())
        result.append({"index": {"byteStart": start, "byteEnd": start+len(token.encode())}, "features": [feature]})
    return result


def little_text(text):
    """Escape LinkedIn commentary. An escaped # is plain text, so hashtags use the template."""
    def escape(part):
        return re.sub(r"([|{}@\[\]()<>#\\*_~])", r"\\\1", part)
    result, end = [], 0
    for match in TOKENS.finditer(text):
        token = match.group()
        result += [escape(text[end:match.start()]),
                   r"{hashtag|\#|"+escape(token[1:])+"}" if token.startswith("#") else escape(token)]
        end = match.end()
    return "".join(result)+escape(text[end:])


def pieces(path, step):
    with open(path, "rb") as file:
        while part := file.read(step):
            yield part


class Networks:
    """Speaks to the networks. In practice mode it contacts nobody and says so in every result."""

    def __init__(self, store, origin, signer):
        self.store, self.origin, self.signer = store, origin, signer

    def attachments(self, job):
        items = json.loads(job["media"])
        with self.store.read() as db:
            found = {row["id"]: row for item in items for row in
                     rows(db, "SELECT * FROM media WHERE id=? AND profile=?", item["id"], job["profile"])}
        require(len(found) == len(items), "A picture or video is gone.", kind="media")
        for item in items:
            row = found[item["id"]]
            name, size, mime = files.pick(job["network"], item, row)
            path, _ = files.variant(self.store, row, name)
            info = json.loads(row["info"])
            yield dict(id=row["id"], variant=name, path=path, size=size, mime=mime, video=row["kind"] == "video",
                       alt=item.get("alt", "").strip(), shape={"width": info["width"], "height": info["height"]})

    def stage(self, job, account, access):
        """Send pictures ahead and build the request. Nothing is public after this."""
        if self.store.practice:
            return {"practice": True}
        attached = list(self.attachments(job))
        return getattr(self, "stage_"+job["network"])(job, account["remote"], access, attached)

    def stage_x(self, job, _remote, access, attached):
        headers, ids = bearer(access), []
        for file in attached:
            if file["video"]:
                key = self.x_video(headers, file)
            else:
                data, _ = call("x", "POST", X+"/media/upload", headers=headers,
                               data={"media_category": "tweet_image"},
                               files={"media": ("picture", file["path"].read_bytes(), file["mime"])})
                key = data["data"]["id"]
                if file["alt"]:
                    call("x", "POST", X+"/media/metadata", headers=headers,
                         json={"id": key, "metadata": {"alt_text": {"text": file["alt"]}}})
            ids.append(key)
        return {**({"text": job["text"]} if job["text"].strip() else {}),
                **({"media": {"media_ids": ids}} if ids else {})}

    @staticmethod
    def x_video(headers, file):
        url = X+"/media/upload"
        data, _ = call("x", "POST", url+"/initialize", headers=headers, json=dict(
            media_type=file["mime"], media_category="tweet_video", total_bytes=file["size"]))
        key = data["data"]["id"]
        for index, part in enumerate(pieces(file["path"], 4_000_000)):
            call("x", "POST", f"{url}/{key}/append", headers=headers, data={"segment_index": str(index)},
                 files={"media": ("part", part, "application/octet-stream")})
        info = call("x", "POST", f"{url}/{key}/finalize", headers=headers)[0]["data"]
        for _ in range(60):
            state = info.get("processing_info", {})
            if state.get("state", "succeeded") == "succeeded":
                return key
            require(state["state"] != "failed", "X couldn’t use this video.", kind="content")
            time.sleep(min(10, max(1, state.get("check_after_secs", 3))))
            info = call("x", "GET", url, headers=headers,
                        params={"command": "STATUS", "media_id": key})[0]["data"]
        raise httpx.ReadTimeout("X is still processing the video")

    def stage_bluesky(self, job, remote, access, attached):
        headers, blobs = bearer(access), []
        for file in attached:
            data, _ = call("bluesky", "POST", SKY+"repo.uploadBlob", content=pieces(file["path"], 1_000_000),
                           headers={**headers, "Content-Type": file["mime"], "Content-Length": str(file["size"])})
            blobs.append(data["blob"])

        def resolve(name):
            try:
                return call("bluesky", "GET", SKY+"identity.resolveHandle", params={"handle": name})[0]["did"]
            except RemoteError as exc:
                if exc.meaning != "content":
                    raise
                return None
        record = {"$type": POST, "text": job["text"], "facets": facets(job["text"], resolve),
                  "createdAt": datetime.fromtimestamp(job["due"], UTC).isoformat(timespec="milliseconds")
                  .replace("+00:00", "Z")}
        if blobs and attached[0]["video"]:
            record["embed"] = {"$type": "app.bsky.embed.video", "video": blobs[0], "alt": attached[0]["alt"],
                               "aspectRatio": attached[0]["shape"]}
        elif blobs:
            record["embed"] = {"$type": "app.bsky.embed.images", "images": [
                {"image": blob, "alt": file["alt"], "aspectRatio": file["shape"]}
                for blob, file in zip(blobs, attached, strict=True)]}
        return dict(repo=remote, rkey=tid(), collection=POST, record=record)

    def stage_threads(self, job, remote, access, attached):
        def create(**data):
            return call("threads", "POST", f"{META}/v1.0/{remote}/threads", headers=bearer(access), data=data)[0]["id"]

        def described(file):
            address = self.origin+"/asset/"+self.signer.dumps([file["id"], file["variant"]])
            return {"media_type": "VIDEO" if file["video"] else "IMAGE",
                    "video_url" if file["video"] else "image_url": address,
                    **({"alt_text": file["alt"]} if file["alt"] else {})}
        require(not attached or self.origin.startswith("https://"),
                "Threads fetches pictures from this Schedmen, so it needs a public HTTPS address.", kind="address")
        if len(attached) > 1:
            children = [create(**described(file), is_carousel_item="true") for file in attached]
            for child in children:
                self.threads_wait(access, child)
            key = create(media_type="CAROUSEL", children=",".join(children), text=job["text"])
        elif attached:
            key = create(**described(attached[0]), text=job["text"])
        else:
            key = create(media_type="TEXT", text=job["text"])
        return {"container": key}

    @staticmethod
    def threads_state(access, key):
        return call("threads", "GET", f"{META}/v1.0/{key}", headers=bearer(access),
                    params={"fields": "status"})[0]["status"]

    def threads_wait(self, access, key):
        for pause in (2, 5, 15, 30, 60, 60, 60, 60, 0):
            state = self.threads_state(access, key)
            if state in ("FINISHED", "PUBLISHED"):
                return
            require(state == "IN_PROGRESS", "Threads couldn’t use this picture or video.", kind="content")
            time.sleep(pause)
        raise httpx.ReadTimeout("Threads is still processing")

    @staticmethod
    def linkedin_headers(access):
        return {**bearer(access), "LinkedIn-Version": os.getenv("SCHEDMEN_LINKEDIN_VERSION", "202611"),
                "X-Restli-Protocol-Version": "2.0.0"}

    def stage_linkedin(self, job, remote, access, attached):
        author = "urn:li:person:"+remote
        uploaded = [(self.linkedin_upload(access, file, author), file) for file in attached]
        payload = dict(author=author, commentary=little_text(job["text"]), visibility="PUBLIC",
                       distribution={"feedDistribution": "MAIN_FEED", "targetEntities": [],
                                     "thirdPartyDistributionChannels": []},
                       lifecycleState="PUBLISHED", isReshareDisabledByAuthor=False)
        described = [{"id": key, **({"altText": file["alt"]} if file["alt"] else {})} for key, file in uploaded]
        if len(described) == 1:
            payload["content"] = {"media": described[0]}
        elif described:
            payload["content"] = {"multiImage": {"images": described}}
        return payload

    def linkedin_upload(self, access, file, author):
        kind = "video" if file["video"] else "image"
        endpoint, headers = f"{LI}/rest/{kind}s", self.linkedin_headers(access)
        wanted = {"owner": author, **(dict(fileSizeBytes=file["size"], uploadCaptions=False, uploadThumbnail=False)
                                      if file["video"] else {})}
        started = call("linkedin", "POST", endpoint+"?action=initializeUpload", headers=headers,
                       json={"initializeUploadRequest": wanted})[0]["value"]

        def put(address, body, extra):
            target = urlsplit(address)
            require(target.scheme == "https" and (target.hostname or "").endswith((".linkedin.com", ".licdn.com")),
                    "LinkedIn sent an unexpected address.", kind="content")
            return call("linkedin", "PUT", address, content=body,
                        headers={**extra, "Content-Type": "application/octet-stream"})[1]
        if not file["video"]:
            put(started["uploadUrl"], file["path"].read_bytes(), bearer(access))
            return started["image"]
        parts = []
        with open(file["path"], "rb") as source:
            for part in started["uploadInstructions"]:
                source.seek(part["firstByte"])
                parts.append(put(part["uploadUrl"], source.read(part["lastByte"]-part["firstByte"]+1), {})["etag"])
        call("linkedin", "POST", endpoint+"?action=finalizeUpload", headers=headers, json={"finalizeUploadRequest":
             dict(video=started["video"], uploadToken=started["uploadToken"], uploadedPartIds=parts)})
        return started["video"]

    def ready(self, account, access, prepared):
        """Wait until the network has finished with the pictures or video."""
        if self.store.practice:
            return
        if account["network"] == "threads":
            self.threads_wait(access, prepared["container"])
        urn = prepared.get("content", {}).get("media", {}).get("id", "")
        if urn.startswith("urn:li:video:"):
            for _ in range(60):
                state = call("linkedin", "GET", f"{LI}/rest/videos/{quote(urn, safe='')}",
                             headers=self.linkedin_headers(access))[0]["status"]
                if state == "AVAILABLE":
                    return
                require(state in ("PROCESSING", "WAITING_UPLOAD"), "LinkedIn couldn’t use this video.", kind="content")
                time.sleep(5)
            raise httpx.ReadTimeout("LinkedIn is still processing the video")

    def send(self, account, access, prepared):
        """Publish. Returns (id, address or None). Never repeats a request by itself."""
        if self.store.practice:
            return "practice", None
        network, remote = account["network"], account["remote"]
        if network == "x":
            key = call("x", "POST", X+"/tweets", headers=bearer(access), json=prepared)[0]["data"]["id"]
            address = "https://x.com/i/status/"+quote(key, safe="")
        elif network == "bluesky":
            data, _ = call("bluesky", "POST", SKY+"repo.createRecord", headers=bearer(access), json=prepared)
            key = data["uri"]
            address = self.bluesky_address(prepared)
        elif network == "threads":
            key = call("threads", "POST", f"{META}/v1.0/{remote}/threads_publish", headers=bearer(access),
                       data={"creation_id": prepared["container"]})[0]["id"]
            address = None
        else:
            _, headers = call("linkedin", "POST", LI+"/rest/posts", headers=self.linkedin_headers(access), json=prepared)
            key = headers["x-restli-id"]
            address = f"https://www.linkedin.com/feed/update/{quote(key, safe=':')}/"
        require(isinstance(key, str) and 0 < len(key) <= 300)
        return key, address

    @staticmethod
    def bluesky_address(prepared):
        return f"https://bsky.app/profile/{prepared['repo']}/post/{prepared['rkey']}"

    def look(self, account, access, prepared):
        """After silence, ask whether the post exists.

        Returns (id, address) when it does, False when the network says it doesn't, and None when it can't tell.
        X and LinkedIn give no proof to an app like this one, so they always answer None.
        """
        network = account["network"]
        if self.store.practice or network in ("x", "linkedin"):
            return None
        if network == "threads":
            state = self.threads_state(access, prepared["container"])
            # Threads answers a repeated publish of the same container with the id of the existing post.
            return self.send(account, access, prepared) if state == "PUBLISHED" else (
                False if state in ("FINISHED", "EXPIRED", "ERROR") else None)
        try:
            found, _ = call("bluesky", "GET", SKY+"repo.getRecord", headers=bearer(access),
                            params={name: prepared[name] for name in ("repo", "collection", "rkey")})
        except RemoteError as exc:
            if exc.status == 400 and exc.meaning == "content":
                return False
            raise
        return found["uri"], self.bluesky_address(prepared)

    def address(self, access, key):
        """Threads gives the public address only after publishing. None when it doesn't."""
        if self.store.practice:
            return None
        found = call("threads", "GET", f"{META}/v1.0/{quote(key, safe='')}", headers=bearer(access),
                     params={"fields": "permalink"})[0].get("permalink")
        parts = urlsplit(found or "")
        known = parts.scheme == "https" and parts.hostname in ("www.threads.com", "threads.com", "www.threads.net",
                                                               "threads.net")
        return found if known else None


def sky_token(answer):
    """Bluesky's token names its own end. It is used only to renew in time, never trusted for access."""
    middle = answer["accessJwt"].split(".")[1]
    ends = json.loads(base64.urlsafe_b64decode(middle+"="*(-len(middle) % 4)))["exp"]
    return dict(access=answer["accessJwt"], refresh=answer["refreshJwt"], expires=float(ends))


__all__ = ["HOSTS", "LI", "META", "SKY", "X", "Networks", "Problem", "RemoteError", "Skew", "bearer", "call",
           "measure_clock", "sky_token"]
