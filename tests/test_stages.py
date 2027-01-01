"""offline tests for the staged pivot pipeline and the caller-supplied indicators.

same rule as test_pipeline.py: no network, no broker, no postgres. the pivot primitives
are pure functions, the workers take their side effects through patchable seams, and the
score is deterministic, which is what makes any of this arguable.
"""

from __future__ import annotations

import datetime as dt
import os
import pathlib
import re
import unittest
from unittest import mock

from engine import queue
from engine.analysis import threat_score
from engine.analysis.synthesize import EMBEDDING_DIMS, _embedding
from engine.pivot import (PivotQueue, extract_emails, extract_outbound_links, handle_variants,
                          is_aggregator, secondary_handles)
from engine.schemas import Dossier, Entity, Signal, SourceAuditEntry, Surface

REPO = pathlib.Path(__file__).resolve().parent.parent


def _dossier(signals=None, audit=None, entities=None) -> Dossier:
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    return Dossier(
        case_id="SB-STAGE-1",
        created_at=now,
        expires_at=now,
        subject={"seed": "tyler", "candidates": ["sophia"]},
        surface=Surface(seed="tyler", resolved=True, handle="tyler"),
        entities=entities or [],
        signals=signals or [],
        source_audit=audit if audit is not None else [SourceAuditEntry(source="pivot", status="live")],
    )


class TestHandleVariants(unittest.TestCase):
    def test_variants_are_permutations_not_the_base(self):
        variants = handle_variants("tyler")
        self.assertNotIn("tyler", variants)
        self.assertIn("tyler_", variants)
        self.assertIn("nottyler", variants)

    def test_variants_are_deterministic_and_capped(self):
        self.assertEqual(handle_variants("tyler", limit=3), handle_variants("tyler", limit=3))
        self.assertEqual(len(handle_variants("tyler", limit=3)), 3)

    def test_handle_is_normalised(self):
        self.assertIn("tyler_", handle_variants("@TYLER"))

    def test_empty_handle_is_not_a_crash(self):
        self.assertEqual(handle_variants(""), [])


class TestLinkTraversal(unittest.TestCase):
    BIO = (
        '<a href="https://linktr.ee/tyler">links</a> '
        'https://www.instagram.com/tyler_priv/ and https://open.spotify.com/user/tdawg?si=1 '
        'mail me at Tyler.Dawg+osint@gmail.com, not support@linktr.ee or logo@2x.png'
    )

    def test_links_are_extracted_from_html_and_text(self):
        links = extract_outbound_links(self.BIO, base="https://linktr.ee/tyler")
        self.assertTrue(any("instagram.com/tyler_priv" in url for url in links))
        self.assertTrue(any("open.spotify.com/user/tdawg" in url for url in links))

    def test_aggregator_detection(self):
        self.assertTrue(is_aggregator("https://linktr.ee/tyler"))
        self.assertTrue(is_aggregator("https://beacons.ai/tyler"))
        self.assertFalse(is_aggregator("https://github.com/tyler"))

    def test_secondary_handles_become_pivots(self):
        links = extract_outbound_links(self.BIO)
        pivots = secondary_handles(links)
        pairs = {(p["platform"], p["handle"]) for p in pivots}
        self.assertIn(("instagram", "tyler_priv"), pairs)
        self.assertIn(("spotify", "tdawg"), pairs)

    def test_reserved_paths_are_not_people(self):
        pivots = secondary_handles(["https://instagram.com/p/abc123", "https://github.com/about"])
        self.assertEqual(pivots, [])

    def test_email_noise_is_filtered(self):
        emails = extract_emails(self.BIO)
        self.assertIn("tyler.dawg+osint@gmail.com", emails)
        self.assertNotIn("support@linktr.ee", emails)
        self.assertFalse(any(e.endswith(".png") for e in emails))


class TestPivotQueue(unittest.TestCase):
    def test_node_budget_is_hard(self):
        q = PivotQueue(max_depth=2, max_nodes=2)
        for name in ("a", "b", "c", "d"):
            q.push("handle", name)
        popped = [q.pop() for _ in range(4)]
        self.assertEqual(len([p for p in popped if p]), 2)

    def test_depth_ceiling_refuses_push(self):
        q = PivotQueue(max_depth=1, max_nodes=10)
        self.assertTrue(q.push("handle", "a", depth=1))
        self.assertFalse(q.push("handle", "b", depth=2))

    def test_duplicates_are_collapsed_case_insensitively(self):
        q = PivotQueue()
        self.assertTrue(q.push("handle", "Tyler"))
        self.assertFalse(q.push("handle", "tyler"))


