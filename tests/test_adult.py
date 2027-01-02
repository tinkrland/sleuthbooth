"""a registered handle on a cam site is an edge, not a clock, and the refusals say dash."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from recon.signals import Docket
from recon.sources import adult

FOUND_PAGE = "<html><title>natgeo's profile</title><body>" + "natgeo " * 200 + "</body></html>"
GONE_PAGE = "<html><body>Sorry, this page does not exist.</body></html>"
WALL_PAGE = "<html><body>Age verification required. Are you over 18?</body></html>"


class Resp:
    def __init__(self, body, status=200):
        self.body, self.status = body, status

    def read(self, _n=None):
        return self.body.encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_urlopen(body, status=200):
    return lambda req, timeout=20: Resp(body, status)


class TestClassification(unittest.TestCase):
    def test_a_page_naming_the_handle_is_a_hit(self):
        self.assertEqual(adult._classify("natgeo", FOUND_PAGE, 200)[0], "found")

    def test_an_explicit_miss_is_absent(self):
        self.assertEqual(adult._classify("natgeo", GONE_PAGE, 200)[0], "absent")

    def test_an_age_gate_is_unknown_not_a_clean_history(self):
        verdict, why = adult._classify("natgeo", WALL_PAGE, 200)
        self.assertEqual(verdict, "unknown")
        self.assertIn("age gate", why)

    def test_a_404_is_absent(self):
        self.assertEqual(adult._classify("natgeo", "", 404)[0], "absent")


class TestProbe(unittest.TestCase):
    def test_every_site_is_answered_and_bucketed(self):
        with mock.patch.object(adult.urllib.request, "urlopen", fake_urlopen(FOUND_PAGE)):
            result = adult.probe("natgeo")
        self.assertEqual(len(result["sites"]), len(adult.SITES))
        self.assertEqual(len(result["found"]), len(adult.SITES))
        self.assertEqual(result["absent"], [])

    def test_one_unreachable_site_does_not_lose_the_others(self):
        calls = {"n": 0}

        def flaky(req, timeout=20):
            calls["n"] += 1
            if calls["n"] == 1:
                raise TimeoutError("slow")
            return Resp(FOUND_PAGE)

        with mock.patch.object(adult.urllib.request, "urlopen", flaky):
            result = adult.probe("natgeo")
        self.assertIn("unknown", result)
        self.assertTrue(result["found"])


class TestCollect(unittest.TestCase):
    def test_a_hit_is_a_graph_signal_naming_the_sites(self):
        docket = Docket("natgeo")
        with mock.patch.object(adult.urllib.request, "urlopen", fake_urlopen(FOUND_PAGE)):
            adult.collect(docket, "@natgeo")
        signal = docket.of("graph")[0]
        self.assertEqual(signal.source, "adult")
        self.assertEqual(signal.confidence, "confirmed")
        self.assertIn("not observable", signal.note)
        self.assertTrue(signal.observed["found"])

    def test_a_clean_sweep_is_partial_and_says_a_miss_is_unverified(self):
        docket = Docket("ghost")
        with mock.patch.object(adult.urllib.request, "urlopen", fake_urlopen(GONE_PAGE)):
            adult.collect(docket, "ghost")
        signal = docket.of("graph")[0]
        self.assertEqual(signal.confidence, "partial")
        self.assertEqual(signal.observed["found"], [])
        self.assertIn("a miss is unverified", signal.note)


class TestScoring(unittest.TestCase):
    """the handle edge and the phone hit are counted, and each says what it cannot prove."""

    def _dossier(self, *signals):
        """the scorer refuses to score without a live collector and a resolved identifier."""
        return SimpleNamespace(subject="natgeo", signals=list(signals),
                               source_audit=[SimpleNamespace(status="live")],
                               entities=[SimpleNamespace(confidence="confirmed")],
                               surface=None, handles={}, meta={})

    def test_an_adult_hit_scores_as_a_handle_edge(self):
        from engine.analysis import threat_score

        signal = SimpleNamespace(source="adult", worker="adult", kind="graph", url="u",
                                 observed={"found": ["chaturbate"], "sites": [
                                     {"site": "chaturbate", "why": "the page names the handle"}]},
                                 confidence="confirmed", collected_at="2027-01-02T00:00:00Z")
        score = threat_score.compute(self._dossier(signal))
        ids = [i.id for i in score.indicators]
        self.assertIn("adult_handle_edge", ids)

    def test_a_phone_hit_on_a_dating_app_scores_and_admits_the_gap(self):
        from engine.analysis import threat_score

        signal = SimpleNamespace(source="ignorant", worker="email_recon", kind="identity", url=None,
                                 observed={"registered_on": ["Hinge", "Spotify"]},
                                 confidence="partial", collected_at="2027-01-02T00:00:00Z")
        score = threat_score.compute(self._dossier(signal))
        found = [i for i in score.indicators if i.id == "phone_linked_dating_app"]
        self.assertEqual(len(found), 1)
        self.assertIn("unobservable", " ".join(found[0].evidence))

    def test_the_number_is_split_into_code_and_subscriber(self):
        from engine.workers import email_recon

        self.assertEqual(email_recon.split_phone("+447700900123"), ("44", "7700900123"))
        self.assertEqual(email_recon.split_phone("+1 (415) 555-0132"), ("1", "4155550132"))

    def test_a_registered_platform_is_parsed_out_of_ignorants_output(self):
        from engine.workers import email_recon

        done = SimpleNamespace(stdout="[+] Instagram\n[+] Hinge\n[-] Tinder\n", returncode=0)
        with mock.patch.object(email_recon, "_which", return_value="/usr/local/bin/ignorant"), \
             mock.patch.object(email_recon.subprocess, "run", return_value=done) as run:
            out = email_recon.run_ignorant("+447700900123")
        self.assertEqual(out["registered_on"], ["Hinge", "Instagram"])
        self.assertIn("unobservable", out["note"])
        self.assertEqual(run.call_args[0][0][1:3], ["44", "7700900123"])

    def test_ignorant_absent_reports_rather_than_guessing(self):
        from engine.workers import email_recon

        with mock.patch.object(email_recon, "_which", return_value=None):
            out = email_recon.run_ignorant("+447700900123")
        self.assertIn("not installed", out["error"])
