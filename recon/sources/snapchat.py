"""snapchat, through the metered apify actor, and only the public half of it.

snapchat publishes no api for accounts at all: the marketing api needs an ad account, and the app
api is a wall. what is public is the add page: display name, bio, subscriber count, category,
location, snapcode, and any public stories or spotlights with their snap timestamps.

`tri_angle/snapchat-scraper` at $0.005 per profile reads exactly that. the honest limit: friends,
snaps sent to people, and anything ephemeral are not public and never will be from outside, and the
"last activity" this adapter reports is the newest public snap, not when he last opened the app.
"""

from __future__ import annotations

import datetime as dt
import os

from ..signals import CONFIRMED, PARTIAL, Docket, Signal, hours_of
from . import _apify

NAME = "snapchat"
METERED = True  # costs money per profile: never runs unless asked for
CAPS = ("identity", "activity")
ACTOR = "tri_angle~snapchat-scraper"
PRICE = "$0.005 per profile"
WHY_KEYLESS = (
    "APIFY_API_TOKEN is not set: snapchat has no public api, so the only route is the metered apify "
    f"actor {ACTOR.replace('~', '/')} at {PRICE}"
)


def status() -> tuple[str, str]:
    if os.environ.get("APIFY_API_TOKEN", "").strip():
        return "live", f"managed apify route, {PRICE}, public profile and public stories only"
    return "needs-key", WHY_KEYLESS


def profile_url(handle: str) -> str:
    return f"https://www.snapchat.com/add/{handle.strip('@')}"


def _stamp(raw) -> dt.datetime | None:
    """a snap timestamp arrives as epoch millis or an iso string, depending on the actor's mood."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        value = float(raw)
        if value > 1e12:  # milliseconds
            value /= 1000.0
        try:
            return dt.datetime.fromtimestamp(value, tz=dt.timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    try:
        return dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


def collect(docket: Docket, handle: str) -> None:
    handle = handle.strip("@")
    url = profile_url(handle)
    try:
        items, _ = _apify.run(ACTOR, {"profilesInput": [handle]})
    except _apify.MissingKey:
        docket.blocked(NAME, WHY_KEYLESS, url)
        return
    except Exception as exc:
        docket.blocked(NAME, str(exc), url)
        return

    if not items:
        docket.blocked(NAME, "the actor returned nothing for this username", url)
        return
    item = items[0]
    if item.get("reasonCode"):
        docket.blocked(NAME, f"snapchat says: {item.get('reasonDescription') or item['reasonCode']}", url)
        return

    docket.add(Signal(NAME, docket.subject, "identity", {
        "handle": item.get("username2") or handle,
        "name": item.get("username1"),
        "bio": item.get("profileDescription"),
        "location": item.get("profileLocation"),
        "subscribers": item.get("subscribers"),
        "category": item.get("category"),
        "website": item.get("websiteUrl"),
        "verified": item.get("isVerified"),
        "profile": item.get("profileUrl") or url,
    }, url, CONFIRMED, f"read through {ACTOR.replace('~', '/')}, {PRICE}"))

    stamps: list[dt.datetime] = []
    spotlights = []
    for spot in (item.get("spotlights") or [])[:12]:
        snaps = spot.get("snaps") or []
        snap_stamps = [s for s in (_stamp(snap.get("timestamp")) for snap in snaps) if s]
        stamps.extend(snap_stamps)
        spotlights.append({
            "title": (spot.get("title") or "")[:120],
            "views": spot.get("views"),
            "at": max(snap_stamps).isoformat(timespec="seconds") if snap_stamps else None,
            "keywords": (spot.get("keywords") or [])[:6],
            "permalink": spot.get("permalink"),
        })

    stories = []
    for story in (item.get("stories") or [])[:12]:
        snap_stamps = [s for s in (_stamp(snap.get("timestamp")) for snap in (story.get("snaps") or [])) if s]
        stamps.extend(snap_stamps)
        stories.append({"at": max(snap_stamps).isoformat(timespec="seconds") if snap_stamps else None,
                        "snaps": len(story.get("snaps") or [])})

    docket.add(Signal(NAME, docket.subject, "activity", {
        "spotlights": len(spotlights),
        "stories": len(stories),
        "last_public_snap": max(stamps).isoformat(timespec="seconds") if stamps else None,
        "recent_spotlights": spotlights,
        "recent_stories": stories,
        **hours_of(stamps),
    }, url, CONFIRMED if stamps else PARTIAL,
        _apify.spend(ACTOR, len(items)) + "; last public snap, not last time he opened the app"))
