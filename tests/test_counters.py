"""counters only mean something twice, so the tests are all about the second reading."""

from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
import unittest
from unittest import mock

from recon import counters
from recon.signals import Docket
from recon.sources import _apify, snapchat

T0 = dt.datetime(2027, 1, 1, 10, 0, tzinfo=dt.timezone.utc)
T1 = dt.datetime(2027, 1, 1, 18, 0, tzinfo=dt.timezone.utc)
QUIET = "2027-01-01T09:00:00+00:00"


def profile(story_snaps: int = 4, subscribers: int = 900, views: int = 1000) -> dict:
    return {
        "profileUrl": "https://www.snapchat.com/@tyler", "username1": "tyler", "username2": "tyler",
        "subscribers": subscribers, "isVerified": False, "spotlights": [
            {"title": "one", "views": views, "snaps": [{"timestamp": 1767000000000}]},
        ], "stories": ([{"snaps": [{"timestamp": 1767000000000 + i} for i in range(story_snaps)]}]
                       if story_snaps else []),
    }


class TestOneReading(unittest.TestCase):
    def setUp(self):
        self.file = tempfile.mktemp(suffix=".json")

    def test_the_first_reading_is_a_baseline_and_says_so(self):
        reading = counters.remember("snapchat", "tyler", {"story_snaps": 4}, where=self.file, now=T0)
        self.assertFalse(reading["comparable"])
        self.assertIsNone(reading["previous"])
        self.assertEqual(reading["moved"], [])
        self.assertIn("baseline", counters.describe(reading))

    def test_two_readings_show_the_movement(self):
        counters.remember("snapchat", "tyler", {"story_snaps": 4, "subscribers": 900},
                          quiet_since=QUIET, where=self.file, now=T0)
        reading = counters.remember("snapchat", "tyler", {"story_snaps": 7, "subscribers": 905},
                                    quiet_since=QUIET, where=self.file, now=T1)
        self.assertTrue(reading["comparable"])
        self.assertEqual(reading["deltas"], {"story_snaps": 3, "subscribers": 5})
        self.assertEqual(reading["moved"], ["story_snaps", "subscribers"])
        self.assertTrue(reading["moved_while_quiet"])
        sentence = counters.describe(reading)
        self.assertIn("story_snaps +3", sentence)
        self.assertIn("has not replied since", sentence)

    def test_no_movement_is_also_a_finding(self):
        counters.remember("snapchat", "tyler", {"story_snaps": 4}, where=self.file, now=T0)
        reading = counters.remember("snapchat", "tyler", {"story_snaps": 4}, quiet_since=QUIET,
                                    where=self.file, now=T1)
        self.assertEqual(reading["moved"], [])
        self.assertFalse(reading["moved_while_quiet"])
        self.assertIn("nothing moved", counters.describe(reading))

    def test_a_counter_that_appears_later_is_not_a_delta(self):
        counters.remember("snapchat", "tyler", {"story_snaps": 4}, where=self.file, now=T0)
        reading = counters.remember("snapchat", "tyler", {"story_snaps": 4, "subscribers": 900},
                                    where=self.file, now=T1)
        self.assertEqual(reading["deltas"], {"story_snaps": 0})
        self.assertEqual(reading["moved"], [])

    def test_handles_and_sources_do_not_share_a_slot(self):
        counters.remember("snapchat", "tyler", {"story_snaps": 1}, where=self.file, now=T0)
        other = counters.remember("snapchat", "@TYLER", {"story_snaps": 9}, where=self.file, now=T1)
        self.assertTrue(other["comparable"])  # same handle, case and @ folded
        elsewhere = counters.remember("x", "tyler", {"story_snaps": 9}, where=self.file, now=T1)
        self.assertFalse(elsewhere["comparable"])  # different source, fresh baseline

    def test_a_corrupt_file_does_not_stop_a_reading(self):
        with open(self.file, "w") as fh:
            fh.write("{not json")
        reading = counters.remember("snapchat", "tyler", {"story_snaps": 2}, where=self.file, now=T0)
        self.assertFalse(reading["comparable"])
        self.assertEqual(counters.load(self.file)["snapchat:tyler"]["counters"], {"story_snaps": 2})

    def test_the_file_is_valid_json_after_a_write(self):
        counters.remember("snapchat", "tyler", {"story_snaps": 2}, where=self.file, now=T0)
        json.loads(open(self.file).read())

    def test_strings_are_not_counted_as_numbers(self):
        counters.remember("snapchat", "tyler", {"story_snaps": 2, "note": "4"}, where=self.file, now=T0)
        reading = counters.remember("snapchat", "tyler", {"story_snaps": 3, "note": "5"},
                                    where=self.file, now=T1)
        self.assertEqual(reading["deltas"], {"story_snaps": 1})


