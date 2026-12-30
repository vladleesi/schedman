"""Release the version in schedmen/__init__.py with its text from CHANGELOG.md, unless it is already out.

Run by the release workflow. `python .github/release.py --show` only prints what would be released.
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def version():
    return re.search(r'__version__ = "(\d+\.\d+\.\d+)"', (ROOT/"schedmen/__init__.py").read_text(encoding="utf-8"))[1]


def notes(wanted):
    """The changelog's text under one version. A version without a date isn't ready."""
    text = (ROOT/"CHANGELOG.md").read_text(encoding="utf-8")
    found = re.search(rf"^## {re.escape(wanted)}, [A-Z][a-z]+ \d{{1,2}}, \d{{4}}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not found or not found[1].strip():
        raise SystemExit(f"CHANGELOG.md needs a dated entry for {wanted}.")
    return found[1].strip()+"\n"


def gh(*words, fine=(0,)):
    done = subprocess.run(["gh", *words], capture_output=True, text=True, encoding="utf-8")  # noqa: S603, S607 - fixed words
    if done.returncode not in fine:
        raise SystemExit(f"gh {words[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip() if done.returncode == 0 else ""


def main():
    wanted, tag = version(), "v"+version()
    text = notes(wanted)
    if sys.argv[1:] == ["--show"]:
        print(tag, text, sep="\n\n")
        return
    commit, place = os.environ["GITHUB_SHA"], os.environ["GITHUB_REPOSITORY"]
    tagged = gh("api", f"repos/{place}/git/matching-refs/tags/{tag}", "--jq", f'.[] | select(.ref == "refs/tags/{tag}") | .object.sha')
    released = gh("release", "list", "--repo", place, "--limit", "1000", "--json", "tagName", "--jq", ".[].tagName").splitlines()
    if tag in released:
        print(f"{tag} is already out. Nothing to do.")
        return
    if tagged and tagged != commit:
        raise SystemExit(f"{tag} already marks another commit, {tagged}. Choose a new version.")
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder)/"notes.md"
        file.write_text(text, encoding="utf-8")
        print(gh("release", "create", tag, "--repo", place, "--target", commit, "--title", f"Schedmen {wanted}",
                 "--notes-file", str(file)))
    made = gh("api", f"repos/{place}/commits/{tag}", "--jq", ".sha")
    if made != commit:
        raise SystemExit(f"{tag} marks {made}, not {commit}.")
    print(f"{tag} marks {commit}.")


if __name__ == "__main__":
    main()