class TestPivotWorker(unittest.TestCase):
    """stage 1 end to end with the two binaries and the one fetch faked out."""

    MAIGRET = {
        "handle": "tyler",
        "top_sites": 40,
        "found": [
            {"site": "Instagram", "url": "https://instagram.com/tyler", "confidence": "high",
             "tags": [], "ids": {"email": "tyler.dawg@gmail.com"}},
            {"site": "Linktree", "url": "https://linktr.ee/tyler", "confidence": "high",
             "tags": [], "ids": {}},
        ],
        "error_mentions": 0,
    }
    BIO_HTML = ('<a href="https://instagram.com/tyler_priv">priv</a> '
                'https://open.spotify.com/user/tdawg @gmail.com contact: t.dawg@proton.me')

    def _collect(self, params=None):
        from engine.workers import pivot as worker

        params = params or {"seed": "tyler", "handle": "tyler", "depth": "surface",
                            "max_depth": 1, "max_nodes": 6, "follow_variants": True}
        with mock.patch.object(worker, "run_maigret", return_value=self.MAIGRET), \
             mock.patch.object(worker, "run_sherlock", return_value={"error": "sherlock not installed"}), \
             mock.patch.object(worker, "fetch_bio_text", return_value=(self.BIO_HTML, "")), \
             mock.patch.object(worker, "graph", return_value=mock.MagicMock()):
            return worker.collect("SB-STAGE-1", params, _dossier())

    def test_stage_one_expands_into_secondary_handles(self):
        result = self._collect()
        triples = {(e.kind, e.value, e.source) for e in result["entities"]}
        self.assertIn(("profile", "Instagram:tyler", "maigret"), triples)
        self.assertIn(("profile", "tyler_priv", "instagram"), triples)
        self.assertIn(("handle", "tdawg", "spotify"), triples)

    def test_stage_one_harvests_addresses_from_bios(self):
        result = self._collect()
        self.assertIn("tyler.dawg@gmail.com", result["emails"])
        self.assertIn("t.dawg@proton.me", result["emails"])

    def test_stage_one_reports_its_own_limits(self):
        result = self._collect()
        audit = {entry.source: entry.status for entry in result["audit"]}
        self.assertEqual(audit["sherlock:tyler"], "unavailable")
        self.assertTrue(any(s.kind == "bio_links" for s in result["signals"]))
        bio = next(s for s in result["signals"] if s.kind == "bio_links")
        self.assertEqual(bio.confidence, "partial")

    def test_variants_can_be_switched_off(self):
        result = self._collect({"seed": "tyler", "handle": "tyler", "depth": "standard",
                                "max_depth": 1, "max_nodes": 6, "follow_variants": False})
        signals = [s for s in result["signals"] if s.kind == "username_presence"]
        self.assertNotIn("tyler_", {s.observed["handle"] for s in signals})
        self.assertFalse(any(s.observed.get("variant") for s in signals))

    def test_variants_are_enumerated_when_asked(self):
        result = self._collect({"seed": "tyler", "handle": "tyler", "depth": "standard",
                                "max_depth": 1, "max_nodes": 6, "follow_variants": True})
        handles = {s.observed["handle"] for s in result["signals"] if s.kind == "username_presence"}
        self.assertGreater(len(handles), 1)
        self.assertTrue(any(s.observed.get("variant") for s in result["signals"]
                            if s.kind == "username_presence"))


class TestMaigretParser(unittest.TestCase):
    """pinned to real maigret 0.6.8 output, captured 2027-01-01 in the maritime sandbox."""

    def _report(self):
        import json

        return json.loads((REPO / "tests" / "fixtures" / "maigret_report_torvalds.json").read_text())

    def test_real_report_parses(self):
        from engine.workers.pivot import parse_report

        found = parse_report(self._report())
        self.assertEqual(len(found), 15)
        self.assertTrue(all(hit["url"] for hit in found))

    def test_extracted_ids_survive_the_parse(self):
        from engine.workers.pivot import parse_report

        github = next(hit for hit in parse_report(self._report()) if hit["site"] == "GitHub")
        self.assertEqual(github["confidence"], "high")
        self.assertEqual(github["ids"]["fullname"], "Linus Torvalds")
        self.assertIn("location", github["ids"])

    def test_unclaimed_sites_are_dropped(self):
        from engine.workers.pivot import parse_report

        data = self._report()
        self.assertTrue(parse_report(data))
        data["GitHub"]["status"]["status"] = "Available"
        sites = {hit["site"] for hit in parse_report(data)}
        self.assertNotIn("GitHub", sites)


