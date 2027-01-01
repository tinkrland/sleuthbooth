"""offline tests. no network, no broker, no postgres: the joins and the score are pure
functions and that is the point of building them that way.
"""

from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from engine import queue
from engine.analysis import baseline, threat_score
from engine.schemas import Dossier, Entity, Signal, SourceAuditEntry, Surface
from engine.store import CaseStore
from engine.workers.letterboxd import co_occurrences
from engine.workers.spotify import account_from_seed, inventory
from engine.workers.social_diff import burner_score

TARGET = [
    {"title": "Heat, 1995 - ★★★★", "watched": "2026-12-30", "rating": "4",
     "published": "Tue, 30 Dec 2026 22:10:00 +0000", "link": "https://letterboxd.com/t/film/heat/"},
    {"title": "Sicario, 2015 - ★★★★", "watched": "2026-12-29", "rating": "4",
     "published": "Mon, 29 Dec 2026 23:40:00 +0000", "link": "https://letterboxd.com/t/film/sicario/"},
    {"title": "The Notebook, 2004 - ★★★", "watched": "2026-12-28", "rating": "3",
     "published": "Sun, 28 Dec 2026 02:12:00 +0000", "link": "https://letterboxd.com/t/film/notebook/"},
]
OTHER = [
    {"title": "The Notebook, 2004 - ★★★★", "watched": "2026-12-28", "rating": "4",
     "published": "Sun, 28 Dec 2026 02:24:00 +0000", "link": "https://letterboxd.com/s/film/notebook/"},
    {"title": "Heat, 1995 - ★★★★", "watched": "2026-12-20", "rating": "4",
     "published": "Sun, 20 Dec 2026 21:00:00 +0000", "link": "https://letterboxd.com/s/film/heat/"},
]


class TestCoOccurrence(unittest.TestCase):
    def test_flags_pair_inside_window(self):
        hits = co_occurrences(TARGET, OTHER, window_hours=6)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["film"], "the notebook")
        self.assertEqual(hits[0]["delta_minutes"], 12)  # the 12-minute watch party
        self.assertEqual(hits[0]["basis"], "pubDate")

    def test_ignores_pair_outside_window(self):
        hits = co_occurrences(TARGET, OTHER, window_hours=0.1)  # 12 minutes is wider than 6
        self.assertEqual(hits, [])

    def test_pair_outside_window_is_not_flagged(self):
        hits = co_occurrences(TARGET, OTHER, window_hours=1)
        self.assertEqual([h["film"] for h in hits], ["the notebook"])  # heat is 10 days apart

    def test_same_day_fallback_when_no_clock(self):
        stripped = [{**e, "published": None} for e in OTHER[:1]]
        hits = co_occurrences(TARGET, stripped, window_hours=6)
        self.assertEqual(len(hits), 1)
        self.assertIn("watchedDate", hits[0]["basis"])


class TestBurnerScore(unittest.TestCase):
    def test_bare_new_account_scores_high(self):
        score, reasons = burner_score({
            "handle": "x7f2k9", "avatar": None, "description": None, "followers": 2,
            "created_at": (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=9)).isoformat(),
        })
        self.assertGreaterEqual(score, 70)
        self.assertIn("no avatar", reasons)

    def test_established_account_scores_low(self):
        score, _ = burner_score({
            "handle": "real.person", "avatar": "https://x/a.jpg", "description": "hello",
            "followers": 800, "created_at": "2019-01-01T00:00:00Z",
        })
        self.assertLess(score, 20)


def _dossier(signals=None, audit=None) -> Dossier:
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    return Dossier(
        case_id="SB-TEST-1",
        created_at=now,
        expires_at=now,
        subject={"seed": "tyler", "candidates": ["sophia"]},
        surface=Surface(seed="tyler", resolved=True, handle="tyler"),
        signals=signals or [],
        source_audit=audit if audit is not None else [SourceAuditEntry(source="letterboxd", status="live")],
    )


