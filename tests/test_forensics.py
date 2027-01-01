"""offline tests for stage 3: the correlation layer over timestamps already collected.

no network by construction: forensics makes no calls at all, which is the point. the
fixtures are signals shaped exactly like the ones letterboxd and spotify emit, so a change
in either worker's observed dict shows up here as a failure rather than as a silent zero.
"""

from __future__ import annotations

import datetime as dt
import unittest

from engine import forensics, queue, tasks
from engine.analysis import threat_score
from engine.schemas import Dossier, Signal, SourceAuditEntry, Surface
from engine.workers import forensics as worker


def _letterboxd(target_at: str, other_at: str, film: str = "heat") -> Signal:
    return Signal(
        worker="letterboxd", kind="temporal_cooccurrence",
        observed={"with": "sophia", "window_hours": 6, "pair_count": 1,
                  "pairs": [{"film": film, "delta_hours": 0.5}],
                  "hits": [{"film": film, "target_logged": target_at, "other_logged": other_at}]},
        confidence="confirmed",
    )


def _spotify(*stamps: str) -> Signal:
    return Signal(
        worker="spotify", kind="playlist_telemetry",
        observed={"playlist_id": "p1", "tracks": len(stamps), "late_night_share": 0.2,
                  "sample": [{"track": f"track-{i}", "added_at": stamp}
                             for i, stamp in enumerate(stamps)]},
        confidence="confirmed",
    )


def _dossier(signals) -> Dossier:
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    return Dossier(
        case_id="SB-FORENSIC-1", created_at=now, expires_at=now,
        subject={"seed": "tyler"}, surface=Surface(seed="tyler", resolved=True, handle="tyler"),
        signals=signals,
        source_audit=[SourceAuditEntry(source="pivot", status="live")],
    )


class TestTimeline(unittest.TestCase):
    def test_both_sides_of_a_co_watch_keep_their_subject(self):
        events = forensics.timeline([_letterboxd("2026-12-30T21:00:00+00:00", "2026-12-30T21:30:00+00:00")])
        subjects = sorted(event["subject"] for event in events)
        self.assertEqual(subjects, [forensics.OTHER, forensics.TARGET])
        self.assertTrue(all(event["source"] == "letterboxd" for event in events))

    def test_spotify_saves_are_the_target_on_an_exact_clock(self):
        events = forensics.timeline([_spotify("2026-12-30T23:05:00Z", "2026-12-30T23:40:00Z")])
        self.assertEqual(len(events), 2)
        self.assertEqual({event["subject"] for event in events}, {forensics.TARGET})
        self.assertEqual(events[0]["at"].tzinfo, dt.timezone.utc)

    def test_signals_without_a_clock_are_left_out(self):
        noisy = [
            Signal(worker="spotify", kind="playlist_inventory", observed={"account": "x"}),
            Signal(worker="social_diff", kind="new_follows", observed={"count": 3}),
            Signal(worker="vision", kind="avatar_tags", observed={"tags": ["cat"]}),
        ]
        self.assertEqual(forensics.timeline(noisy), [])

    def test_timeline_is_sorted_across_sources(self):
        events = forensics.timeline([
            _spotify("2026-12-30T23:05:00Z"),
            _letterboxd("2026-12-30T21:00:00+00:00", "2026-12-30T21:30:00+00:00"),
        ])
        self.assertEqual([event["at"] for event in events], sorted(event["at"] for event in events))


class TestWindows(unittest.TestCase):
    def test_two_sources_inside_the_window_is_one_window(self):
        events = forensics.timeline([
            _letterboxd("2026-12-30T21:00:00+00:00", "2026-12-30T21:30:00+00:00"),
            _spotify("2026-12-30T23:05:00Z"),
        ])
        windows = forensics.cross_source_windows(events, window_hours=6)
        self.assertEqual(len(windows), 1)
        self.assertEqual(windows[0]["sources"], ["letterboxd", "spotify"])
        self.assertTrue(windows[0]["both_accounts"])

    def test_a_day_apart_is_not_a_window(self):
        events = forensics.timeline([
            _letterboxd("2026-12-30T09:00:00+00:00", "2026-12-30T09:10:00+00:00"),
            _spotify("2026-12-30T23:05:00Z"),
        ])
        self.assertEqual(forensics.cross_source_windows(events, window_hours=6), [])

    def test_one_source_alone_never_makes_a_window(self):
        events = forensics.timeline([_spotify("2026-12-30T23:05:00Z", "2026-12-30T23:40:00Z")])
        self.assertEqual(forensics.cross_source_windows(events), [])

    def test_a_dense_evening_is_not_reported_forty_times(self):
        events = forensics.timeline([
            _letterboxd("2026-12-30T21:00:00+00:00", "2026-12-30T21:10:00+00:00"),
            _spotify(*[f"2026-12-30T22:{minute:02d}:00Z" for minute in range(5, 45, 5)]),
        ])
        windows = forensics.cross_source_windows(events, window_hours=6)
        self.assertLessEqual(len(windows), 2)