class TestEmailRecon(unittest.TestCase):
    def test_emails_are_read_off_the_dossier(self):
        from engine.workers.email_recon import emails_for

        dossier = _dossier(entities=[Entity(kind="email", value="a@b.com", source="pivot")])
        self.assertIn("a@b.com", emails_for(dossier, {"seed": "tyler"}))

    def test_dating_registration_is_filed_as_a_signal(self):
        from engine.workers import email_recon as worker

        dossier = _dossier(entities=[Entity(kind="email", value="t@dawg.com", source="pivot")])
        with mock.patch.object(worker, "run_holehe",
                               return_value={"email": "t@dawg.com",
                                             "registered_on": ["hinge", "spotify", "pinterest"]}):
            result = worker.collect("SB-STAGE-1", {"seed": "tyler"}, dossier)

        signal = next(s for s in result["signals"] if s.kind == "email_registration")
        self.assertEqual(signal.observed["sensitive"], ["hinge"])
        self.assertEqual(signal.worker, "email_recon")

    def test_no_address_is_a_reported_gap_not_an_error(self):
        from engine.workers import email_recon as worker

        result = worker.collect("SB-STAGE-1", {"seed": "tyler"}, _dossier())
        self.assertEqual(result["emails_checked"], 0)
        self.assertEqual(result["audit"][0].status, "blocked")


