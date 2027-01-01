"""instagram, through the one route that exists: a metered apify actor.

there is no public read api. a logged-out scrape of instagram.com is a captcha wall, and the
"free" libraries that pretend otherwise break weekly. so this adapter is explicit about what it
is: `apify/instagram-scraper` at $0.0023 per item, capped by `SLEUTH_APIFY_MAX_ITEMS`.

what it gives: the profile block (bio, links, follower count, business flag, public-story flag)
and recent posts with timestamps and engagement. what it does not give: who he follows, who he
dms, or anything behind a private account, because none of that is public even to a scraper.
"""

from __future__ import annotations

import datetime as dt
import os

from ..signals import CONFIRMED, PARTIAL, Docket, Signal, hours_of
from . import _apify

NAME = "instagram"
METERED = True  # costs money per item: never runs unless asked for
CAPS = ("identity", "activity")
ACTOR = "apify~instagram-scraper"
PRICE = "$0.0023 per item"
WHY_KEYLESS = (
    "APIFY_API_TOKEN is not set: instagram has no public read api, so the only route is the "
    f"managed apify actor {ACTOR.replace('~', '/')} at {PRICE}"
)


def status() -> tuple[str, str]:
    if os.environ.get("APIFY_API_TOKEN", "").strip():
        return "live", f"managed apify route, {PRICE}, capped at {_apify.max_items()} items"
    return "needs-key", WHY_KEYLESS


def profile_url(handle: str) -> str:
    return f"https://www.instagram.com/{handle.strip('@')}/"


def lookup(handle: str) -> dict:
    """the profile block alone. raises when the key is missing, like every other adapter."""
    handle = handle.strip("@")
    items, _ = _apify.run(ACTOR, {"directUrls": [profile_url(handle)], "resultsType": "details",
                                  "resultsLimit": 1})
    if not items:
        raise RuntimeError("apify returned no profile")
    item = items[0]
    return {
        "handle": item.get("username") or handle,
        "full_name": item.get("fullName"),
        "bio": item.get("biography"),
        "followers": item.get("followersCount"),
        "following": item.get("followsCount"),
        "posts": item.get("postsCount"),
        "links": [u.get("url") or u.get("lynx_url") for u in (item.get("externalUrls") or [])],
        "business": item.get("isBusinessAccount"),
        "public_story": item.get("hasPublicStory"),
    }


def collect(docket: Docket, handle: str) -> None:
    handle = handle.strip("@")
    url = profile_url(handle)
    try:
        profile = lookup(handle)
    except _apify.MissingKey:
        docket.blocked(NAME, WHY_KEYLESS, url)
        return
    except Exception as exc:
        docket.blocked(NAME, str(exc), url)
        return

    docket.add(Signal(NAME, docket.subject, "identity", profile, url, CONFIRMED,
                      f"read through {ACTOR.replace('~', '/')}, {PRICE}"))

    try:
        posts, spend = _apify.run(ACTOR, {"directUrls": [url], "resultsType": "posts",
                                          "resultsLimit": _apify.max_items()})
    except Exception as exc:
        docket.blocked(NAME, f"posts: {exc}", url)
        return

    stamps: list[dt.datetime] = []
    recent: list[dict] = []
    for post in posts:
        stamp = None
        raw = post.get("timestamp")
        if raw:
            try:
                stamp = dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                stamps.append(stamp)
            except ValueError:
                pass
        recent.append({
            "at": stamp.isoformat(timespec="seconds") if stamp else raw,
            "type": post.get("type"),
            "likes": post.get("likesCount"),
            "comments": post.get("commentsCount"),
            "caption": (post.get("caption") or "")[:180],
            "pinned": post.get("isPinned"),
            "tagged": [t.get("username") for t in (post.get("taggedUsers") or [])][:6],
        })

    docket.add(Signal(NAME, docket.subject, "activity",
                      {"posts_sampled": len(posts), "recent": recent[:12], **hours_of(stamps)},
                      url, CONFIRMED if stamps else PARTIAL, _apify.spend(ACTOR, len(posts))))
