"""worker_forensics: stage 3. correlation over what the collectors already brought back.

stage 1 asks who is out there and stage 2 asks which accounts know an address. stage 3
asks a different question: when was this person busy, and did two independent platforms
agree about the same evening. nothing here fetches anything, so a case can be re-correlated
later without touching the network again.

what it refuses to do is the important part. a fetch time is not an activity time, so only
signals that carry a real clock enter the timeline. with one clocked source there is
nothing to correlate, and the audit says exactly that instead of reporting a quiet zero.
"""

from __future__ import annotations

from .. import forensics
from ..schemas import Signal, SourceAuditEntry


def collect(case_id: str, params: dict, dossier) -> dict:
    events = forensics.timeline(dossier.signals)
    sources = sorted({event["source"] for event in events})
    window_hours = float(params.get("window_hours") or forensics.WINDOW_HOURS)

    signals: list[Signal] = []
    audit: list[SourceAuditEntry] = []

    if len(sources) < 2:
        audit.append(SourceAuditEntry(
            source="forensics", status="blocked",
            detail=("one clocked source at most ("
                    f"{', '.join(sources) if sources else 'none'}): a cross-source window needs two. "
                    "letterboxd pubDate and spotify added_at are the only clocks in the pipeline, "
                    "so this stage is only as good as those two collectors"),
        ))
        return {"signals": signals, "audit": audit, "events": len(events), "windows": 0}

    windows = forensics.cross_source_windows(events, window_hours=window_hours)
    target_windows = [w for w in windows if forensics.TARGET in w["subjects"]]
    both = [w for w in windows if w["both_accounts"]]

    signals.append(
        Signal(
            worker="forensics", kind="cross_source_window",
            observed={
                "window_hours": window_hours,
                "sources": sources,
                "event_count": len(events),
                "windows": windows[:12],
                "target_windows": len(target_windows),
                "both_accounts_windows": len(both),
                "hour_profile": forensics.hour_profile(events),
            },
            confidence="partial",
            note=("a window is arithmetic, not proof: letterboxd pubDate is diary-log time in "
                  "each user's own timezone, so it carries an offset error of a few hours"),
        )
    )

    bursts = forensics.bursts(events)
    if bursts:
        signals.append(
            Signal(
                worker="forensics", kind="saved_track_burst",
                observed={
                    "bursts": bursts[:6],
                    "threshold": f"{forensics.BURST_MIN_TRACKS} saves inside "
                                 f"{forensics.BURST_WINDOW_MINUTES} minutes",
                    "total_saves": sum(1 for event in events if event["source"] == "spotify"),
                },
                confidence="partial",
                note="a bulk import looks identical to a curation spree; read the tracks before believing it",
            )
        )

    audit.append(SourceAuditEntry(
        source="forensics", status="live",
        detail=(f"{len(events)} clocked events across {len(sources)} sources, "
                f"{len(windows)} windows, {len(both)} with both accounts active"),
    ))
    return {"signals": signals, "audit": audit, "events": len(events), "windows": len(windows)}
