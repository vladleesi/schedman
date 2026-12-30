import json
import re
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from schedmen import __version__

ROOT = Path(__file__).parents[1]


class Release(unittest.TestCase):
    def test_changelog_starts_with_this_version_and_a_date(self):
        first = re.search(r"^## (.+)$", (ROOT/"CHANGELOG.md").read_text("utf-8"), re.M)[1]
        self.assertRegex(first, rf"^{re.escape(__version__)}, [A-Z][a-z]+ \d{{1,2}}, \d{{4}}$")

    def test_every_drawing_is_whole(self):
        drawings = sorted((ROOT/"schedmen/static/art").glob("*.svg"))
        self.assertGreater(len(drawings), 20)
        for path in drawings:
            with self.subTest(path.name):
                self.assertEqual(ElementTree.parse(path).getroot().tag, "{http://www.w3.org/2000/svg}svg")

    def test_browser_tools_are_pinned_and_quiet(self):
        """The Chrome tools report usage and page addresses unless told not to."""
        words = json.loads((ROOT/".mcp.json").read_text("utf-8"))["mcpServers"]["chrome-devtools"]["args"]
        self.assertTrue(any(re.fullmatch(r"chrome-devtools-mcp@\d+\.\d+\.\d+", word) for word in words))
        self.assertLessEqual({"--no-usage-statistics", "--no-performance-crux", "--isolated"}, set(words))
        self.assertEqual(json.loads((ROOT/".mwgrc").read_text("utf-8")), {"telemetry": False})


if __name__ == "__main__":
    unittest.main()