class TestGhuntSession(unittest.TestCase):
    """ghunt 2.x reads a creds blob from <HOME>/.malfrats/ghunt/creds.m. the handoff is
    the operator's own session, so the worker materialises it in a throwaway home."""

    BLOB = "eyJjb29raWVzIjp7IlNJRCI6ImZha2UifX0="

    def _worker(self):
        from engine.workers import email_recon

        return email_recon

    def test_no_session_is_reported_not_faked(self):
        worker = self._worker()
        with mock.patch.dict(os.environ, {}, clear=True), \
             mock.patch.object(worker, "_which", return_value="/usr/bin/ghunt"):
            configured, why = worker.ghunt_status()
        self.assertFalse(configured)
        self.assertIn("GHUNT_CREDS", why)

    def test_blob_lands_where_ghunt_looks(self):
        worker = self._worker()
        with mock.patch.dict(os.environ, {"GHUNT_CREDS_B64": self.BLOB}, clear=True):
            home, source = worker._ghunt_home()
        try:
            creds = pathlib.Path(home, ".malfrats", "ghunt", "creds.m")
            self.assertEqual(creds.read_text(), self.BLOB)
            self.assertEqual(source, "blob")
        finally:
            import shutil

            shutil.rmtree(home, ignore_errors=True)

    def test_creds_file_is_copied_not_moved(self):
        worker = self._worker()
        import tempfile

        with tempfile.NamedTemporaryFile("w", suffix=".m", delete=False) as handle:
            handle.write(self.BLOB)
            source_path = handle.name
        with mock.patch.dict(os.environ, {"GHUNT_CREDS_FILE": source_path}, clear=True):
            home, source = worker._ghunt_home()
        try:
            self.assertEqual(source, "file")
            self.assertEqual(pathlib.Path(home, ".malfrats", "ghunt", "creds.m").read_text(), self.BLOB)
            self.assertTrue(pathlib.Path(source_path).exists())
        finally:
            import shutil

            shutil.rmtree(home, ignore_errors=True)
            pathlib.Path(source_path).unlink(missing_ok=True)

    def test_command_shape_and_parse(self):
        worker = self._worker()
        captured = {}

        class Proc:
            returncode = 0
            stdout = "🙋 Google Account data\nEmail : t@dawg.com\nGaia ID : 107839254325107244382\n"
            stderr = ""

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = kwargs.get("env") or {}
            captured["home"] = pathlib.Path(captured["env"]["HOME"])
            creds = captured["home"] / ".malfrats" / "ghunt" / "creds.m"
            captured["creds_present"] = creds.is_file()
            return Proc()

        with mock.patch.dict(os.environ, {"GHUNT_CREDS_B64": self.BLOB}, clear=True), \
             mock.patch.object(worker, "_which", return_value="/usr/bin/ghunt"), \
             mock.patch.object(worker.subprocess, "run", side_effect=fake_run):
            result = worker.run_ghunt("t@dawg.com")

        self.assertEqual(captured["cmd"][1:3], ["email", "t@dawg.com"])
        self.assertEqual(captured["cmd"][3], "--json")
        self.assertTrue(captured["creds_present"])
        self.assertEqual(result["gaia_id"], "107839254325107244382")
        self.assertTrue(result["found"])
        self.assertFalse(captured["home"].exists(), "the temp home is deleted after the run")

    def test_absent_account_is_a_negative_not_an_error(self):
        worker = self._worker()

        class Proc:
            returncode = 0
            stdout = "[-] The target wasn't found.\n"
            stderr = ""

        with mock.patch.dict(os.environ, {"GHUNT_CREDS_B64": self.BLOB}, clear=True), \
             mock.patch.object(worker, "_which", return_value="/usr/bin/ghunt"), \
             mock.patch.object(worker.subprocess, "run", return_value=Proc()):
            result = worker.run_ghunt("nobody@example.com")

        self.assertFalse(result["found"])
        self.assertNotIn("error", result)

    def test_dead_session_is_reported_with_its_own_line(self):
        worker = self._worker()

        class Proc:
            returncode = 1
            stdout = ""
            stderr = "[-] Seems like the master token is invalid.\n"

        with mock.patch.dict(os.environ, {"GHUNT_CREDS_B64": self.BLOB}, clear=True), \
             mock.patch.object(worker, "_which", return_value="/usr/bin/ghunt"), \
             mock.patch.object(worker.subprocess, "run", return_value=Proc()):
            result = worker.run_ghunt("t@dawg.com")

        self.assertIn("master token is invalid", result["error"])

    def test_google_account_becomes_a_signal(self):
        worker = self._worker()
        dossier = _dossier(entities=[Entity(kind="email", value="t@dawg.com", source="pivot")])

        with mock.patch.dict(os.environ, {"GHUNT_CREDS_B64": self.BLOB}, clear=True), \
             mock.patch.object(worker, "_which", return_value="/usr/bin/ghunt"), \
             mock.patch.object(worker, "run_holehe", return_value={"email": "t@dawg.com", "registered_on": []}), \
             mock.patch.object(worker, "run_ghunt",
                               return_value={"email": "t@dawg.com", "found": True, "gaia_id": "1078",
                                             "containers": ["PROFILE"], "last_profile_edit": "2026/11/02"}):
            result = worker.collect("SB-STAGE-1", {"seed": "tyler"}, dossier)

        kinds = {signal.kind for signal in result["signals"]}
        self.assertIn("google_account_presence", kinds)
        self.assertIn(("google_account", "t@dawg.com"), {(e.kind, e.value) for e in result["entities"]})


class TestCallerSuppliedIndicators(unittest.TestCase):
    def _deep_archive(self, age_days=800, hour=2, media="carousel", mine=False):
        return Signal(worker="caller", kind="deep_archive_engagement",
                      observed={"post_age_days": age_days, "interaction_hour": hour,
                                "media_type": media, "author_is_caller": mine},
                      confidence="partial")

    def test_old_carousel_at_2am_scores(self):
        score = threat_score.compute(_dossier(signals=[self._deep_archive()]))
        self.assertEqual(score.value, 22)
        self.assertEqual(score.indicators[0].id, "deep_archive_dump_lurk")

    def test_recent_post_does_not_score(self):
        score = threat_score.compute(_dossier(signals=[self._deep_archive(age_days=30)]))
        self.assertEqual(score.value, 0)

    def test_own_post_does_not_score(self):
        score = threat_score.compute(_dossier(signals=[self._deep_archive(mine=True)]))
        self.assertEqual(score.value, 0)

    def test_old_post_with_no_late_or_carousel_signal_does_not_score(self):
        score = threat_score.compute(_dossier(signals=[self._deep_archive(hour=14, media="photo")]))
        self.assertEqual(score.value, 0)

    def _asymmetry(self, gap_hours=5.0):
        mine = dt.datetime(2027, 1, 1, 1, 0, tzinfo=dt.timezone.utc)
        theirs = mine + dt.timedelta(hours=gap_hours)
        return Signal(worker="github", kind="activity_asymmetry",
                      observed={"caller_last_message_at": mine.isoformat(),
                                "max_public_activity_at": theirs.isoformat(),
                                "gap_hours": gap_hours},
                      confidence="partial")

    def test_active_after_the_message_scores(self):
        score = threat_score.compute(_dossier(signals=[self._asymmetry()]))
        self.assertEqual(score.value, 18)
        self.assertEqual(score.indicators[0].id, "active_online_ignoring")

    def test_gap_under_three_hours_does_not_score(self):
        score = threat_score.compute(_dossier(signals=[self._asymmetry(gap_hours=1.5)]))
        self.assertEqual(score.value, 0)

    def test_activity_before_the_message_does_not_score(self):
        mine = dt.datetime(2027, 1, 1, 5, 0, tzinfo=dt.timezone.utc)
        signal = Signal(worker="github", kind="activity_asymmetry",
                        observed={"caller_last_message_at": mine.isoformat(),
                                  "max_public_activity_at": "2027-01-01T02:00:00+00:00",
                                  "gap_hours": 3.0})
        self.assertEqual(threat_score.compute(_dossier(signals=[signal])).value, 0)


