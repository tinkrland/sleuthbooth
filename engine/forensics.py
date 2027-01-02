"""stage 3 primitives: one timeline out of many sources, then the windows that matter.

the whole stage is arithmetic over timestamps other workers already collected. no new
network calls, no model: if two independent sources were both busy inside the same six
hours, that is a fact about the evening, and it is the only thing this file claims.

the precision is honest. letterboxd's rss pubDate is diary-log time in each user's own
timezone, so it carries an offset error of a few hours; spotify's added_at is exact utc.
a window tighter than six hours would be inventing precision that one of the two sources
does not have, so six is the floor rather than a default to tune.
"""

from __future__ import annotations

import datetime as dt

WINDOW_HOURS = 6.0
BURST_WINDOW_MINUTES = 60
BURST_MIN_TRACKS = 6

TARGET = "target"
OTHER = "other"

# which signal kinds carry a real clock. everything else is a snapshot with no time in it,
# and pretending a fetch time is an activity time would poison the timeline.
CLOCKED = {
    "temporal_cooccurrence": "letterboxd",
    "playlist_telemetry": "spotify",
    "stream_telemetry": "statsfm",
    "listening": "discord",
}


def parse_ts(value) -> dt.datetime | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def _field(obj, name, default=None):
    """pydantic models and plain dicts both turn up here; ask once, in one place."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _event(source: str, subject: str, at: dt.datetime, kind: str, detail: str | None) -> dict:
    return {
        "source": source,
        "subject": subject,
        "at": at.astimezone(dt.timezone.utc),
        "kind": kind,
        "detail": detail,
    }


def timeline(signals) -> list[dict]:
    """every timestamp the dossier already holds, in one utc-sorted list.

    letterboxd contributes both sides of a co-watch hit, tagged by subject, because the
    interesting question in stage 3 is not "was this film watched twice" (stage 2's
    co-watch rule already asks that) but "was the same person busy on two platforms in
    one evening", and that needs the subjects kept apart.
    """
    events: list[dict] = []
    for signal in signals or []:
        kind = _field(signal, "kind")
        source = CLOCKED.get(kind)
        if not source:
            continue
        observed = _field(signal, "observed") or {}
        if kind == "temporal_cooccurrence":
            for hit in observed.get("hits") or []:
                film = hit.get("film")
                mine = parse_ts(hit.get("target_logged"))
                theirs = parse_ts(hit.get("other_logged"))
                if mine:
                    events.append(_event(source, TARGET, mine, kind, film))
                if theirs:
                    events.append(_event(source, OTHER, theirs, kind, film))
        elif kind == "stream_telemetry":
            for stream in observed.get("streams") or []:
                at = parse_ts(stream.get("at"))
                if at:
                    events.append(_event(source, TARGET, at, kind, stream.get("track")))
        elif kind == "listening":
            at = parse_ts(observed.get("started_at"))
            if at:
                events.append(_event(source, TARGET, at, kind, observed.get("track")))
        elif kind == "playlist_telemetry":
            for item in observed.get("sample") or []:
                at = parse_ts(item.get("added_at"))
                if at:
                    events.append(_event(source, TARGET, at, kind, item.get("track")))
    return sorted(events, key=lambda e: e["at"])


def cross_source_windows(events: list[dict], window_hours: float = WINDOW_HOURS,
                         min_sources: int = 2) -> list[dict]:
    """windows where at least min_sources independent sources both have activity.

    anchored on each event, grown to the window, and deduplicated on (sources, subjects,
    hour) so one busy evening is one finding rather than one per event. the anchor moves
    past a window once it is kept, which is what stops a dense hour from producing forty
    overlapping copies of itself.
    """
    ordered = sorted(events, key=lambda e: e["at"])
    span = dt.timedelta(hours=window_hours)
    windows: list[dict] = []
    seen: set[tuple] = set()
    index = 0
    while index < len(ordered):
        anchor = ordered[index]["at"]
        inside = [e for e in ordered[index:] if e["at"] - anchor <= span]
        sources = sorted({e["source"] for e in inside})
        if len(sources) < min_sources:
            index += 1
            continue
        subjects = sorted({e["subject"] for e in inside})
        key = (tuple(sources), tuple(subjects), anchor.strftime("%Y-%m-%dT%H"))
        if key not in seen:
            seen.add(key)
            windows.append(
                {
                    "start": anchor.isoformat(timespec="minutes"),
                    "end": inside[-1]["at"].isoformat(timespec="minutes"),
                    "sources": sources,
                    "subjects": subjects,
                    "events": len(inside),
                    "detail": sorted({e["detail"] for e in inside if e["detail"]})[:6],
                    "both_accounts": len(subjects) > 1,
                }
            )
        index += len(inside) if len(inside) > 1 else 1
    return windows


def bursts(events: list[dict], window_minutes: int = BURST_WINDOW_MINUTES,
           min_count: int = BURST_MIN_TRACKS, source: str = "spotify") -> list[dict]:
    """n saves inside one hour: a curation spree rather than one song at a time.

    a bulk import looks exactly like this, which is why the signal carries the note and
    the weight stays low. it is a window worth reading, not a finding on its own.
    """
    stamps = sorted(e["at"] for e in events if e["source"] == source)
    span = dt.timedelta(minutes=window_minutes)
    found: list[dict] = []
    for i, start in enumerate(stamps):
        inside = [t for t in stamps[i:] if t - start <= span]
        if len(inside) < min_count:
            continue
        if found and start - parse_ts(found[-1]["end"]) < span:
            continue  # same spree, already reported
        found.append(
            {
                "start": start.isoformat(timespec="minutes"),
                "end": inside[-1].isoformat(timespec="minutes"),
                "count": len(inside),
                "window_minutes": window_minutes,
            }
        )
    return found


def hour_profile(events: list[dict]) -> dict[int, int]:
    profile: dict[int, int] = {}
    for event in events:
        hour = event["at"].hour
        profile[hour] = profile.get(hour, 0) + 1
    return dict(sorted(profile.items()))
