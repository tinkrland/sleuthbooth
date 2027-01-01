"""x, through the metered apify actor that still returns tweets.

the free read tier is gone: unauthenticated reads were closed in 2023, the v2 free plan allows
writing and almost no reading, and basic reads start at $200 a month. what is left for a single
handle is a scraper, so this is `apidojo/tweet-scraper` at $0.0001 per tweet.

what it gives: the author block (followers, bio, location, blue-check, account age) and recent
posts with timestamps, likes, replies and whether each one is a reply or a retweet. what it cannot
give: likes he made (not public), DMs, or a "last seen", which x does not publish at all.
"""

from __future__ import annotations

import datetime as dt
import os

from ..signals import CONFIRMED, PARTIAL, Docket, Signal, hours_of
from . import _apify

NAME = "x"
METERED = True  # costs money per tweet: never runs unless asked for
CAPS = ("identity", "activity")
ACTOR = "apidojo~tweet-scraper"
PRICE = "$0.0001 per tweet"
WHY_KEYLESS = (
    "APIFY_API_TOKEN is not set: x has no free read api, so the only route is the metered apify "
    f"actor {ACTOR.replace('~', '/')} at {PRICE}"
)


def status() -> tuple[str, str]:
    if os.environ.get("APIFY_API_TOKEN", "").strip():
        return "live", f"managed apify route, {PRICE}, capped at {_apify.max_items()} tweets"
    return "needs-key", WHY_KEYLESS


def profile_url(handle: str) -> str:
    return f"https://x.com/{handle.strip('@')}"


def _stamp(raw: str | None) -> dt.datetime | None:
    """x still formats dates the 2010 way: 'Fri Jan 01 19:08:47 +0000 2027'."""
    if not raw:
        return None
    try:
        return dt.datetime.strptime(raw, "%a %b %d %H:%M:%S %z %Y")
    except ValueError:
        try:
            return dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return None


def collect(docket: Docket, handle: str) -> None:
    handle = handle.strip("@")
    url = profile_url(handle)
    try:
        items, _ = _apify.run(ACTOR, {"twitterHandles": [handle], "maxItems": _apify.max_items(),
                                      "sort": "Latest"})
    except _apify.MissingKey:
        docket.blocked(NAME, WHY_KEYLESS, url)
        return
    except Exception as exc:
        docket.blocked(NAME, str(exc), url)
        return

    if not items:
        docket.blocked(NAME, "the actor returned no tweets: protected, suspended, or the handle is wrong", url)
        return

    author = items[0].get("author") or {}
    docket.add(Signal(NAME, docket.subject, "identity", {
        "handle": author.get("userName") or handle,
        "name": author.get("name"),
        "bio": author.get("description"),
        "location": author.get("location"),
        "followers": author.get("followers"),
        "following": author.get("following"),
        "tweets": author.get("statusesCount"),
        "blue": author.get("isBlueVerified"),
        "verified": author.get("isVerified"),
        "can_dm": author.get("canDm"),
        "protected": author.get("protected"),
        "links": [u.get("expanded_url") or u.get("url")
                  for u in (((author.get("entities") or {}).get("url") or {}).get("urls") or [])][:4],
    }, url, CONFIRMED, f"read through {ACTOR.replace('~', '/')}, {PRICE}"))

    stamps: list[dt.datetime] = []
    recent: list[dict] = []
    for item in items:
        stamp = _stamp(item.get("createdAt"))
        if stamp:
            stamps.append(stamp)
        recent.append({
            "at": stamp.isoformat(timespec="seconds") if stamp else item.get("createdAt"),
            "likes": item.get("likeCount"),
            "reposts": item.get("retweetCount"),
            "replies": item.get("replyCount"),
            "reply": item.get("isReply"),
            "repost": item.get("isRetweet"),
            "text": (item.get("text") or "")[:200],
            "url": item.get("url"),
        })

    docket.add(Signal(NAME, docket.subject, "activity", {
        "tweets_sampled": len(items),
        "last_activity": max(stamps).isoformat(timespec="seconds") if stamps else None,
        "recent": recent[:12],
        **hours_of(stamps),
    }, url, CONFIRMED if stamps else PARTIAL, _apify.spend(ACTOR, len(items))))
