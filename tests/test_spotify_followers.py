"""a follower jump is arithmetic between two checks, so the arithmetic is what gets pinned."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from engine.workers import spotify


def account(followers: int, playlists: int = 12) -> dict:
    return {"id": "rj", "display_name": "RJ", "followers": followers,
            "public_playlists": playlists, "url": "https://open.spotify.com/user/rj"}


class TestFollowerJump(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False).name
        self.env = mock.patch.dict(os.environ, {"SLEUTH_COUNTERS_FILE": self.tmp})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        if os.path.exists(self.tmp):
            os.unlink(self.tmp)

    def _run(self, followers: int, quiet_since: str | None = None, playlists: int = 12):
        with mock.patch.object(spotify, "_token", return_value=("tok", "")), \
             mock.patch.object(spotify, "resolve_account", return_value=account(followers, playlists)), \
             mock.patch.object(spotify, "profile_playlists", return_value=([], "")), \
             mock.patch.object(spotify, "search_playlists", return_value=([], "")), \
             mock.patch.object(spotify, "browser_playlists", return_value=([], "")):
            params = {"seed": "rj"}
            if quiet_since:
                params["quiet_since"] = quiet_since
            out = spotify.collect("SB-1", params, mock.Mock(subject={}))
        return next(s for s in out["signals"] if s.kind == "follower_snapshot")

    def test_the_first_check_is_a_baseline_not_a_jump(self):
        first = self._run(1200)
        self.assertFalse(first.observed["comparable"])
        self.assertEqual(first.confidence, "partial")
        self.assertIn("baseline", first.note)

    def test_the_second_check_reports_the_jump(self):
        self._run(1200)
        second = self._run(1209)
        self.assertTrue(second.observed["comparable"])
        self.assertEqual(second.observed["deltas"]["followers"], 9)
        self.assertEqual(second.observed["deltas"]["public_playlists"], 0)
        self.assertEqual(second.observed["moved"], ["followers"])
        self.assertEqual(second.confidence, "confirmed")

    def test_a_jump_after_the_quiet_claim_is_the_finding(self):
        self._run(1200)
        second = self._run(1209, quiet_since="2027-01-01T22:00:00Z")
        self.assertTrue(second.observed["moved_while_quiet"])

    def test_a_still_number_after_the_claim_is_a_finding_too(self):
        self._run(1200)
        second = self._run(1200, quiet_since="2027-01-01T22:00:00Z")
        self.assertFalse(second.observed["moved_while_quiet"])
        self.assertIn("nothing moved", second.note)

    def test_no_counters_means_no_snapshot_rather_than_a_zero(self):
        self.assertIsNone(spotify._follower_snapshot({}, {"id": "rj"}))
        self.assertIsNone(spotify._follower_snapshot({}, {"followers": None, "id": "rj"}))


if __name__ == "__main__":
    unittest.main()
