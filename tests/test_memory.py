"""session memory: the second call about the same subject is cheaper, and says so."""

from __future__ import annotations

import tempfile
import unittest
from unittest import mock

from desk.memory import Memory
from desk.tools import IntakeDesk
from recon.signals import Docket, Signal


def _docket() -> Docket:
    docket = Docket("tyler")
    docket.add(Signal("github", "tyler", "identity", {"handle": "tyler", "location": "leeds"},
                      "https://github.com/tyler"))
    docket.add(Signal("github", "tyler", "activity", {"n": 12, "late_night_share": 0.25},
                      "https://github.com/tyler"))
    return docket


class TestSnapshots(unittest.TestCase):
    def test_a_snapshot_round_trips_with_its_age(self):
        with tempfile.TemporaryDirectory() as root:
            memory = Memory(root=root, ttl_s=60)
            memory.save("tyler", _docket(), "caller-a")
            blob = memory.load("tyler", "caller-a")
            self.assertEqual(blob["subject"], "tyler")
            self.assertLess(blob["age_s"], 5)

    def test_a_snapshot_expires(self):
        with tempfile.TemporaryDirectory() as root:
            memory = Memory(root=root, ttl_s=0)
            memory.save("tyler", _docket(), "caller-a")
            self.assertIsNone(memory.load("tyler", "caller-a"))

    def test_another_caller_does_not_get_the_snapshot(self):
        with tempfile.TemporaryDirectory() as root:
            memory = Memory(root=root, ttl_s=60)
            memory.save("tyler", _docket(), "caller-a")
            self.assertIsNone(memory.load("tyler", "caller-b"))

    def test_restore_rebuilds_real_signals(self):
        with tempfile.TemporaryDirectory() as root:
            memory = Memory(root=root, ttl_s=60)
            memory.save("tyler", _docket(), "caller-a")
            docket, meta = memory.restore("tyler", "caller-a")
            self.assertEqual(len(docket.signals), 2)
            self.assertEqual(docket.of("activity")[0].observed["n"], 12)
            self.assertIn("age_minutes", meta)

    def test_caller_history_is_newest_first_and_deduplicated(self):
        with tempfile.TemporaryDirectory() as root:
            memory = Memory(root=root, ttl_s=60)
            memory.remember_caller("caller-a", "tyler")
            memory.remember_caller("caller-a", "sophia")
            memory.remember_caller("caller-a", "tyler")
            subjects = [c["subject"] for c in memory.prior_cases("caller-a")]
            self.assertEqual(subjects, ["tyler", "sophia"])

    def test_an_unknown_caller_has_no_history(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(Memory(root=root).prior_cases("nobody"), [])


class TestDeskReuse(unittest.TestCase):
    def _desk(self, root: str) -> IntakeDesk:
        return IntakeDesk(brief_dir=f"{root}/briefs", memory=Memory(root=f"{root}/mem", ttl_s=60),
                          caller="caller-a")

    def test_the_second_call_reuses_the_collection_instead_of_collecting(self):
        with tempfile.TemporaryDirectory() as root:
            desk = self._desk(root)
            with mock.patch("desk.tools.collect_all", side_effect=lambda d, h, only=None, quiet_since=None: d.signals.extend(_docket().signals) or ["github"]):
                first = desk.pull_footprint(handle="tyler")
            self.assertNotIn("reused", first)

            again = self._desk(root)
            with mock.patch("desk.tools.collect_all") as collect:
                second = again.pull_footprint(handle="tyler")
            self.assertFalse(collect.called, "a fresh snapshot must not re-run the adapters")
            self.assertIn("reused", second)
            self.assertIn("age_minutes", second["reused"])
            self.assertEqual(second["observations"], 2)

    def test_fresh_true_always_collects(self):
        with tempfile.TemporaryDirectory() as root:
            desk = self._desk(root)
            with mock.patch("desk.tools.collect_all", side_effect=lambda d, h, only=None, quiet_since=None: d.signals.extend(_docket().signals) or ["github"]):
                desk.pull_footprint(handle="tyler")
                again = desk.pull_footprint(handle="tyler", fresh=True)
            self.assertNotIn("reused", again)

    def test_caller_observations_survive_a_reuse(self):
        with tempfile.TemporaryDirectory() as root:
            desk = self._desk(root)
            with mock.patch("desk.tools.collect_all", side_effect=lambda d, h, only=None, quiet_since=None: d.signals.extend(_docket().signals) or ["github"]):
                desk.pull_footprint(handle="tyler")
            desk.record_observation("he liked my story at 2am")
            again = self._desk(root)
            with mock.patch("desk.tools.collect_all"):
                again.pull_footprint(handle="tyler")
                again.record_observation("still nothing")
            kinds = [s.kind for s in again.docket.signals]
            self.assertEqual(kinds.count("manual"), 1)

    def test_prior_cases_are_reported_when_the_case_opens(self):
        with tempfile.TemporaryDirectory() as root:
            desk = self._desk(root)
            desk.open_case("tyler")
            again = self._desk(root)
            opened = again.open_case("tyler")
            self.assertEqual(opened["prior_cases_on_this_subject"], 1)
            self.assertIn("tyler", [c["subject"] for c in again.recall_prior()["prior_cases"]])


if __name__ == "__main__":
    unittest.main()
