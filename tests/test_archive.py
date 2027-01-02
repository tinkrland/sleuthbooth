"""what the dumps kept, and the difference between "archived" and "proven deleted"."""

from __future__ import annotations

import unittest
from unittest import mock

from recon.signals import Docket
from recon.sources import archive

# the cdx rows as `fl=timestamp,original,statuscode` actually returns them: the header names the
# columns, and every later row starts with the timestamp
CDX = [["timestamp", "original", "statuscode"],
       ["20090104110708", "http://twitter.com/natgeo", "200"],
       ["20100406070451", "http://twitter.com/natgeo", "200"]]
DUMP = {"data": [
    {"id": "abc", "created_utc": 1508021526, "subreddit": "space", "score": 12,
     "body": "Thanks for tuning in to the AMA.", "link_id": "t3_xyz"},
    {"id": "def", "created_utc": 1508020000, "subreddit": "AskMen", "score": 3,
     "body": "[deleted]", "link_id": "t3_abc"},
]}


def fake_get(url, timeout=25):
    if "cdx" in url:
        return CDX
    if "comment" in url:
        return DUMP
    return {"data": []}


class TestCaptures(unittest.TestCase):
    def test_the_header_row_is_not_a_capture(self):
        with mock.patch.object(archive, "_get", fake_get):
            seen = archive.captures("twitter.com", "@natgeo")
        self.assertEqual(seen["captures"], 2)
        self.assertEqual(seen["first"], "20090104110708")
        self.assertEqual(seen["last"], "20100406070451")
        self.assertIn("web.archive.org/web/20090104110708", seen["oldest_capture_url"])

    def test_nothing_archived_is_zero_not_an_error(self):
        with mock.patch.object(archive, "_get", return_value=[]):
            seen = archive.captures("x.com", "nobody")
        self.assertEqual(seen["captures"], 0)
        self.assertIsNone(seen["last"])


class TestDumps(unittest.TestCase):
    def test_bodies_are_kept_and_tombstones_are_counted(self):
        with mock.patch.object(archive, "_get", fake_get):
            dump = archive.dumped("someone")
        self.assertEqual(dump["count"], 2)
        self.assertEqual(dump["tombstones"], 1)
        self.assertIn("Thanks for tuning in", dump["items"][0]["text"])
        self.assertTrue(dump["items"][1]["tombstone"])
        self.assertEqual(dump["subreddits"], ["AskMen", "space"])

    def test_a_permalink_points_at_the_thread(self):
        with mock.patch.object(archive, "_get", fake_get):
            dump = archive.dumped("someone")
        self.assertEqual(dump["items"][0]["url"], "https://reddit.com/comments/xyz/_/abc")


class TestCollect(unittest.TestCase):
    def test_captures_and_dump_become_one_history_signal(self):
        docket = Docket("natgeo")
        empty = {"capture": "x", "posts": [], "url": "u", "refusal": "nothing readable"}
        with mock.patch.object(archive, "_get", fake_get), \
             mock.patch.object(archive, "snapshot_posts", return_value=empty):
            archive.collect(docket, "natgeo")
        signals = docket.of("history")
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0].confidence, "partial")
        self.assertEqual(signals[0].observed["captures"][0]["captures"], 2)
        self.assertEqual(signals[0].observed["tombstoned_in_dump"], 1)
        self.assertIn("dumps", signals[0].note)

    def test_nothing_anywhere_is_blocked_with_the_reason(self):
        docket = Docket("ghost")
        with mock.patch.object(archive, "_get", return_value=[]), \
             mock.patch.object(archive, "snapshot_posts", side_effect=AssertionError("no network")):
            archive.collect(docket, "ghost")
        self.assertFalse(docket.usable())
        self.assertIn("nothing archived", docket.signals[0].note)


CLASSIC = """<html><head><title>Twitter / natgeo</title></head><body>
<div class="hentry status"><span class="entry-content">me acabo de hacer una cuenta en twitter!</span>
<span class="entry-date">Jan 4, 2009</span></div>
<div class="hentry status"><span class="entry-content">waw, hace un a&#241;o que no posteo</span>
<span class="entry-date">Jan 5, 2009</span></div>
</body></html>"""

SHELL = """<html><head><title>x.com</title>
<meta property="og:description" content="https://t.co/ZdBx5WABYx"/></head>
<body><div id="react-root"></div><script>window.__DATA__={}</script></body></html>"""


class TestSnapshotText(unittest.TestCase):
    """a capture is only useful if the words can be got back out of it."""

    def _fetch(self, body):
        class Resp:
            def __init__(self, payload):
                self.payload = payload

            def read(self, _n=None):
                return self.payload.encode()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return lambda req, timeout=45: Resp(body)

    def test_classic_markup_gives_the_posts_back_in_order(self):
        with mock.patch.object(archive.urllib.request, "urlopen", self._fetch(CLASSIC)):
            out = archive.snapshot_posts("20090104110708", "http://twitter.com/natgeo")
        self.assertIsNone(out["refusal"])
        self.assertEqual(len(out["posts"]), 2)
        self.assertIn("me acabo de hacer una cuenta", out["posts"][0]["text"])
        self.assertIn("hace un año", out["posts"][1]["text"])  # the entity is decoded, not raw

    def test_a_javascript_shell_is_a_refusal_not_an_empty_profile(self):
        with mock.patch.object(archive.urllib.request, "urlopen", self._fetch(SHELL)):
            out = archive.snapshot_posts("20261207072035", "https://x.com/elonmusk")
        self.assertEqual(out["posts"], [])
        self.assertIn("javascript shell", out["refusal"])

    def test_an_offline_archive_says_offline(self):
        body = "<html><title>Internet Archive: Temporarily Offline</title></html>"
        with mock.patch.object(archive.urllib.request, "urlopen", self._fetch(body)):
            out = archive.snapshot_posts("20240101000000", "https://x.com/anyone")
        self.assertIn("offline", out["refusal"])

    def test_recovered_posts_ride_along_with_the_captures(self):
        docket = Docket("natgeo")
        with mock.patch.object(archive, "_get", fake_get), \
             mock.patch.object(archive, "snapshot_posts",
                               return_value={"capture": "2009", "posts": [{"text": "old", "at": None}],
                                             "url": "u", "refusal": None}):
            archive.collect(docket, "natgeo")
        observed = docket.of("history")[0].observed
        self.assertTrue(observed["recovered_posts"])
        self.assertEqual(observed["recovered_posts"][0]["posts"][0]["text"], "old")
