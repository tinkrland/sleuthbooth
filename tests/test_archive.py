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
        with mock.patch.object(archive, "_get", fake_get):
            archive.collect(docket, "natgeo")
        signals = docket.of("history")
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0].confidence, "partial")
        self.assertEqual(signals[0].observed["captures"][0]["captures"], 2)
        self.assertEqual(signals[0].observed["tombstoned_in_dump"], 1)
        self.assertIn("dumps", signals[0].note)

    def test_nothing_anywhere_is_blocked_with_the_reason(self):
        docket = Docket("ghost")
        with mock.patch.object(archive, "_get", return_value=[]):
            archive.collect(docket, "ghost")
        self.assertFalse(docket.usable())
        self.assertIn("nothing archived", docket.signals[0].note)