class TestThreatScore(unittest.TestCase):
    def test_no_live_source_is_null_not_zero(self):
        score = threat_score.compute(_dossier(audit=[SourceAuditEntry(source="venmo", status="unavailable")]))
        self.assertIsNone(score.value)
        self.assertEqual(score.band, "insufficient")

    def test_unresolved_and_empty_is_null_not_clear(self):
        dossier = _dossier()
        dossier.surface = Surface(seed="ghost", resolved=False)
        score = threat_score.compute(dossier)
        self.assertIsNone(score.value)
        self.assertEqual(score.band, "insufficient")

    def test_clean_live_run_is_zero(self):
        score = threat_score.compute(_dossier())
        self.assertEqual(score.value, 0)
        self.assertEqual(score.band, "clear")

    def test_indicator_needs_evidence(self):
        signal = Signal(worker="letterboxd", kind="temporal_cooccurrence",
                        observed={"with": "sophia", "pair_count": 0, "pairs": [], "window_hours": 6})
        score = threat_score.compute(_dossier(signals=[signal]))
        self.assertEqual(score.value, 0)  # a pair count with no pairs is not evidence

    def test_co_watch_and_burner_aggregate_deterministically(self):
        signals = [
            Signal(worker="letterboxd", kind="temporal_cooccurrence",
                   observed={"with": "sophia", "pair_count": 1, "window_hours": 6,
                             "pairs": [{"film": "the notebook", "delta_hours": 0.2}]}),
            Signal(worker="social_diff", kind="new_follows",
                   observed={"source": "bluesky", "added": ["x7f2k9"],
                             "burner_candidates": [{"handle": "x7f2k9", "reasons": ["no avatar"]}]}),
            Signal(worker="baseline", kind="off_baseline_co_watch",
                   observed={"films": ["the notebook"]}),
        ]
        first = threat_score.compute(_dossier(signals=signals))
        second = threat_score.compute(_dossier(signals=signals))
        self.assertEqual(first.value, second.value)  # deterministic
        self.assertEqual(first.value, 18 + 10 + 15)
        self.assertEqual(first.band, "elevated")
        self.assertEqual({i.id for i in first.indicators},
                         {"co_watch_off_baseline", "co_watch_in_window", "burner_new_follow"})


class TestBaseline(unittest.TestCase):
    def setUp(self):
        self.store = CaseStore()
        self.patch = mock.patch("engine.analysis.baseline.graph", return_value=_FakeGraph())
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def test_first_run_establishes_then_second_run_flags_shift(self):
        dossier = _dossier(signals=[Signal(worker="letterboxd", kind="watch_profile",
                                           observed={"films": ["heat", "sicario"]})])
        first = baseline.evaluate(dossier)
        self.assertEqual([s.kind for s in first], ["baseline_established"])

        dossier.signals.append(Signal(worker="letterboxd", kind="watch_profile",
                                      observed={"films": ["heat", "sicario", "past lives"]}))
        second = baseline.evaluate(dossier)
        self.assertIn("watch_shift", [s.kind for s in second])


class _FakeGraph:
    def __init__(self):
        self.baselines = {}

    def get_baseline(self, key, metric):
        return self.baselines.get((key, metric))

    def put_baseline(self, key, metric, payload):
        self.baselines[(key, metric)] = payload


