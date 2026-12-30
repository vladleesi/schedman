"""Pure rules: limits, counting, prices and wall-clock time. static/rules.js mirrors the counting."""
import re
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import regex

from .store import Problem, require

MB = 1_000_000
NETWORKS = {
    "x": dict(name="X", limit=280, images=4, image=5*MB, video=512*MB, seconds=140, setup=True),
    "bluesky": dict(name="Bluesky", limit=300, bytes=3000, images=4, image=2*MB, video=300*MB, seconds=180,
                    setup=False),
    "threads": dict(name="Threads", limit=500, images=20, image=8*MB, video=1000*MB, seconds=300, setup=True),
    "linkedin": dict(name="LinkedIn", limit=3000, images=20, image=10*MB, video=500*MB, seconds=1800,
                     smallest=75_000, setup=True),
}
MAX_MEDIA = 4
MAX_TEXT = 12_000
MAX_ALT = 1000
LATE = {"window": 1800, "asap": 86400, "skip": 300, "ask": 300}
# X prices in millionths of a US dollar, from its public price list. A picture description is its own request.
PRICE, PRICE_LINK, PRICE_ALT = 15_000, 200_000, 5_000
# X turns bare names with these endings into links, which changes both the count and the price.
ENDINGS = "com|net|org|io|dev|app|gg|co|me|ai|social|info|xyz|tv|uk|de|fr|eu|us|ca|es|it|nl|pl|ru|jp|br|mx|edu|gov"
LINK = re.compile(r'https?://[^\s<>"\x00-\x1f]+', re.I)
BARE = re.compile(r"(?<![\w@./:-])(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+(?:"+ENDINGS+r")(?![\w-]|\.\w)(?:/[^\s<>\"]*)?", re.I)
EMOJI = regex.compile(r"\p{Extended_Pictographic}|\p{Regional_Indicator}|\u20e3")
PLAIN_X = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))


def trim(url):
    """Drop sentence punctuation after a URL. Keep a closing parenthesis that the URL opened."""
    while url and (url[-1] in ".,!?;:'’”»…" or (url[-1] == ")" and url.count(")") > url.count("("))):
        url = url[:-1]
    return url


def has_link(text):
    return bool(LINK.search(text) or BARE.search(text))


def price(text, media=()):
    """What X lists for one post, in millionths of a dollar."""
    return (PRICE_LINK if has_link(text) else PRICE)+PRICE_ALT*sum(bool(item.get("alt")) for item in media)


def count(network, text):
    """Count text the way the network does. The unit differs: weighted, graphemes or UTF-16."""
    if network == "x":
        text = unicodedata.normalize("NFC", text)
        text = LINK.sub(lambda m: "a"*23+m.group()[len(trim(m.group())):], text)
        text = BARE.sub(lambda m: "a"*23+m.group()[len(trim(m.group())):], text)
    if network == "linkedin":
        return len(text.encode("utf-16-le"))//2
    clusters = regex.findall(r"\X", text)
    if network == "bluesky":
        return len(clusters)
    if network == "threads":
        return sum(len(c.encode()) if EMOJI.search(c) else len(c) for c in clusters)
    return sum(2 if EMOJI.search(c) else sum(
        1 if any(low <= ord(char) <= high for low, high in PLAIN_X) else 2 for char in c) for c in clusters)


def similar(left, right):
    """Tell whether X would likely call two posts the same."""
    def grams(text):
        plain = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())
        return {plain[i:i+3] for i in range(max(1, len(plain)-2))}
    a, b = grams(left), grams(right)
    return len(a & b) >= .78*len(a | b)


def title(text):
    """The first sentence or line, shortened. A post has no title of its own."""
    line = next((part.strip() for part in text.splitlines() if part.strip()), "")
    line = re.split(r"(?<=[.!?])\s", line)[0].rstrip(".")
    return line if len(line) <= 60 else line[:57].rsplit(" ", 1)[0]+"…"


def text(value, limit, empty=False, what="text"):
    require(isinstance(value, str), "Text is missing.")
    require("\0" not in value and len(value) <= limit, f"Keep the {what} under {limit} characters.")
    require(empty or value.strip(), f"Add the {what}.")
    return value


def fields(data, names):
    require(isinstance(data, dict) and data.keys() <= set(names.split()), "This page is out of date. Reload it.")
    return data


def zone(name):
    require(isinstance(name, str) and len(name) <= 80 and name not in ("Factory", "localtime"),
            "Choose a time zone.")
    try:
        return ZoneInfo(name)
    except (ValueError, OSError, ZoneInfoNotFoundError) as exc:
        raise Problem("Choose a time zone.") from exc


def late(value):
    require(value in LATE, "Choose what happens to a late post.")
    return value


def instant(local, name, fold=None):
    """Turn a wall-clock time into a UTC instant, refusing times that don't exist or happen twice."""
    try:
        wall = datetime.strptime(text(local, 16), "%Y-%m-%dT%H:%M")
    except ValueError as exc:
        raise Problem("Pick a day and a time.", kind="when") from exc
    require(2000 <= wall.year <= 2100, "Pick a day and a time.", kind="when")
    tz = zone(name)
    choices = sorted({wall.replace(tzinfo=tz, fold=f).timestamp() for f in (0, 1)})
    choices = [at for at in choices if datetime.fromtimestamp(at, tz).replace(tzinfo=None) == wall]
    require(choices, "The clocks jump over this time. Pick another one.", kind="gap")
    require(len(choices) == 1 or (type(fold) is int and fold in (0, 1)),
            "This time comes around twice that night.", kind="twice")
    return choices[-1 if fold else 0]


def wall(at, name):
    return datetime.fromtimestamp(at, zone(name)).strftime("%Y-%m-%dT%H:%M")
