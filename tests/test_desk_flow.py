"""the desk flow end to end: collect, disambiguate, pin, file evidence, write the report.

no network. the adapters are stubbed with a docket that contains the exact situation the first
live test produced: one handle, two people, and a caller who has to say which one they mean.
"""

from __future__ import annotations

import pathlib
import tempfile
import unittest
from unittest import mock

from desk.memory import Memory
from desk.tools import IntakeDesk
from recon.signals import Signal


def _collect(docket, handle, only=None, quiet_since=None):  # noqa: ARG001 - signature mirror
    """stands in for registry.collect_all, so it must accept whatever the desk passes it."""
    docket.add(Signal("github", handle, "identity",
                      {"handle": handle, "name": "Tyler A", "location": "Leeds", "followers": 120},
                      f"https://github.com/{handle}"))
    docket.add(Signal("steam", handle, "identity",
                      {"handle": handle, "name": "tyler_b", "location": "Jakarta"},
                      f"https://steamcommunity.com/id/{handle}"))
    docket.add(Signal("github", handle, "activity", {"n": 9, "late_night_share": 0.44},
                      f"https://github.com/{handle}"))
    docket.add(Signal("steam", handle, "activity", {"n": 4, "late_night_share": 0.1},
                      f"https://steamcommunity.com/id/{handle}"))
    return ["github", "steam"]


class TestDisambiguationFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.desk = IntakeDesk(brief_dir=f"{self.tmp.name}/briefs",
                               memory=Memory(root=f"{self.tmp.name}/mem", ttl_s=60),
                               caller="caller-a")
        self.patch = mock.patch("desk.tools.collect_all", side_effect=_collect)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_collection_asks_before_it_reads_behaviour(self):
        self.desk.open_case("tyler")
        result = self.desk.pull_footprint()
        self.assertTrue(result["disambiguation"]["required"])
        self.assertIn("location", result["disambiguation"]["disagreement"])
        self.assertEqual([c["key"] for c in result["disambiguation"]["candidates"]],
                         ["github:tyler", "steam:tyler"])
        self.assertIn("ask which identity", result["disambiguation"]["note"])

    def test_pinning_puts_the_other_identity_out_of_scope(self):
        self.desk.open_case("tyler")
        self.desk.pull_footprint()
        pinned = self.desk.pin_subject("github:tyler")
        self.assertEqual(pinned["excluded"], ["steam:tyler"])

        refused = self.desk.read_activity("steam")
        self.assertIn("excluded", refused["error"])
        self.assertEqual(refused["pinned"], "github:tyler")
        self.assertEqual(self.desk.read_activity("github")["source"], "github")

    def test_a_bad_key_does_not_pin_anything(self):
        self.desk.open_case("tyler")
        self.desk.pull_footprint()
        self.assertIn("error", self.desk.pin_subject("github:someone-else"))
        self.assertFalse(self.desk.list_candidates()["pinned"])

    def test_the_report_says_what_was_pinned_and_what_was_excluded(self):
        self.desk.open_case("tyler")
        self.desk.pull_footprint()
        self.desk.pin_subject("github:tyler")
        written = self.desk.file_briefing()["written"]
        text = pathlib.Path(written).read_text()
        self.assertIn("subject pinned", text)
        self.assertIn("steam:tyler", text)
        self.assertIn("excluded identities", text)


class TestEvidenceFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.desk = IntakeDesk(brief_dir=f"{self.tmp.name}/briefs",
                               memory=Memory(root=f"{self.tmp.name}/mem", ttl_s=60),
                               caller="caller-a")

    def test_a_description_is_filed_and_extracted(self):
        self.desk.open_case("tyler")
        filed = self.desk.add_evidence(
            "she posted a story at 1:43am on 2021-06-14, @sophia_02, https://instagram.com/p/abc123")
        self.assertTrue(filed["filed"])
        self.assertEqual(filed["handles"], ["sophia_02"])
        self.assertEqual(filed["dates"], ["2021-06-14"])
        self.assertIn("instagram", filed["platforms"])
        self.assertEqual(filed["confidence"], "partial")
        self.assertIn("caller-supplied", filed["note"])

    def test_caller_material_appears_in_the_report_as_unverified(self):
        self.desk.open_case("tyler")
        self.desk.add_evidence("he venmo'd her at 2:14am, screenshot in the group chat")
        written = self.desk.file_briefing()["written"]
        text = pathlib.Path(written).read_text()
        self.assertIn("caller-supplied, not verified by the desk", text)
        self.assertIn("2:14am", text)

    def test_evidence_without_a_case_is_refused(self):
        self.assertIn("error", self.desk.add_evidence("something i saw"))


class TestToolSurface(unittest.TestCase):
    def test_the_new_tools_are_declared_and_dispatchable(self):
        from desk.tools import TOOL_SPECS

        names = {spec["function"]["name"] for spec in TOOL_SPECS}
        for tool in ("list_candidates", "pin_subject", "add_evidence", "recall_prior"):
            self.assertIn(tool, names)
        desk = IntakeDesk(brief_dir="/tmp/briefs")
        self.assertIn("error", desk.dispatch("pin_subject", {"key": "github:x"}))


if __name__ == "__main__":
    unittest.main()