class TestSnapchatDelta(unittest.TestCase):
    def setUp(self):
        self.file = tempfile.mktemp(suffix=".json")
        self.env = mock.patch.dict(os.environ, {"SLEUTH_COUNTERS_FILE": self.file}, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        if os.path.exists(self.file):
            os.unlink(self.file)

    def _run(self, item: dict, quiet_since: str | None = None) -> Docket:
        with mock.patch.object(_apify, "run", return_value=([item], "actor, 1 item(s)")):
            docket = Docket("tyler")
            snapchat.collect(docket, "tyler", quiet_since=quiet_since)
        return docket

    def test_the_second_check_reports_snaps_added_while_he_was_quiet(self):
        self._run(profile(story_snaps=4, subscribers=900), quiet_since=QUIET)
        docket = self._run(profile(story_snaps=7, subscribers=900), quiet_since=QUIET)
        delta = docket.of("counter_delta")[0]
        self.assertEqual(delta.observed["deltas"]["story_snaps"], 3)
        self.assertEqual(delta.observed["deltas"]["subscribers"], 0)
        self.assertEqual(delta.observed["moved"], ["story_snaps"])
        self.assertTrue(delta.observed["moved_while_quiet"])
        self.assertEqual(delta.confidence, "partial")
        self.assertIn("friend-only", delta.note)

    def test_the_counters_are_the_public_ones(self):
        docket = self._run(profile(story_snaps=4, subscribers=900, views=1000))
        current = docket.of("counter_delta")[0].observed["current"]
        self.assertEqual(current["story_snaps"], 4)
        self.assertEqual(current["spotlights"], 1)
        self.assertEqual(current["spotlight_views"], 1000)
        self.assertEqual(current["subscribers"], 900)

    def test_a_refusal_does_not_write_a_reading(self):
        with mock.patch.object(_apify, "run", return_value=([], "actor, 0 item(s)")):
            docket = Docket("tyler")
            snapchat.collect(docket, "tyler")
        self.assertEqual(docket.of("counter_delta"), [])
        self.assertEqual(counters.load(self.file), {})


class TestTheClaimReachesTheComparison(unittest.TestCase):
    """the flag is useless if no entry point can carry the caller's claim to it."""

    def setUp(self):
        self.file = tempfile.mktemp(suffix=".json")
        self.env = mock.patch.dict(os.environ, {"SLEUTH_COUNTERS_FILE": self.file}, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        if os.path.exists(self.file):
            os.unlink(self.file)

    def test_registry_passes_it_only_to_adapters_that_take_it(self):
        from recon.sources import registry

        class Takes:
            @staticmethod
            def collect(docket, handle, quiet_since=None):
                docket.add(__import__("recon.signals", fromlist=["Signal"]).Signal(
                    "snapchat", handle, "counter_delta", {"quiet_since": quiet_since}, None, "partial", "x"))

        class Refuses:
            @staticmethod
            def collect(docket, handle):
                docket.add(__import__("recon.signals", fromlist=["Signal"]).Signal(
                    "github", handle, "identity", {"handle": handle}, None, "confirmed", "x"))

        with mock.patch.dict(registry.ADAPTERS, {"snapchat": Takes, "github": Refuses}, clear=False):
            with mock.patch.object(registry, "available", return_value=["snapchat", "github"]):
                docket = Docket("tyler")
                registry.collect_all(docket, "tyler", quiet_since=QUIET)
        self.assertEqual(docket.of("counter_delta")[0].observed["quiet_since"], QUIET)
        self.assertEqual(docket.of("identity")[0].observed["handle"], "tyler")

    def test_the_desk_tool_forwards_the_claim(self):
        from desk.tools import IntakeDesk
        from recon.signals import PARTIAL, Signal

        def fake(docket, handle, only=None, quiet_since=None):
            docket.add(Signal("snapchat", handle, "counter_delta",
                              {"quiet_since": quiet_since, "comparable": True, "moved": ["story_snaps"],
                               "deltas": {"story_snaps": 2}, "current": {}, "checked_at": "now"},
                              None, PARTIAL, "story_snaps +2"))
            return ["snapchat"]

        desk = IntakeDesk()
        with mock.patch("desk.tools.collect_all", side_effect=fake):
            desk.pull_footprint(handle="tyler", sources=["snapchat"], quiet_since=QUIET)
        self.assertEqual(desk.docket.of("counter_delta")[0].observed["quiet_since"], QUIET)


class TestReportShowsIt(unittest.TestCase):
    def setUp(self):
        self.file = tempfile.mktemp(suffix=".json")
        self.env = mock.patch.dict(os.environ, {"SLEUTH_COUNTERS_FILE": self.file}, clear=False)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        if os.path.exists(self.file):
            os.unlink(self.file)

    def _docket(self, readings: list[dict]) -> Docket:
        from recon.signals import PARTIAL, Signal

        docket = Docket("tyler")
        for reading in readings:
            docket.add(Signal("snapchat", "tyler", "counter_delta", reading,
                              "https://www.snapchat.com/add/tyler", PARTIAL, counters.describe(reading)))
        return docket

    def test_the_briefing_prints_the_movement_and_the_callers_claim(self):
        from brief.render import render

        first = counters.remember("snapchat", "tyler", {"story_snaps": 4}, quiet_since=QUIET, now=T0,
                                  where=self.file)
        second = counters.remember("snapchat", "tyler", {"story_snaps": 7}, quiet_since=QUIET, now=T1,
                                   where=self.file)
        report = render(self._docket([first, second]))
        self.assertIn("counters, compared to the previous reading", report)
        self.assertIn("story_snaps +3", report)
        self.assertIn("moved while the caller says he has not replied", report)

    def test_a_baseline_is_labelled_a_baseline_in_the_report(self):
        from brief.render import render

        only = counters.remember("snapchat", "tyler", {"story_snaps": 4}, now=T0, where=self.file)
        report = render(self._docket([only]))
        self.assertIn("a baseline, not a change", report)


if __name__ == "__main__":
    unittest.main()