class TestSpotifyDiscovery(unittest.TestCase):
    """the point of the worker: a public playlist can be missing from the profile,
    because publishing to profile is a separate toggle from visibility."""

    def test_seed_forms_resolve_to_a_user_id(self):
        self.assertEqual(account_from_seed("https://open.spotify.com/user/tyler?si=abc")[0], "tyler")
        self.assertEqual(account_from_seed("spotify:user:tyler")[0], "tyler")
        self.assertEqual(account_from_seed("@tyler")[0], "tyler")  # @-prefixed handle, not an email
        self.assertIsNone(account_from_seed("tyler@example.com")[0])

    def test_public_but_unpublished_playlist_is_flagged(self):
        listed = [{"id": "AAA", "name": "gym", "discovered_via": "profile"}]
        found = [{"id": "BBB", "name": "sad girl hours", "discovered_via": "search:tyler"}]
        merged = {p["id"]: p for p in inventory(listed, found, [])}
        self.assertTrue(merged["AAA"]["listed_on_profile"])
        self.assertFalse(merged["BBB"]["listed_on_profile"])
        self.assertEqual(merged["BBB"]["discovered_via"], "search:tyler")

    def test_playlist_in_both_routes_is_not_double_counted(self):
        listed = [{"id": "AAA", "name": "gym", "discovered_via": "profile"}]
        found = [{"id": "AAA", "name": "gym", "discovered_via": "search:tyler"}]
        merged = inventory(listed, found, [])
        self.assertEqual(len(merged), 1)
        self.assertTrue(merged[0]["listed_on_profile"])

    def test_caller_ids_still_work_but_are_not_required(self):
        merged = inventory([], [], ["CCC"])
        self.assertEqual(merged[0]["id"], "CCC")
        self.assertFalse(merged[0]["listed_on_profile"])
        self.assertEqual(inventory([], [], []), [])

    def test_unlisted_playlist_scores(self):
        signals = [Signal(worker="spotify", kind="unlisted_public_playlist",
                          observed={"count": 1, "playlists": [{"name": "sad girl hours", "id": "BBB",
                                                                "found_via": "search:tyler"}]})]
        score = threat_score.compute(_dossier(signals=signals))
        self.assertEqual(score.value, 14)
        self.assertEqual(score.indicators[0].id, "unlisted_public_playlist")

    def test_collaborators_are_one_indicator_not_five(self):
        signals = [Signal(worker="spotify", kind="playlist_collaborator",
                          observed={"account": "sophia", "playlist": "shared", "tracks_added": 3}),
                   Signal(worker="spotify", kind="playlist_collaborator",
                          observed={"account": "sophia", "playlist": "other", "tracks_added": 1})]
        score = threat_score.compute(_dossier(signals=signals))
        self.assertEqual(score.value, 8)
        self.assertEqual(len(score.indicators), 1)


class TestCaseStoreTTL(unittest.TestCase):
    def test_case_expires_on_its_own(self):
        store = CaseStore(ttl_s=1)
        dossier = _dossier()
        store.save(dossier, ttl_s=1)
        self.assertIsNotNone(store.load(dossier.case_id))
        self.assertLessEqual(store.ttl_remaining(dossier.case_id), 1)
        import time

        time.sleep(1.2)
        self.assertIsNone(store.load(dossier.case_id))

    def test_ttl_cannot_exceed_the_24h_ceiling(self):
        store = CaseStore(ttl_s=999999)
        self.assertEqual(store.ttl, 86400)


class TestInlineChord(unittest.TestCase):
    """the fallback path must produce the same finished dossier a celery chord would."""

    def test_workers_then_synthesis(self):
        from engine.store import store as global_store

        dossier = _dossier(audit=[])
        dossier.progress.workers = {name: "queued" for name in queue.WORKERS}
        global_store().save(dossier)

        def fake_execute(worker, case_id, params):
            if worker == "letterboxd":
                return {"co_watch": 1}
            return {}

        with mock.patch("engine.tasks.execute", side_effect=fake_execute):
            queue.dispatch(dossier.case_id, {"seed": "tyler"}, workers=["letterboxd", "spotify"])
            queue.wait(dossier.case_id, timeout=20)

        final = global_store().load(dossier.case_id)
        self.assertEqual(final.status, "complete")
        self.assertEqual(final.progress.done, 2)
        self.assertIsNotNone(final.score)
        self.assertIn("we investigate your present", final.verdict)


if __name__ == "__main__":
    unittest.main(verbosity=2)