class TestBursts(unittest.TestCase):
    def test_seven_saves_in_half_an_hour_is_a_burst(self):
        events = forensics.timeline([_spotify(*[f"2026-12-30T22:{minute:02d}:00Z"
                                                for minute in range(0, 35, 5)])])
        found = forensics.bursts(events)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["count"], 7)

    def test_three_saves_is_not(self):
        events = forensics.timeline([_spotify("2026-12-30T22:00:00Z", "2026-12-30T22:10:00Z",
                                            "2026-12-30T22:20:00Z")])
        self.assertEqual(forensics.bursts(events), [])


class TestWorker(unittest.TestCase):
    def test_one_clocked_source_is_blocked_not_quiet(self):
        result = worker.collect("SB-FORENSIC-1", {}, _dossier([_spotify("2026-12-30T23:05:00Z")]))
        self.assertEqual(result["signals"], [])
        self.assertEqual(result["audit"][0].status, "blocked")
        self.assertIn("needs two", result["audit"][0].detail)

    def test_two_sources_produce_a_window_and_a_live_audit(self):
        signals = [
            _letterboxd("2026-12-30T21:00:00+00:00", "2026-12-30T21:30:00+00:00"),
            _spotify("2026-12-30T23:05:00Z"),
        ]
        result = worker.collect("SB-FORENSIC-1", {}, _dossier(signals))
        kinds = [signal.kind for signal in result["signals"]]
        self.assertIn("cross_source_window", kinds)
        self.assertEqual(result["audit"][0].status, "live")
        window = next(s for s in result["signals"] if s.kind == "cross_source_window")
        self.assertEqual(window.confidence, "partial")
        self.assertIn("timezone", window.note)

    def test_bursts_become_their_own_signal(self):
        signals = [
            _letterboxd("2026-12-30T21:00:00+00:00", "2026-12-30T21:30:00+00:00"),
            _spotify(*[f"2026-12-30T22:{minute:02d}:00Z" for minute in range(0, 35, 5)]),
        ]
        result = worker.collect("SB-FORENSIC-1", {}, _dossier(signals))
        self.assertIn("saved_track_burst", [signal.kind for signal in result["signals"]])


class TestIndicator(unittest.TestCase):
    def _score(self, signals):
        return threat_score.compute(_dossier(signals))

    def test_two_windows_score_and_one_does_not(self):
        one = Signal(worker="forensics", kind="cross_source_window", confidence="partial",
                     observed={"window_hours": 6, "sources": ["letterboxd", "spotify"],
                               "target_windows": 1, "both_accounts_windows": 0,
                               "windows": [{"start": "2026-12-30T21:00", "end": "2026-12-30T23:30",
                                            "subjects": ["target"], "sources": ["letterboxd", "spotify"],
                                            "detail": ["heat"]}]})
        two = Signal(worker="forensics", kind="cross_source_window", confidence="partial",
                     observed={**one.observed, "target_windows": 3})
        self.assertNotIn("synchronised_activity_window",
                         [i.id for i in self._score([one]).indicators])
        self.assertIn("synchronised_activity_window",
                      [i.id for i in self._score([two]).indicators])

    def test_a_burst_scores_and_carries_its_window(self):
        signal = Signal(worker="forensics", kind="saved_track_burst", confidence="partial",
                        observed={"bursts": [{"start": "2026-12-30T22:00", "end": "2026-12-30T22:35",
                                              "count": 7, "window_minutes": 60}]})
        indicator = next(i for i in self._score([signal]).indicators if i.id == "saved_track_burst")
        self.assertEqual(indicator.weight, threat_score.WEIGHTS["saved_track_burst"])
        self.assertIn("2026-12-30T22:00", " ".join(indicator.evidence))


class TestStaging(unittest.TestCase):
    def test_forensics_runs_after_the_collectors_and_before_resolution(self):
        self.assertEqual(queue.STAGES.index(["forensics"]), len(queue.STAGES) - 2)
        self.assertEqual(queue.STAGES[-1], ["resolve"], "resolution is the only stage after this one")
        self.assertIn("forensics", queue.WORKERS)
        self.assertIn("forensics", tasks.WORKER_MODULES)

    def test_correlation_cannot_run_in_the_same_stage_as_what_it_correlates(self):
        stage_of = {worker_name: index for index, stage in enumerate(queue.STAGES) for worker_name in stage}
        for source in ("letterboxd", "spotify", "pivot", "email_recon"):
            self.assertLess(stage_of[source], stage_of["forensics"])


if __name__ == "__main__":
    unittest.main()
