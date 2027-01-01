"""disambiguation: one handle, two people, and the caller decides which."""

from __future__ import annotations

import unittest

from recon import identity
from recon.signals import BLOCKED, Docket, Signal


def _two_people() -> Docket:
    docket = Docket("torvalds")
    docket.add(Signal("github", "torvalds", "identity",
                      {"handle": "torvalds", "name": "Linus Torvalds", "location": "Portland, OR",
                       "followers": 200000, "public_repos": 8},
                      "https://github.com/torvalds"))
    docket.add(Signal("steam", "torvalds", "identity",
                      {"handle": "torvalds", "name": "budi", "location": "Indonesia",
                       "privacy": "public", "member_since": "2019-04-02"},
                      "https://steamcommunity.com/id/torvalds"))
    docket.add(Signal("letterboxd", "torvalds", "identity",
                      {"handle": "torvalds", "name": "T", "location": "Jakarta"},
                      "https://letterboxd.com/torvalds"))
    docket.blocked("reddit", "403", "https://reddit.com/user/torvalds")
    return docket


class TestCandidates(unittest.TestCase):
    def test_refusals_are_not_candidates(self):
        keys = [c.key for c in identity.candidates(_two_people())]
        self.assertEqual(keys, ["github:torvalds", "steam:torvalds", "letterboxd:torvalds"])

    def test_a_blocked_signal_never_becomes_a_person(self):
        docket = Docket("x")
        docket.add(Signal("reddit", "x", "identity", {}, None, BLOCKED, "403"))
        self.assertEqual(identity.candidates(docket), [])

    def test_the_label_says_what_separates_them(self):
        label = identity.candidates(_two_people())[1].label()
        self.assertIn("steam", label)
        self.assertIn("indonesia", label.lower())

    def test_disagreement_names_the_fields(self):
        found = identity.disagreement(identity.candidates(_two_people()))
        self.assertEqual(sorted(found), ["location", "name"])

    def test_one_identity_never_needs_a_pin(self):
        docket = Docket("solo")
        docket.add(Signal("github", "solo", "identity", {"handle": "solo", "location": "leeds"},
                          "https://github.com/solo"))
        self.assertFalse(identity.needs_pin(identity.candidates(docket)))

    def test_two_identities_that_agree_do_not_need_a_pin(self):
        docket = Docket("same")
        for source in ("github", "bluesky"):
            docket.add(Signal(source, "same", "identity", {"handle": "same", "location": "leeds"},
                              f"https://{source}.example/same"))
        self.assertFalse(identity.needs_pin(identity.candidates(docket)))

    def test_identities_with_nothing_comparable_do_not_need_a_pin(self):
        docket = Docket("quiet")
        for source in ("github", "steam"):
            docket.add(Signal(source, "quiet", "identity", {"handle": "quiet"},
                              f"https://{source}.example/quiet"))
        self.assertFalse(identity.needs_pin(identity.candidates(docket)))


class TestPin(unittest.TestCase):
    def test_the_pin_is_a_caller_supplied_signal(self):
        docket = _two_people()
        result = identity.apply_pin(docket, "github:torvalds")
        self.assertEqual(result["pinned"], "github:torvalds")
        pin = identity.pinned(docket)
        self.assertEqual(pin["pinned_by"], "caller")
        self.assertEqual(sorted(pin["excluded"]), ["letterboxd:torvalds", "steam:torvalds"])
        filed = [s for s in docket.signals if s.observed.get("pin_kind")]
        self.assertEqual(filed[0].confidence, "partial")
        self.assertIn("caller-supplied", filed[0].note)

    def test_excluded_sources_go_out_of_scope_and_nothing_is_deleted(self):
        docket = _two_people()
        identity.apply_pin(docket, "github:torvalds")
        self.assertFalse(identity.in_scope(docket, "steam"))
        self.assertTrue(identity.in_scope(docket, "github"))
        self.assertTrue(any(s.source == "steam" for s in docket.signals), "excluded is not deleted")

    def test_a_key_that_is_not_a_candidate_is_refused_with_the_options(self):
        docket = _two_people()
        result = identity.apply_pin(docket, "myspace:torvalds")
        self.assertIn("error", result)
        self.assertIn("github:torvalds", result["have"])
        self.assertIsNone(identity.pinned(docket))

    def test_summary_stops_asking_once_pinned(self):
        docket = _two_people()
        self.assertTrue(identity.summary(docket)["required"])
        identity.apply_pin(docket, "github:torvalds")
        summary = identity.summary(docket)
        self.assertFalse(summary["required"])
        self.assertEqual(summary["pinned"]["key"], "github:torvalds")


if __name__ == "__main__":
    unittest.main()
