"""tiktok, through the metered apify actor that still works.

same shape as instagram and the same admission: no public read api, so `clockworks/free-tiktok-scraper`
at $0.004 per item is the route. the adapter reads a profile's recent videos and the author block
that comes attached to every one of them.

tiktok is the loudest platform for this product's purposes: play counts, comment counts and posting
hours are all public, and a video posted at 02:00 that nobody watched is a fact the report can use.
"""

from __future__ import annotations

import datetime as dt
import os

from ..signals import CONFIRMED, PARTIAL, Docket, Signal, hours_of
from . import _apify

NAME = "tiktok"
METERED = True  # costs money per item: never runs unless asked for
CAPS = ("identity", "activity")
ACTOR = "clockworks~free-tiktok-scraper"
PRICE = "$0.004 per item"
WHY_KEYLESS = (
    "APIFY_API_TOKEN is not set: tiktok has no public read api, so the only route is the managed "
    f"apify actor {ACTOR.replace('~', '/')} at {PRICE}"
)


def status() -> tuple[str, str]:
    if os.environ.get("APIFY_API_TOKEN", "").strip():
        return "live", f"managed apify route, {PRICE}, capped at {_apify.max_items()} items"
    return "needs-key", WHY_KEYLESS


def profile_url(handle: str) -> str:
    return f"https://www.tiktok.com/@{handle.strip('@')}"


def _author(item: dict) -> dict:
    meta = item.get("authorMeta") or {}
    return {
        "handle": meta.get("name"),
        "nickname": meta.get("nickName"),
        "bio": meta.get("signature"),
        "followers": meta.get("fans"),
        "following": meta.get("following"),
        "hearts": meta.get("heart"),
        "videos": meta.get("video"),
        "verified": meta.get("verified"),
        "private": meta.get("privateAccount"),
    }


def collect(docket: Docket, handle: str) -> None:
    handle = handle.strip("@")
    url = profile_url(handle)
    try:
        items, _ = _apify.run(ACTOR, {"profiles": [handle], "resultsPerPage": _apify.max_items(),
                                      "shouldDownloadVideos": False, "shouldDownloadCovers": False})
    except _apify.MissingKey:
        docket.blocked(NAME, WHY_KEYLESS, url)
        return
    except Exception as exc:
        docket.blocked(NAME, str(exc), url)
        return

    if not items:
        docket.blocked(NAME, "the actor returned no videos: private, empty, or the handle is wrong", url)
        return

    docket.add(Signal(NAME, docket.subject, "identity", _author(items[0]), url, CONFIRMED,
                      f"read through {ACTOR.replace('~', '/')}, {PRICE}"))

    stamps: list[dt.datetime] = []
    recent: list[dict] = []
    for item in items:
        stamp = None
        raw = item.get("createTimeISO")
        if raw:
            try:
                stamp = dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                stamps.append(stamp)
            except ValueError:
                pass
        recent.append({
            "at": stamp.isoformat(timespec="seconds") if stamp else raw,
            "plays": item.get("playCount"),
            "likes": item.get("diggCount"),
            "comments": item.get("commentCount"),
            "shares": item.get("shareCount"),
            "text": (item.get("text") or "")[:180],
            "hashtags": [h.get("name") for h in (item.get("hashtags") or [])][:8],
            "ad": item.get("isAd") or item.get("isSponsored"),
        })

    docket.add(Signal(NAME, docket.subject, "activity",
                      {"videos_sampled": len(items), "recent": recent[:12], **hours_of(stamps)},
                      url, CONFIRMED if stamps else PARTIAL, _apify.spend(ACTOR, len(items))))
