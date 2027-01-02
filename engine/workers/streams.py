"""worker_streams: public listening telemetry, which is the third clock stage 3 wanted.

spotify's own api needs a client id, and its friend-activity feed answers the caller's token and
shows the caller's friends, so it cannot read a subject. stats.fm publishes recent streams for
anyone who linked an account there, keylessly, with utc end times. that is the difference between
stage 3 reporting blocked on one clock and actually correlating two.

what it cannot do: a subject with no stats.fm profile has opted out, and that absence is not
evidence. it also says nothing about who else was listening.
"""

from __future__ import annotations

from recon.sources import statsfm

from ..schemas import Signal, SourceAuditEntry


def collect(case_id: str, params: dict, dossier) -> dict:
    handle = params.get("handle") or params["seed"]
    signals: list[Signal] = []
    audit: list[SourceAuditEntry] = []

    try:
        profile = statsfm.lookup(handle)
    except Exception as exc:
        audit.append(SourceAuditEntry(source="statsfm", status="blocked",
                                      detail=f"{handle}: {exc}"[:300]))
        return {"signals": signals, "entities": [], "audit": audit, "streams": 0}

    signals.append(Signal(worker="statsfm", kind="identity", observed=profile,
                          url=profile.get("url"), confidence="confirmed",
                          note="public stats.fm profile, keyless read"))

    try:
        recent = statsfm.streams(handle)
    except Exception as exc:
        audit.append(SourceAuditEntry(source="statsfm", status="blocked",
                                      detail=f"{handle} streams: {exc}"[:300]))
        recent = []

    if recent:
        signals.append(Signal(worker="statsfm", kind="stream_telemetry",
                              observed={"streams": recent, "newest": recent[0]["at"]},
                              url=profile.get("url"), confidence="confirmed",
                              note="stream endTime is utc, so stage 3 can correlate it"))
    else:
        audit.append(SourceAuditEntry(source="statsfm", status="live",
                                      detail=f"{handle}: profile but no public streams"))

    try:
        taste = statsfm.top_artists(handle)
    except Exception:
        taste = []
    if taste:
        signals.append(Signal(worker="statsfm", kind="taste", observed={"top_artists": taste},
                              url=profile.get("url"), confidence="confirmed",
                              note="top artists by stream count, all time"))

    audit.append(SourceAuditEntry(source="statsfm", status="live",
                                 detail=f"{handle}: {len(recent)} streams, {len(taste)} artists"))
    return {"signals": signals, "entities": [], "audit": audit, "streams": len(recent)}