class TestStealthDatingApp(unittest.TestCase):
    """the composite needs two independent routes. one route is already counted."""

    def _signals(self, with_handle=True):
        signals = [Signal(worker="email_recon", kind="email_registration",
                          observed={"email": "t@dawg.com", "registered_count": 3,
                                    "registered_on": ["hinge", "spotify"], "sensitive": ["hinge"]})]
        if with_handle:
            signals.append(Signal(worker="pivot", kind="username_presence",
                                  observed={"handle": "tyler", "profiles_found": 4,
                                            "sites": ["Hinge", "Github"]}))
        return signals

    def test_two_routes_converging_is_its_own_indicator(self):
        score = threat_score.compute(_dossier(signals=self._signals()))
        ids = {i.id for i in score.indicators}
        self.assertIn("stealth_dating_app_presence", ids)
        self.assertIn("email_linked_dating_app", ids)
        self.assertIn("hidden_alt_account", ids)

    def test_one_route_alone_is_not_corroboration(self):
        score = threat_score.compute(_dossier(signals=self._signals(with_handle=False)))
        self.assertNotIn("stealth_dating_app_presence", {i.id for i in score.indicators})


class TestEmbeddingContract(unittest.TestCase):
    def test_embedding_matches_the_pgvector_column(self):
        dossier = _dossier(entities=[Entity(kind="profile", value="x", source="pivot")],
                           signals=[Signal(worker="pivot", kind="username_presence", observed={})])
        vector = _embedding(dossier)
        self.assertEqual(len(vector), EMBEDDING_DIMS)
        self.assertEqual(vector, _embedding(dossier))
        self.assertTrue(all(0.0 <= value <= 1.0 for value in vector))

    def test_schema_column_agrees_with_the_code(self):
        schema = (REPO / "engine" / "persistence" / "schema.sql").read_text()
        self.assertIn(f"vector({EMBEDDING_DIMS})", schema)


class TestStagedPipeline(unittest.TestCase):
    def test_pivot_runs_before_email_recon(self):
        from engine.store import store as global_store

        dossier = _dossier(audit=[])
        dossier.progress.workers = {name: "queued" for name in queue.WORKERS}
        global_store().save(dossier)

        order: list[str] = []

        def fake_execute(worker, case_id, params):
            order.append(worker)
            return {}

        with mock.patch("engine.tasks.execute", side_effect=fake_execute):
            queue.dispatch(dossier.case_id, {"seed": "tyler"})
            queue.wait(dossier.case_id, timeout=20)

        self.assertEqual(order[0], "pivot")
        self.assertIn("email_recon", order)
        self.assertLess(order.index("pivot"), order.index("email_recon"))

    def test_stage_one_is_alone_in_its_stage(self):
        self.assertEqual(queue.STAGES[0], ["pivot"])
        self.assertEqual(queue.WORKERS[0], "pivot")


