"""lastfm reads through a metered actor, so the parsing and the refusals are what need pinning."""

from __future__ import annotations

import unittest
from unittest import mock

from recon.signals import CONFIRMED, Docket, PARTIAL
from recon.sources import _apify, lastfm

ROWS = [
    {"rowType": "user", "section": "user_profile", "name": "lastfm", "displayName": "lastfm",
     "realName": "last fm", "scrobbles": 8378, "artistCount": 1877, "lovedTracksCount": 40,
     "scrobblingSince": "28 Oct 2002", "coverUrl": "https://img/x.png",
     "url": "https://www.last.fm/user/lastfm"},
    {"rowType": "track", "section": "user_recent_tracks", "name": "Live It Out",
     "artistName": "Metric", "playedAt": "2027-01-01T22:41:00Z", "loved": False},
    {"rowType": "track", "section": "user_recent_tracks", "name": "Combat Baby",
     "artistName": "Metric", "playedAt": "2027-01-01T22:36:00Z", "loved": True},
    {"rowType": "artist", "section": "user_top_artists", "name": "Metric", "userPlays": 412},
]


def docket() -> Docket:
    return Docket("lastfm")


class TestItReads(unittest.TestCase):
    def test_profile_and_recent_tracks_become_two_signals(self):
        with mock.patch.object(_apify, "run", return_value=(ROWS, "actor, 4 item(s)")):
            d = docket()
            lastfm.collect(d, "@lastfm")
        identity = d.of("identity")[0]
        self.assertEqual(identity.observed["scrobbles"], 8378)
        self.assertEqual(identity.observed["scrobbling_since"], "28 Oct 2002")
        activity = d.of("activity")[0]
        self.assertEqual(activity.confidence, CONFIRMED)
        self.assertEqual(len(activity.observed["recent"]), 2)
        self.assertEqual(activity.observed["recent"][0]["track"], "Live It Out")
        self.assertIn("utc", activity.note)

    def test_one_run_pays_once_even_when_lookup_is_called_again(self):
        with mock.patch.object(_apify, "run", return_value=(ROWS, "actor, 4 item(s)")) as run:
            lastfm.collect(docket(), "lastfm")
        self.assertEqual(run.call_count, 1)

    def test_a_profile_with_no_scrobbles_is_partial_not_a_quiet_zero(self):
        with mock.patch.object(_apify, "run", return_value=(ROWS[:1], "actor, 1 item(s)")):
            d = docket()
            lastfm.collect(d, "lastfm")
        activity = d.of("activity")[0]
        self.assertEqual(activity.confidence, PARTIAL)
        self.assertIn("not a quiet zero", activity.note)
        self.assertEqual(activity.observed["recent"], [])

    def test_a_timestamp_without_a_zone_is_read_as_utc(self):
        row = {"section": "user_recent_tracks", "name": "x", "playedAt": "2027-01-01T22:41:00"}
        stamp = lastfm._stamp(row)
        self.assertEqual(stamp.isoformat(), "2027-01-01T22:41:00+00:00")


class TestItRefuses(unittest.TestCase):
    def test_a_missing_token_blocks_the_source_instead_of_raising(self):
        with mock.patch.object(_apify, "run", side_effect=_apify.MissingKey("APIFY_API_TOKEN is not set")):
            d = docket()
            lastfm.collect(d, "lastfm")
        self.assertFalse(d.usable())
        self.assertIn("APIFY_API_TOKEN", d.signals[-1].note)

    def test_an_actor_failure_blocks_with_the_reason(self):
        with mock.patch.object(_apify, "run", side_effect=RuntimeError("run-failed")):
            d = docket()
            lastfm.collect(d, "lastfm")
        self.assertFalse(d.usable())
        self.assertIn("run-failed", d.signals[-1].note)

    def test_it_is_metered_so_a_default_intake_does_not_spend(self):
        self.assertTrue(lastfm.METERED)
        from recon.sources import registry
        self.assertIn("lastfm", registry.metered())
