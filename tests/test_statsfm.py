"""stats.fm is the keyless spotify clock, so pin the read and the clock wiring."""

from __future__ import annotations

import unittest
from unittest import mock

from engine import forensics
from recon.signals import CONFIRMED, Docket, PARTIAL, Signal
from recon.sources import statsfm

PROFILE = {"item": {"id": "248obqzfr25hku1ox8jmcxfd6", "customId": "spotify", "displayName": "Jannis",
                    "createdAt": "2022-09-03T16:49:16.405Z", "timezone": "Europe/Berlin",
                    "isPlus": True, "isPro": False}}
STREAMS = {"items": [
    {"endTime": "2027-01-01T22:02:30.362Z", "platform": "spotify", "durationMs": 210000,
     "track": {"name": "Would It Matter", "artists": [{"name": "Skillet"}],
               "album": {"name": "Rise"}}},
    {"endTime": "2027-01-01T21:58:02.000Z", "platform": "spotify", "durationMs": 195000,
     "track": {"name": "Hero", "artists": [{"name": "Skillet"}], "album": {"name": "Rise"}}},
]}
TOP = {"items": [{"position": 1, "streams": 412, "artist": {"name": "Skillet"}},
                 {"position": 2, "streams": 388, "artist": {"name": "Metric"}}]}


def router(path: str):
    if path.endswith("/streams/recent"):
        return STREAMS
    if path.endswith("/top/artists"):
        return TOP
    return PROFILE


class TestItReads(unittest.TestCase):
    def test_profile_streams_and_taste(self):
        with mock.patch.object(statsfm.net, "fetch", side_effect=lambda url, **kw: router(url)):
            d = Docket("spotify")
            statsfm.collect(d, "@spotify")
        self.assertEqual(d.of("identity")[0].observed["display_name"], "Jannis")
        clock = d.of("stream_telemetry")[0]
        self.assertEqual(clock.confidence, CONFIRMED)
        self.assertEqual(clock.observed["newest"], "2027-01-01T22:02:30+00:00")
        self.assertEqual(clock.observed["streams"][0]["artist"], "Skillet")
        self.assertEqual(d.of("taste")[0].observed["top_artists"][0]["streams"], 412)

    def test_a_quiet_since_claim_is_counted_against_the_streams(self):
        with mock.patch.object(statsfm.net, "fetch", side_effect=lambda url, **kw: router(url)):
            d = Docket("spotify")
            statsfm.collect(d, "spotify", quiet_since="2027-01-01T21:59:00Z")
        clock = d.of("stream_telemetry")[0]
        self.assertEqual(clock.observed["streams_after_quiet_since"], 1)

    def test_a_profile_with_no_streams_is_partial(self):
        with mock.patch.object(statsfm.net, "fetch",
                               side_effect=lambda url, **kw: {"items": []} if "streams" in url else PROFILE):
            d = Docket("quiet")
            statsfm.collect(d, "quiet")
        activity = d.of("activity")[0]
        self.assertEqual(activity.confidence, PARTIAL)
        self.assertIn("not a quiet zero", activity.note)


class TestItRefuses(unittest.TestCase):
    def test_no_profile_blocks_instead_of_inventing_one(self):
        with mock.patch.object(statsfm.net, "fetch", side_effect=RuntimeError("404")):
            d = Docket("nobody")
            statsfm.collect(d, "nobody")
        self.assertFalse(d.usable())
        self.assertIn("not evidence either way", d.signals[-1].note)

    def test_it_is_free_so_it_is_not_metered(self):
        from recon.sources import registry
        self.assertFalse(statsfm.METERED)
        self.assertNotIn("statsfm", registry.metered())
        self.assertIn("statsfm", registry.available())


class TestTheClockReachesStage3(unittest.TestCase):
    def test_streams_and_a_film_land_in_one_window(self):
        clock = Signal("statsfm", "tyler", "stream_telemetry",
                       {"streams": [{"at": "2027-01-01T22:02:30+00:00", "track": "Hero"}]},
                       None, CONFIRMED, "utc")
        film = Signal("letterboxd", "tyler", "temporal_cooccurrence",
                      {"hits": [{"film": "Heat", "target_logged": "2027-01-01T21:40:00Z",
                                 "other_logged": "2027-01-01T23:10:00Z"}]}, None, CONFIRMED, "")
        events = forensics.timeline([clock, film])
        self.assertEqual({e["source"] for e in events}, {"statsfm", "letterboxd"})
        windows = forensics.cross_source_windows(events)
        self.assertTrue(windows)


class TestTheEngineWorker(unittest.TestCase):
    def test_the_worker_files_a_confirmed_clock(self):
        from engine.workers import streams as worker

        with mock.patch.object(statsfm.net, "fetch", side_effect=lambda url, **kw: router(url)):
            out = worker.collect("SB-1", {"seed": "spotify", "handle": "spotify"}, None)
        kinds = [s.kind for s in out["signals"]]
        self.assertIn("stream_telemetry", kinds)
        self.assertEqual(out["streams"], 2)
        self.assertEqual([a.status for a in out["audit"]], ["live"])

    def test_a_subject_without_a_profile_is_a_blocked_audit_entry_not_a_crash(self):
        from engine.workers import streams as worker

        with mock.patch.object(statsfm.net, "fetch", side_effect=RuntimeError("404")):
            out = worker.collect("SB-2", {"seed": "nobody", "handle": "nobody"}, None)
        self.assertEqual(out["signals"], [])
        self.assertEqual(out["audit"][0].status, "blocked")


class TestAppleMusicLink(unittest.TestCase):
    def test_a_linked_apple_music_account_is_recorded_as_a_fact(self):
        linked = {**PROFILE, "item": {**PROFILE["item"], "appleMusicAuth": {"displayName": "jannis"}}}
        with mock.patch.object(statsfm.net, "fetch",
                               side_effect=lambda url, **kw: linked if "streams" not in url and "top" not in url else STREAMS):
            d = Docket("spotify")
            statsfm.collect(d, "spotify")
        self.assertTrue(d.of("identity")[0].observed["apple_music_linked"])

    def test_no_link_is_false_not_unknown(self):
        with mock.patch.object(statsfm.net, "fetch", side_effect=lambda url, **kw: router(url)):
            d = Docket("spotify")
            statsfm.collect(d, "spotify")
        self.assertFalse(d.of("identity")[0].observed["apple_music_linked"])

    def test_audible_and_podcasts_are_named_refusals(self):
        from recon.sources import registry
        table = registry.status_table()
        self.assertEqual(table["audible"]["status"], "unavailable")
        self.assertEqual(table["podcasts"]["status"], "unavailable")
        self.assertIn("episode", table["podcasts"]["why"] + registry.CAPABILITY["podcasts"][2])
