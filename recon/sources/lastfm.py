"""lastfm, through the metered apify actor that reads public scrobbles.

last.fm's own api is free but wants a key, and its html refuses this sandbox outright: `/user/rj`
answered 403 with a 424-byte body on 2027-01-02. so the route is `memo23/lastfm-scraper` in user
mode, $0.0005 per run plus a per-item charge, capped and gated like every other metered source.

what it gives, measured live on 2027-01-02: the profile block (total scrobbles, artist count, loved
tracks, scrobbling since) and the top albums and top tracks, which is taste rather than a clock.
what it does not give: recent tracks. three input shapes (user mode with sections all, an explicit
recent_tracks section, and a library url) each returned profile/top rows only, and asking for
recent_tracks alone produced an empty dataset the actor reports as a failure. so the scrobble clock
stage 3 wanted is still missing, and the honest route to it is last.fm's own free api key
(user.getRecentTracks), not this actor. private listening and now-playing are not public either.

a handle with no public scrobbles is not an error: the profile row still lands, and the activity
signal says the section was empty rather than inventing a quiet zero.
"""

from __future__ import annotations

import datetime as dt
import os

from ..signals import CONFIRMED, PARTIAL, Docket, Signal, hours_of
from . import _apify

NAME = "lastfm"
METERED = True  # costs money per item: never runs unless asked for
CAPS = ("identity", "activity")
ACTOR = "memo23~lastfm-scraper"
PRICE = "$0.0005 per run + per item"
WHY_KEYLESS = (
    "APIFY_API_TOKEN is not set: last.fm's own api needs a key and its html returns 403 to "
    f"datacenter ips, so the only route here is the metered apify actor {ACTOR.replace('~', '/')}"
)

STAMP_KEYS = ("playedAt", "scrobbledAt", "scrobbled_at", "played_at", "timestamp", "date", "time")
TRACK_KEYS = ("name", "trackName", "track_name", "track", "title")
ARTIST_KEYS = ("artistName", "artist_name", "artist", "artistTitle")


def status() -> tuple[str, str]:
    if os.environ.get("APIFY_API_TOKEN", "").strip():
        return "live", f"managed apify route, {PRICE}, capped at {_apify.max_items()} items"
    return "needs-key", WHY_KEYLESS


def profile_url(handle: str) -> str:
    return f"https://www.last.fm/user/{handle.strip('@')}"


def _first(row: dict, keys: tuple[str, ...]):
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return value
    return None


def _stamp(row: dict) -> dt.datetime | None:
    raw = _first(row, STAMP_KEYS)
    if raw is None:
        return None
    text = str(raw).strip()
    try:
        stamp = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:  # last.fm scrobble times are utc, so say so rather than assume local
        stamp = stamp.replace(tzinfo=dt.timezone.utc)
    return stamp


def _rows(items: list[dict], *needles: str) -> list[dict]:
    """rows whose section mentions one of the needles, because the actor names sections by string."""
    return [row for row in items
            if any(n in str(row.get("section") or "").lower() or n in str(row.get("rowType") or "").lower()
                   for n in needles)]


def _profile_from(items: list[dict], handle: str) -> dict:
    profile = next((row for row in items if row.get("section") == "user_profile"), items[0])
    return {
        "handle": profile.get("name") or handle,
        "display_name": profile.get("displayName"),
        "real_name": profile.get("realName"),
        "scrobbles": profile.get("scrobbles"),
        "artists": profile.get("artistCount"),
        "loved_tracks": profile.get("lovedTracksCount"),
        "scrobbling_since": profile.get("scrobblingSince"),
        "avatar": profile.get("coverUrl"),
        "url": profile.get("url") or profile_url(handle),
    }


def lookup(handle: str) -> dict:
    """the profile block alone. raises when the token is missing, like every other adapter."""
    handle = handle.strip("@")
    items, _ = _apify.run(ACTOR, {"mode": "user", "users": [handle], "userSections": "all"})
    if not items:
        raise RuntimeError("apify returned no rows for this user")
    return _profile_from(items, handle)


def collect(docket: Docket, handle: str, quiet_since: str | None = None) -> None:
    handle = handle.strip("@")
    url = profile_url(handle)
    try:
        items, spend = _apify.run(ACTOR, {"mode": "user", "users": [handle], "userSections": "all"})
    except _apify.MissingKey:
        docket.blocked(NAME, WHY_KEYLESS, url)
        return
    except Exception as exc:
        docket.blocked(NAME, str(exc), url)
        return

    if not items:
        docket.blocked(NAME, "apify returned no rows for this user", url)
        return

    try:  # one run is already paid for, so read the profile from those rows rather than pay twice
        profile = _profile_from(items, handle)
    except Exception:
        profile = {"handle": handle, "url": url}

    docket.add(Signal(NAME, docket.subject, "identity", profile, url, CONFIRMED,
                      f"read through {ACTOR.replace('~', '/')}, {spend}"))

    recent_rows = _rows(items, "recent")
    stamps: list[dt.datetime] = []
    tracks: list[dict] = []
    for row in recent_rows:
        stamp = _stamp(row)
        if stamp:
            stamps.append(stamp)
        tracks.append({
            "at": stamp.isoformat(timespec="seconds") if stamp else _first(row, STAMP_KEYS),
            "track": _first(row, TRACK_KEYS),
            "artist": _first(row, ARTIST_KEYS),
            "loved": row.get("loved"),
        })

    observed = {"rows_sampled": len(items), "recent": tracks[:12], **hours_of(stamps)}
    if quiet_since:
        observed["quiet_since"] = quiet_since
    note = ("recent tracks carry utc timestamps, so this is a real clock for stage 3"
            if stamps else "profile and taste read; this actor returns no recent-track rows, so there is "
                           "no clock here and no quiet zero either")
    docket.add(Signal(NAME, docket.subject, "activity", observed, url,
                      CONFIRMED if stamps else PARTIAL, note))