class TestTierOneTiming(unittest.TestCase):
    def test_tier1_total_survives_the_dispatch(self):
        from fastapi.testclient import TestClient

        from engine.api import app
        from engine.store import store as global_store

        surface = Surface(seed="tyler", resolved=True, handle="tyler", latency_ms=120, sources=["github"])
        with mock.patch("engine.api.surface_worker.resolve", return_value=surface), \
             mock.patch("engine.api.queue.dispatch", return_value=["pivot"]):
            response = TestClient(app).post("/api/cases/start", json={"seed": "tyler"})

        self.assertEqual(response.status_code, 200)
        case_id = response.json()["case_id"]
        stored = global_store().load(case_id)
        self.assertIn("tier1_total", stored.timings_ms)
        self.assertGreaterEqual(stored.timings_ms["tier1_total"], 0)


class TestDeskCallerTools(unittest.TestCase):
    """the desk's two caller-supplied tools, and the findings they produce."""

    def _desk(self):
        from desk.tools import IntakeDesk
        from recon.signals import Signal

        desk = IntakeDesk(brief_dir=".state/test-briefs")
        desk.open_case("tyler", "liked a 2021 photo at 1:43am")
        desk.docket.add(Signal("github", "tyler", "activity",
                               {"last_seen": "2027-01-01T04:10:00+00:00"}, "https://github.com/tyler",
                               "confirmed"))
        return desk

    def test_old_carousel_like_is_arithmetic_not_a_feeling(self):
        desk = self._desk()
        result = desk.record_engagement(post_created_at="2021-05-04", interacted_at="2027-01-01T01:43:00+00:00",
                                        media_type="carousel")
        self.assertTrue(result["deep_archive"])
        self.assertTrue(result["late_night"])
        self.assertGreater(result["post_age_days"], 365)

    def test_asymmetry_compares_against_collected_activity(self):
        desk = self._desk()
        result = desk.check_asymmetry("2027-01-01T00:30:00+00:00")
        self.assertTrue(result["ignoring"])
        self.assertEqual(result["source"], "github")
        self.assertGreaterEqual(result["gap_hours"], 3)

    def test_asymmetry_needs_collected_activity_first(self):
        from desk.tools import IntakeDesk

        desk = IntakeDesk(brief_dir=".state/test-briefs")
        desk.open_case("tyler")
        self.assertIn("error", desk.check_asymmetry("2027-01-01T00:30:00+00:00"))

    def test_unparseable_timestamps_are_refused_not_guessed(self):
        desk = self._desk()
        self.assertIn("error", desk.record_engagement("sometime in 2021", "late"))
        self.assertIn("error", desk.check_asymmetry("whenever"))

    def test_findings_reach_the_brief(self):
        from brief.analyse import analyse
        from brief.render import render

        desk = self._desk()
        desk.record_engagement("2021-05-04", "2027-01-01T01:43:00+00:00", media_type="carousel")
        desk.check_asymmetry("2027-01-01T00:30:00+00:00")
        findings = analyse(desk.docket)
        headlines = " ".join(f["headline"] for f in findings)
        self.assertIn("day-old post", headlines)
        self.assertIn("unanswered", headlines)
        self.assertIn("caller-supplied", render(desk.docket, findings))


class TestOntologyDocument(unittest.TestCase):
    """the spec and the scorer drifted apart once. this is the test that stops it."""

    def test_weight_table_matches_the_code(self):
        doc = (REPO / "domain-ontology.md").read_text()
        rows = re.findall(r"^\|\s*`([a-z_]+)`\s*\|\s*(\d+)\s*\|", doc, re.MULTILINE)
        documented = {name: int(weight) for name, weight in rows}

        self.assertEqual(documented, dict(threat_score.WEIGHTS))

    def test_every_weighted_indicator_is_named_in_the_doc(self):
        doc = (REPO / "domain-ontology.md").read_text()
        for indicator in threat_score.WEIGHTS:
            self.assertIn(f"`{indicator}`", doc)


class TestEnvTemplate(unittest.TestCase):
    def test_every_variable_the_code_reads_is_documented(self):
        pattern = re.compile(r'os\.environ(?:\.get)?\(["\']([A-Z0-9_]+)')
        read: set[str] = set()
        for path in REPO.rglob("*.py"):
            if ".git" in path.parts:
                continue
            read |= set(pattern.findall(path.read_text(encoding="utf-8", errors="replace")))

        example = (REPO / ".env.example").read_text()
        documented = set(re.findall(r"^#?\s*([A-Z0-9_]+)=", example, re.MULTILINE))

        missing = sorted(read - documented)
        self.assertEqual(missing, [], f"undocumented in .env.example: {missing}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
