"""stats.fm, which is where spotify listening becomes public.

spotify's own friend-activity feed answers one internal endpoint with the *caller's* web-player
token and shows the caller's friends, so it cannot read a subject. stats.fm is the honest route: a
user who linked their spotify (or apple music) account there gets a public profile, and
`/api/v1/users/{id}/streams/recent` returns their last fifty streams with utc `endTime` values,
keylessly, no token and no apify spend.

verified 2027-01-02 from this sandbox: profile 200, fifty streams newest first (22:02:30Z), 250 top
artists. what it cannot give: a subject who never linked an account has no profile here, and that
absence is not proof of anything. it also does not expose followers or other listeners, so the
"who else was listening" question still has no route.
"""

from __future__ import annotations

import datetime as dt

from .. import net
from ..signals import CONFIRMED, PARTIAL, Docket, Signal, hours_of

NAME = "statsfm"
METERED = False  # public json, no token
CAPS = ("identity", "activity", "taste")
API = "https://api.stats.fm/api/v1"
WHY = (
    "stats.fm only has a profile for someone who linked their spotify account there; no profile "
    "means the subject never opted in, which is not evidence either way"
)


def status() -> tuple[str, str]:
    return "live", "public json, no key: recent streams with utc end times and top artists"


def profile_url(handle: str) -> str:
    return f"https://stats.fm/user/{handle.strip('@')}"


def _stamp(value) -> dt.datetime | None:
    if not value:
        return None
    try:
        stamp = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=dt.timezone.utc)


def _json(path: str) -> dict:
    return net.fetch(f"{API}/{path}", as_json=True) or {}


def lookup(handle: str) -> dict:
    """the public profile block. raises FetchError when the handle has no stats.fm account."""
    handle = handle.strip("@")
    item = _json(f"users/{handle}").get("item") or {}
    if not item.get("id"):
        raise RuntimeError("stats.fm returned no user")
    return {
        "handle": item.get("customId") or handle,
        "display_name": item.get("displayName"),
        "id": item.get("id"),
        "joined": item.get("createdAt"),
        "timezone": item.get("timezone"),
        "apple_music_linked": bool(item.get("appleMusicAuth")),
        "plus": item.get("isPlus"),
        "pro": item.get("isPro"),
        "url": profile_url(handle),
    }


def streams(handle: str) -> list[dict]:
    """recent streams, newest first, with utc stamps. the clock stage 3 reads."""
    handle = handle.strip("@")
    rows = _json(f"users/{handle}/streams/recent").get("items") or []
    out = []
    for row in rows:
        stamp = _stamp(row.get("endTime"))
        track = row.get("track") or {}
        out.append({
            "at": stamp.isoformat(timespec="seconds") if stamp else row.get("endTime"),
            "track": track.get("name"),
            "artist": ((track.get("artists") or [{}])[0]).get("name"),
            "album": (track.get("album") or {}).get("name"),
            "platform": row.get("platform"),
            "played_ms": row.get("durationMs"),
        })
    return out


def top_artists(handle: str, limit: int = 20) -> list[dict]:
    handle = handle.strip("@")
    rows = _json(f"users/{handle}/top/artists").get("items") or []
    return [{"artist": (row.get("artist") or {}).get("name"),
             "streams": row.get("streams"), "position": row.get("position")}
            for row in rows[:limit]]


def collect(docket: Docket, handle: str, quiet_since: str | None = None) -> None:
    handle = handle.strip("@")
    url = profile_url(handle)
    try:
        profile = lookup(handle)
    except Exception as exc:
        docket.blocked(NAME, f"{exc}; {WHY}", url)
        return

    docket.add(Signal(NAME, docket.subject, "identity", profile, url, CONFIRMED,
                      "public stats.fm profile, keyless read"))

    try:
        recent = streams(handle)
    except Exception as exc:
        docket.blocked(NAME, f"streams: {exc}", url)
        recent = []
    stamps = [stamp for stamp in (_stamp(s["at"]) for s in recent) if stamp]

    if recent:
        observed = {"streams": recent, "newest": recent[0]["at"], **hours_of(stamps)}
        if quiet_since:
            observed["quiet_since"] = quiet_since
            claim = _stamp(quiet_since)
            if claim:
                after = [s for s in recent if _stamp(s["at"]) and _stamp(s["at"]) > claim]
                observed["streams_after_quiet_since"] = len(after)
        docket.add(Signal(NAME, docket.subject, "stream_telemetry", observed, url, CONFIRMED,
                          "spotify streams endTime is utc, so this is a real clock"))
        docket.add(Signal(NAME, docket.subject, "activity",
                          {"newest_stream": recent[0]["at"], "streams_sampled": len(recent),
                           **hours_of(stamps)}, url, CONFIRMED,
                          "recent streams, newest first"))
    else:
        docket.add(Signal(NAME, docket.subject, "activity",
                          {"streams_sampled": 0}, url, PARTIAL,
                          "profile exists but no public streams: not a quiet zero"))

    try:
        taste = top_artists(handle)
    except Exception:
        taste = []
    if taste:
        docket.add(Signal(NAME, docket.subject, "taste", {"top_artists": taste}, url, CONFIRMED,
                          "top artists by stream count, all time"))
