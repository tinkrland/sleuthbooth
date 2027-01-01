"""offline tests for the capability matrix and the skeletons behind it.

the matrix is the honest part of this repo, so the tests here are about drift: a skeleton
whose status disagrees with the matrix, a source that is registered as an adapter and a
skeleton at once, or a status table that quietly loses a source. a receptionist that bluffs
about its tools is worse than no receptionist, and this is where that is enforced.
"""

from __future__ import annotations

import unittest

from recon.sources import CAPABILITY, SKELETONS, status_table
from recon.sources._skeleton import Skeleton, SourceUnavailable
from recon.sources.registry import ADAPTERS


class TestMatrix(unittest.TestCase):
    def test_every_source_in_the_matrix_reaches_the_status_table(self):
        table = status_table()
        self.assertTrue(set(CAPABILITY).issubset(table))
        self.assertTrue(set(SKELETONS).issubset(table))

    def test_every_skeleton_agrees_with_the_matrix(self):
        for name, module in SKELETONS.items():
            with self.subTest(source=name):
                status, gives, why = CAPABILITY[name]
                self.assertEqual(module.STATUS, status)
                self.assertEqual(module.WHY, why)

    def test_nothing_is_an_adapter_and_a_skeleton_at_once(self):
        self.assertEqual(set(ADAPTERS) & set(SKELETONS), set())

    def test_no_skeleton_claims_to_be_live(self):
        for name, module in SKELETONS.items():
            with self.subTest(source=name):
                self.assertIn(module.STATUS, ("blocked", "needs-key", "unavailable"))
                self.assertNotEqual(module.status()[0], "live")

    def test_the_table_marks_what_is_actually_implemented(self):
        table = status_table()
        self.assertTrue(table["github"]["implemented"])
        self.assertTrue(table["github"]["reachable"])
        self.assertFalse(table["venmo"]["implemented"])
        self.assertFalse(table["venmo"]["reachable"])
        self.assertTrue(table["ghunt"]["implemented"], "ghunt is a real adapter, just dormant")

    def test_every_status_has_a_reason(self):
        for name, entry in status_table().items():
            with self.subTest(source=name):
                if entry["status"] != "live":
                    self.assertTrue(entry["why"], f"{name} is {entry['status']} with no reason given")


class TestSkeleton(unittest.TestCase):
    def _skeleton(self):
        return Skeleton("venmo", ("ledger",), "unavailable", "no public api")

    def test_collect_records_the_refusal_and_returns_nothing(self):
        class Docket:
            def __init__(self):
                self.calls = []

            def blocked(self, source, why):
                self.calls.append((source, why))

        docket = Docket()
        self.assertIsNone(self._skeleton().collect(docket, "tyler"))
        self.assertEqual(docket.calls, [("venmo", "no public api")])

    def test_lookup_raises_instead_of_returning_an_empty_ledger(self):
        with self.assertRaises(SourceUnavailable) as caught:
            self._skeleton().lookup("tyler")
        self.assertIn("venmo", str(caught.exception))
        self.assertIn("no public api", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
