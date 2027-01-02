"""the docket: who called, whose board, which target.

offline. no collection, no model. the question here is bookkeeping, and the answer has to
survive the thing the engine is designed to forget: after 24 hours the dossier is gone, and the
profile still has to say what it scored and when.
"""

from __future__ import annotations

import tempfile
import unittest
from unittest import mock

import roster.registry as registry_module
from desk.memory import Memory
from desk.tools import IntakeDesk
from engine.schemas import Dossier, Entity, Score, Signal
from engine.store import store
from roster import Registry


def _reg(tmp: str) -> Registry:
    return Registry(f"{tmp}/roster.sqlite3")


class TestClients(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.reg = _reg(self.tmp.name)

    def test_a_client_is_created_once_however_they_ring(self):
        first = self.reg.upsert_client("emma", name="Emma", alias="+44 7700 900123")
        again = self.reg.upsert_client("emma")
        self.assertEqual(first["client_id"], again["client_id"])
        self.assertEqual(again["aliases"], ["+447700900123"])

    def test_an_alias_resolves_to_the_same_docket(self):
        self.reg.upsert_client("emma", alias="+44 7700 900123")
        found = self.reg.who_called("+447700900123")
        self.assertEqual(found["client_id"], "emma")
        self.assertIsNone(self.reg.who_called("+447700900999"))

    def test_a_handle_alias_resolves_too(self):
        self.reg.upsert_client("emma", alias="@EmmaOnTheApps")
        self.assertEqual(self.reg.who_called("emmaontheapps")["client_id"], "emma")

    def test_calls_are_counted_and_timestamped(self):
        self.reg.upsert_client("emma")
        self.reg.touch("emma", subject="joshua", note="rang about the story")
        row = self.reg.touch("emma", subject="aron")
        self.assertEqual(row["calls"], 2)
        self.assertIsNotNone(row["last_seen"])
        self.assertEqual([c["subject"] for c in self.reg.calls("emma")], ["aron", "joshua"])

    def test_the_docket_is_per_client(self):
        self.reg.add_target("emma", "joshua")
        self.assertIsNone(self.reg.docket("someone-else"))
        self.assertEqual(self.reg.targets("someone-else"), [])


class TestDocket(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.reg = _reg(self.tmp.name)
        self.joshua = self.reg.add_target("emma", "joshua", aliases=["josh_92", "github:joshua"])
        self.aron = self.reg.add_target("emma", "aron", aliases=["aron.w"])
        self.reg.add_target("emma", "priya")

    def test_the_same_name_twice_is_the_same_target(self):
        again = self.reg.add_target("emma", "joshua")
        self.assertEqual(again["target_id"], self.joshua["target_id"])
        self.assertEqual(self.reg.docket("emma")["counts"]["total"], 3)

    def test_the_board_groups_by_status(self):
        self.reg.mute(self.aron["target_id"], "over since october")
        board = self.reg.docket("emma")
        # most recently touched first, so the name they just added is where they expect it
        self.assertEqual([t["label"] for t in board["targets"]["active"]], ["priya", "joshua"])
        self.assertEqual([t["label"] for t in board["targets"]["muted"]], ["aron"])
        self.assertEqual(board["counts"], {"active": 2, "muted": 1, "closed": 0, "total": 3})
        self.assertEqual(board["targets"]["muted"][0]["status_note"], "over since october")

    def test_a_target_resolves_by_handle_and_by_prefix(self):
        self.assertEqual(self.reg.target("emma", "josh_92")["label"], "joshua")
        self.assertEqual(self.reg.target("emma", "github:joshua")["label"], "joshua")
        self.assertEqual(self.reg.target("emma", "josh")["label"], "joshua")
        self.assertIsNone(self.reg.target("emma", "nobody"))

    def test_a_bad_status_is_refused(self):
        with self.assertRaises(ValueError):
            self.reg.set_status(self.joshua["target_id"], "ghosted")

    def test_muting_is_not_deletion(self):
        self.reg.link_case(self.joshua["target_id"], "SB-1", seed="joshua", score=41, band="elevated")
        self.reg.note(self.joshua["target_id"], "liked a 2021 photo at 1:43am")
        muted = self.reg.mute(self.joshua["target_id"], "he moved on")
        profile = self.reg.profile(muted["target_id"])
        self.assertEqual(muted["status"], "muted")
        self.assertEqual(len(profile["cases"]), 1)
        self.assertEqual(len(profile["notes"]), 1)
        self.assertEqual([s["status"] for s in profile["status_history"]], ["active", "muted"])

    def test_unmuting_costs_nothing_and_keeps_the_history(self):
        self.reg.mute(self.aron["target_id"], "over")
        back = self.reg.unmute(self.aron["target_id"], "he is back")
        self.assertEqual(back["status"], "active")
        profile = self.reg.profile(back["target_id"])
        self.assertEqual([s["status"] for s in profile["status_history"]], ["active", "muted", "active"])


class TestProfile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.reg = _reg(self.tmp.name)
        self.target = self.reg.add_target("emma", "joshua")

    def test_the_seed_joins_the_aliases_so_the_next_call_finds_him(self):
        self.reg.link_case(self.target["target_id"], "SB-1", seed="josh_92", score=41, band="elevated")
        self.assertEqual(self.reg.target("emma", "josh_92")["label"], "joshua")

    def test_the_verdict_survives_the_dossier(self):
        self.reg.link_case(self.target["target_id"], "SB-1", seed="joshua", score=41, band="elevated",
                           status="complete", signals=12, sources=["github", "bluesky"])
        profile = self.reg.profile(self.target["target_id"])
        self.assertTrue(profile["dossier_expired"])
        self.assertIsNone(profile["live"])
        case = profile["cases"][0]
        self.assertEqual((case["score"], case["band"], case["signals"]), (41, "elevated", 12))
        self.assertIn("dossier expired", profile["summary"])

    def test_a_live_case_is_folded_in_without_being_stored(self):
        self.reg.link_case(self.target["target_id"], "SB-1", seed="joshua")
        profile = self.reg.attach_live(self.reg.profile(self.target["target_id"]),
                                      _dossier(case_id="SB-1", score=57, band="high"))
        self.assertFalse(profile["dossier_expired"])
        self.assertEqual(profile["live"]["score"], 57)
        self.assertIn("live case SB-1", profile["summary"])
        # and nothing about the evidence was written down
        self.assertIsNone(self.reg.profile(self.target["target_id"])["live"])

    def test_a_second_case_does_not_overwrite_the_first(self):
        self.reg.link_case(self.target["target_id"], "SB-1", seed="joshua", score=41, band="elevated")
        self.reg.link_case(self.target["target_id"], "SB-2", seed="joshua", score=12, band="clear")
        profile = self.reg.profile(self.target["target_id"])
        self.assertEqual([c["case_id"] for c in profile["cases"]], ["SB-2", "SB-1"])
        self.assertEqual(profile["target"]["checks"], 2)
        self.assertEqual(profile["target"]["last_score"], 12)

    def test_a_case_can_only_be_filed_on_a_real_target(self):
        with self.assertRaises(KeyError):
            self.reg.link_case("tgt_nobody", "SB-1")

    def test_the_file_persists_across_instances(self):
        self.reg.note(self.target["target_id"], "he called her babe in a comment")
        reopened = _reg(self.tmp.name)
        self.assertEqual(len(reopened.profile(self.target["target_id"])["notes"]), 1)


class TestEngineHook(unittest.TestCase):
    """the two places the engine touches the docket: filing a case, and finishing one."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.previous = registry_module._REGISTRY
        self.reg = _reg(self.tmp.name)
        registry_module._REGISTRY = self.reg
        self.addCleanup(self._restore)
        store().purge("SB-desk-1")

        for target in ("engine.analysis.baseline.graph", "engine.analysis.synthesize.graph"):
            patcher = mock.patch(target, return_value=_FakeGraph())
            patcher.start()
            self.addCleanup(patcher.stop)

    def _restore(self):
        registry_module._REGISTRY = self.previous

    def test_synthesis_carries_the_verdict_onto_the_docket(self):
        from engine.analysis.synthesize import synthesize

        target = self.reg.add_target("emma", "joshua")
        self.reg.link_case(target["target_id"], "SB-desk-1", seed="tyler")
        store().save(_dossier(case_id="SB-desk-1"))

        synthesize("SB-desk-1")

        profile = self.reg.profile(target["target_id"])
        case = profile["cases"][0]
        self.assertEqual(case["status"], "complete")
        self.assertEqual(case["band"], "insufficient")  # what this dossier actually scores
        self.assertGreater(case["signals"], 0)

    def test_an_unclaimed_case_creates_no_docket(self):
        from engine.analysis.synthesize import synthesize

        store().save(_dossier(case_id="SB-desk-1"))
        synthesize("SB-desk-1")
        self.assertEqual(self.reg.targets("emma"), [])
        self.assertEqual(self.reg.targets_for_case("SB-desk-1"), [])

    def test_the_hook_does_nothing_when_nobody_has_a_docket(self):
        from engine.analysis.synthesize import synthesize

        registry_module._REGISTRY = None
        with mock.patch.object(registry_module, "DEFAULT_DB", f"{self.tmp.name}/absent.sqlite3"):
            store().save(_dossier(case_id="SB-desk-1"))
            synthesize("SB-desk-1")  # must not create a roster file as a side effect
        self.assertFalse((__import__("pathlib").Path(self.tmp.name) / "absent.sqlite3").exists())


class TestDeskTools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.desk = IntakeDesk(brief_dir=f"{self.tmp.name}/briefs",
                               memory=Memory(root=f"{self.tmp.name}/mem", ttl_s=60),
                               caller="emma", roster=_reg(self.tmp.name))

    def test_the_board_opens_empty_and_then_holds_names(self):
        empty = self.desk.open_docket()
        self.assertEqual(empty["counts"]["total"], 0)
        self.desk.add_target("joshua", handles=["josh_92"], why="the one from hinge")
        board = self.desk.open_docket()
        self.assertEqual([t["target"] for t in board["active"]], ["joshua"])
        self.assertEqual(board["calls_before"], 1)

    def test_muting_says_what_it_did_not_do(self):
        self.desk.add_target("aron")
        self.desk.add_target("joshua")
        muted = self.desk.mute_target("aron", "over since october")
        self.assertEqual(muted["status"], "muted")
        self.assertIn("the file stays", muted["note"])
        board = self.desk.open_docket()
        self.assertEqual([t["target"] for t in board["active"]], ["joshua"])
        self.assertEqual([t["target"] for t in board["muted"]], ["aron"])
        self.assertEqual(self.desk.unmute_target("aron")["status"], "active")

    def test_muting_a_name_that_is_not_on_the_docket_is_refused_politely(self):
        self.desk.add_target("joshua")
        refused = self.desk.mute_target("nobody")
        self.assertIn("error", refused)
        self.assertEqual(refused["on_the_docket"], ["joshua"])

    def test_a_profile_reports_the_verdict_and_admits_the_evidence_is_gone(self):
        target = self.desk.add_target("joshua")["target_id"]
        self.desk.roster.link_case(target, "SB-1", seed="joshua", score=41, band="elevated")
        self.desk.roster.note(target, "he liked a 2021 photo at 1:43am")
        profile = self.desk.target_profile("joshua")
        self.assertEqual(profile["cases"][0]["score"], 41)
        self.assertEqual(profile["notes"][0]["body"], "he liked a 2021 photo at 1:43am")
        self.assertIn("evidence does not", profile["note"])

    def test_opening_a_case_reports_the_docket_without_creating_one(self):
        self.desk.add_target("joshua", handles=["joshua"])
        opened = self.desk.open_case("joshua")
        self.assertEqual(opened["docket"]["target"]["target"], "joshua")
        self.assertEqual(opened["docket"]["calls_before"], 0, "the first call about him is this one")
        self.assertEqual(self.desk.roster.client("emma")["calls"], 1)

    def test_a_first_time_caller_gets_no_client_file(self):
        fresh = IntakeDesk(brief_dir=f"{self.tmp.name}/briefs",
                           memory=Memory(root=f"{self.tmp.name}/mem", ttl_s=60),
                           caller="stranger", roster=_reg(self.tmp.name))
        self.assertNotIn("docket", fresh.open_case("joshua"))
        self.assertIsNone(fresh.roster.client("stranger"))

    def test_recall_prior_reports_both_memories(self):
        self.desk.add_target("joshua")
        self.desk.add_target("aron")
        self.desk.mute_target("aron", "over")
        prior = self.desk.recall_prior()
        self.assertEqual(prior["docket"]["active"], ["joshua"])
        self.assertEqual(prior["docket"]["muted"], ["aron"])


class TestApi(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient

        self.client = TestClient(__import__("engine.api", fromlist=["app"]).app)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.previous = registry_module._REGISTRY
        registry_module._REGISTRY = _reg(self.tmp.name)
        self.addCleanup(self._restore)
        store().purge("SB-api-1")

    def _restore(self):
        registry_module._REGISTRY = self.previous

    def test_the_front_desk_can_be_run_over_rest(self):
        created = self.client.post("/api/desk/clients",
                                   json={"client_id": "emma", "name": "Emma", "alias": "+447700900123"})
        self.assertEqual(created.status_code, 200)
        self.assertEqual(self.client.get("/api/desk/who", params={"alias": "+447700900123"})
                         .json()["client_id"], "emma")

        added = self.client.post("/api/desk/clients/emma/targets",
                                 json={"label": "joshua", "aliases": ["josh_92"]})
        self.assertEqual(added.status_code, 200)
        self.client.post("/api/desk/clients/emma/targets", json={"label": "aron"})

        muted = self.client.patch(f"/api/desk/targets/{added.json()['target_id']}",
                                  json={"status": "muted", "why": "over since october"})
        self.assertEqual(muted.json()["status"], "muted")

        board = self.client.get("/api/desk/clients/emma/docket").json()
        self.assertEqual(board["counts"]["muted"], 1)
        self.assertEqual([t["label"] for t in board["targets"]["active"]], ["aron"])

    def test_an_unknown_client_is_a_404_not_an_empty_docket(self):
        self.assertEqual(self.client.get("/api/desk/clients/nobody/docket").status_code, 404)
        self.assertEqual(self.client.get("/api/desk/who", params={"alias": "+440000"}).status_code, 404)

    def test_a_bad_status_is_refused_with_422(self):
        target = self.client.post("/api/desk/clients/emma/targets", json={"label": "joshua"}).json()
        bad = self.client.patch(f"/api/desk/targets/{target['target_id']}", json={"status": "ghosted"})
        self.assertEqual(bad.status_code, 422)

    def test_filing_a_live_case_reads_the_verdict_off_the_case(self):
        target = self.client.post("/api/desk/clients/emma/targets", json={"label": "tyler"}).json()
        store().save(_dossier(case_id="SB-api-1", score=57, band="high"))
        filed = self.client.post(f"/api/desk/targets/{target['target_id']}/cases",
                                 json={"case_id": "SB-api-1"})
        self.assertEqual(filed.status_code, 200)
        case = filed.json()["cases"][0]
        self.assertEqual((case["score"], case["band"]), (57, "high"))
        self.assertFalse(filed.json()["dossier_expired"], "the case is still inside its ttl")

    def test_filing_an_expired_case_is_a_404(self):
        target = self.client.post("/api/desk/clients/emma/targets", json={"label": "tyler"}).json()
        response = self.client.post(f"/api/desk/targets/{target['target_id']}/cases",
                                    json={"case_id": "SB-gone"})
        self.assertEqual(response.status_code, 404)

    def test_a_case_that_names_a_client_and_target_lands_on_the_docket(self):
        from engine.schemas import Surface

        with mock.patch("engine.api.surface_worker.resolve",
                        return_value=Surface(seed="joshua", resolved=True, handle="joshua")), \
             mock.patch("engine.api.queue.dispatch", return_value=["pivot"]):
            started = self.client.post("/api/cases/start",
                                       json={"seed": "joshua", "client_id": "emma", "target": "joshua"})
        self.assertEqual(started.status_code, 200)
        filed = started.json()["filed"]
        self.assertEqual((filed["client_id"], filed["label"]), ("emma", "joshua"))
        self.assertEqual(filed["status"], "active")

        board = self.client.get("/api/desk/clients/emma/docket").json()
        self.assertEqual([t["label"] for t in board["targets"]["active"]], ["joshua"])
        profile = self.client.get(f"/api/desk/targets/{filed['target_id']}").json()
        self.assertEqual(profile["cases"][0]["case_id"], started.json()["case_id"])
        self.assertIsNone(profile["cases"][0]["score"], "the verdict arrives when synthesis runs")

    def test_a_case_with_no_docket_named_files_nowhere(self):
        from engine.schemas import Surface

        with mock.patch("engine.api.surface_worker.resolve",
                        return_value=Surface(seed="tyler", resolved=True, handle="tyler")), \
             mock.patch("engine.api.queue.dispatch", return_value=["pivot"]):
            started = self.client.post("/api/cases/start", json={"seed": "tyler"})
        self.assertIsNone(started.json()["filed"])
        self.assertEqual(self.client.get("/api/desk/clients").json()["clients"], [])

    def test_a_note_is_the_callers_words_and_is_labelled_as_such(self):
        target = self.client.post("/api/desk/clients/emma/targets", json={"label": "joshua"}).json()
        self.client.post(f"/api/desk/targets/{target['target_id']}/notes",
                         json={"body": "he called her babe in a comment", "kind": "observation"})
        profile = self.client.get(f"/api/desk/targets/{target['target_id']}").json()
        self.assertEqual(profile["notes"][0]["confidence"], "caller-supplied")


# ---- fixtures ----------------------------------------------------------------
class _FakeGraph:
    def get_baseline(self, key, metric):
        return None

    def put_baseline(self, key, metric, payload):
        return None

    def prior_lore(self, key, limit=5):
        return []

    def record_case(self, **kwargs):
        return None


class _Score:
    def __init__(self, value, band):
        self.value = value
        self.band = band


class _DossierView:
    """the fields attach_live reads. enough to prove nothing else is stored."""

    def __init__(self, case_id: str, score: int | None, band: str):
        self.case_id = case_id
        self.status = "complete"
        self.score = _Score(score, band)
        self.created_at = "2027-01-01T00:00:00+00:00"
        self.expires_at = "2027-01-02T00:00:00+00:00"
        self.signals = [1, 2, 3]


def _dossier(case_id: str = "SB-1", score: int | None = None, band: str | None = None) -> Dossier:
    dossier = Dossier(
        case_id=case_id,
        status="running",
        created_at="2027-01-01T00:00:00+00:00",
        expires_at="2027-01-02T00:00:00+00:00",
        subject={"seed": "tyler", "seed_type": "username"},
        entities=[Entity(kind="handle", value="tyler", source="maigret"),
                  Entity(kind="profile", value="github:tyler", source="github")],
        signals=[Signal(worker="github", kind="identity", observed={"handle": "tyler"},
                        url="https://github.com/tyler")],
    )
    if score is not None:
        dossier.score = Score(value=score, band=band or "clear", confidence="confirmed",
                              rationale="fixture")
    return dossier


if __name__ == "__main__":
    unittest.main()
