"""engine-side disambiguation: the caller pins a handle, the server stops guessing.

offline. the store is in-process, the graph is faked, and no adapter is called, because the
question here is not whether collection works. it is whether a pin narrows identity without
touching evidence, and whether the api says so plainly.
"""

from __future__ import annotations

import unittest
from unittest import mock

from engine.analysis import disambiguate, payload
from engine.analysis.synthesize import synthesize
from engine.schemas import Dossier, Entity, Signal
from engine.store import store


class _FakeGraph:
    def get_baseline(self, key, metric):
        return None

    def put_baseline(self, key, metric, payload):
        return None

    def prior_lore(self, key, limit=5):
        return []

    def record_case(self, **kwargs):
        return None


def _dossier(seed: str = "tyler") -> Dossier:
    return Dossier(
        case_id="case-pin-1",
        status="running",
        created_at="2027-01-01T00:00:00+00:00",
        expires_at="2027-01-02T00:00:00+00:00",
        subject={"seed": seed, "seed_type": "username"},
        entities=[
            Entity(kind="handle", value="tyler", source="maigret"),
            Entity(kind="profile", value="github:tyler", source="github"),
            Entity(kind="handle", value="tyler_", source="sherlock"),
            Entity(kind="profile", value="letterboxd:tylerr", source="letterboxd"),
        ],
        signals=[Signal(worker="letterboxd", kind="watch_profile",
                        observed={"films": ["heat"]}, confidence="confirmed")],
    )


class TestCandidates(unittest.TestCase):
    def test_the_seed_comes_first_and_variants_are_listed(self):
        rows = disambiguate.candidates(_dossier())
        self.assertEqual([r["key"] for r in rows], ["tyler", "tyler_", "tylerr"])
        self.assertTrue(rows[0]["is_seed"])
        self.assertIn("github", rows[0]["sources"])

    def test_one_handle_needs_no_decision(self):
        dossier = _dossier()
        dossier.entities = [e for e in dossier.entities if "tyler_" not in e.value and "tylerr" not in e.value]
        self.assertFalse(disambiguate.summary(dossier)["required"])

    def test_summary_asks_until_it_is_answered(self):
        dossier = _dossier()
        self.assertTrue(disambiguate.summary(dossier)["required"])
        disambiguate.apply_pin(dossier, "tyler")
        summary = disambiguate.summary(dossier)
        self.assertFalse(summary["required"])
        self.assertEqual(summary["pinned"]["handle"], "tyler")
        self.assertEqual(sorted(summary["excluded"]), ["tyler_", "tylerr"])

    def test_an_unknown_key_lists_the_real_ones(self):
        result = disambiguate.apply_pin(_dossier(), "nottyler")
        self.assertIn("error", result)
        self.assertIn("tyler_", result["have"])


class TestNarrowing(unittest.TestCase):
    def test_a_pin_drops_other_handles_and_keeps_evidence(self):
        dossier = _dossier()
        disambiguate.apply_pin(dossier, "tyler")
        dropped = disambiguate.narrow(dossier)
        self.assertEqual(dropped, 2)
        self.assertEqual({disambiguate.handle_of(e) for e in dossier.entities}, {"tyler"})
        self.assertEqual(len(dossier.signals), 1, "a pin narrows identity, not evidence")

    def test_no_pin_narrows_nothing(self):
        dossier = _dossier()
        self.assertEqual(disambiguate.narrow(dossier), 0)
        self.assertEqual(len(dossier.entities), 4)


class TestSynthesisSaysItOutLoud(unittest.TestCase):
    def setUp(self):
        store().purge("case-pin-1")
        for target in ("engine.analysis.baseline.graph", "engine.analysis.synthesize.graph"):
            patcher = mock.patch(target, return_value=_FakeGraph())
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_dossier_records_what_the_pin_excluded(self):
        dossier = _dossier()
        disambiguate.apply_pin(dossier, "tyler")
        store().save(dossier)
        result = synthesize("case-pin-1")
        self.assertEqual(result["pinned"]["handle"], "tyler")
        self.assertEqual(result["excluded_entities"], 2)
        self.assertIn("pinned this case to the handle tyler", payload.plain_text(store().load("case-pin-1")))

    def test_an_unpinned_case_is_untouched(self):
        store().save(_dossier())
        result = synthesize("case-pin-1")
        self.assertIsNone(result["pinned"])
        self.assertEqual(result["excluded_entities"], 0)
        self.assertEqual(len(result["entities"]), 4)


class TestApi(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient

        self.client = TestClient(__import__("engine.api", fromlist=["app"]).app)
        store().purge("case-pin-1")
        store().save(_dossier())

    def test_candidates_are_served_over_rest(self):
        body = self.client.get("/api/cases/case-pin-1/candidates").json()
        self.assertTrue(body["required"])
        self.assertEqual([c["key"] for c in body["candidates"]], ["tyler", "tyler_", "tylerr"])

    def test_a_bad_pin_is_refused_with_422(self):
        response = self.client.post("/api/cases/case-pin-1/pin", json={"key": "nobody"})
        self.assertEqual(response.status_code, 422)

    def test_a_good_pin_sticks_and_is_visible_in_the_dossier(self):
        response = self.client.post("/api/cases/case-pin-1/pin", json={"key": "tyler"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["pinned"]["handle"], "tyler")
        dossier = self.client.get("/api/cases/case-pin-1/dossier.json").json()
        self.assertEqual(dossier["pinned"]["handle"], "tyler")
        self.assertEqual(sorted(dossier["excluded"]), ["tyler_", "tylerr"])


if __name__ == "__main__":
    unittest.main()
