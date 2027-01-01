"""bluesky adapter. the best-behaved public social graph in 2026: no auth, no key,
real timestamps, and it is the closest thing to an open follower ledger."""

from __future__ import annotations

import datetime as dt

from ..net import fetch
from ..signals import CONFIRMED, Docket, Signal, hours_of

NAME = "bluesky"
CAPS = ("identity", "activity", "graph")
BASE = "https://public.api.bsky.app/xrpc"


def collect(docket: Docket, handle: str) -> None:
    actor = handle if "." in handle else f"{handle}.bsky.social"
    try:
        profile = fetch(f"{BASE}/app.bsky.actor.getProfile?actor={actor}", as_json=True)
    except Exception as exc:
        docket.blocked(NAME, str(exc), f"https://bsky.app/profile/{actor}")
        return

    docket.add(
        Signal(
            NAME,
            docket.subject,
            "identity",
            {
                "handle": profile.get("handle"),
                "did": profile.get("did"),
                "display_name": profile.get("displayName"),
                "description": profile.get("description"),
                "followers": profile.get("followersCount"),
                "following": profile.get("followsCount"),
                "posts": profile.get("postsCount"),
                "created_at": profile.get("createdAt"),
            },
            f"https://bsky.app/profile/{profile.get('handle')}",
            CONFIRMED,
        )
    )

    try:
        feed = fetch(f"{BASE}/app.bsky.feed.getAuthorFeed?actor={actor}&limit=50", as_json=True)
    except Exception as exc:
        docket.blocked(NAME, f"feed: {exc}", f"https://bsky.app/profile/{actor}")
        return

    stamps: list[dt.datetime] = []
    posts: list[dict] = []
    for item in (feed or {}).get("feed", []):
        record = (item.get("post") or {}).get("record") or {}
        created = record.get("createdAt")
        stamp = None
        if created:
            try:
                stamp = dt.datetime.fromisoformat(created.replace("Z", "+00:00"))
                stamps.append(stamp)
            except ValueError:
                pass
        posts.append(
            {
                "at": stamp.isoformat(timespec="seconds") if stamp else created,
                "text": (record.get("text") or "")[:280],
                "likes": (item.get("post") or {}).get("likeCount"),
                "replies": (item.get("post") or {}).get("replyCount"),
                "repost": bool(record.get("reason") or (item.get("post") or {}).get("reason")),
            }
        )

    docket.add(
        Signal(
            NAME,
            docket.subject,
            "activity",
            {"posts_sampled": len(posts), "recent": posts[:20], **hours_of(stamps)},
            f"https://bsky.app/profile/{actor}",
            CONFIRMED,
        )
    )
