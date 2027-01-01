"""bluesky adapter. the best-behaved public social graph in 2026: no auth, no key,
real timestamps, and it is the closest thing to an open follower ledger."""

from __future__ import annotations

import datetime as dt

from ..net import fetch
from ..signals import CONFIRMED, Docket, Signal, hours_of

NAME = "bluesky"
CAPS = ("identity", "activity", "graph")
BASE = "https://public.api.bsky.app/xrpc"
PLC = "https://plc.directory"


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

    did = profile.get("did")
    handle = profile.get("handle") or actor

    try:
        feed = fetch(f"{BASE}/app.bsky.feed.getAuthorFeed?actor={actor}&filter=posts_with_replies&limit=50",
                     as_json=True)
    except Exception as exc:
        docket.blocked(NAME, f"feed: {exc}", f"https://bsky.app/profile/{actor}")
        return

    stamps: list[dt.datetime] = []
    posts: list[dict] = []
    reply_targets: dict[str, int] = {}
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
        parent = ((record.get("reply") or {}).get("parent") or {}).get("uri") or ""
        if parent.startswith("at://"):
            parent_did = parent.split("/")[2]
            reply_targets[parent_did] = reply_targets.get(parent_did, 0) + 1
        posts.append(
            {
                "reply": bool(record.get("reply")),
                "at": stamp.isoformat(timespec="seconds") if stamp else created,
                "text": (record.get("text") or "")[:280],
                "likes": (item.get("post") or {}).get("likeCount"),
                "replies": (item.get("post") or {}).get("replyCount"),
                "repost": bool(record.get("reason") or (item.get("post") or {}).get("reason")),
            }
        )

    replies = sum(1 for post in posts if post.get("reply"))
    docket.add(
        Signal(
            NAME,
            docket.subject,
            "activity",
            {
                "posts_sampled": len(posts),
                "replies_sampled": replies,
                "reply_share": round(replies / len(posts), 3) if posts else 0.0,
                "reply_targets": _named(reply_targets),
                "recent": posts[:20],
                **hours_of(stamps),
            },
            f"https://bsky.app/profile/{actor}",
            CONFIRMED,
        )
    )

    if did:
        _likes(docket, handle, did)


def _pds(did: str) -> str:
    """where an account's own records live. the did document says so; bsky.social is the fallback."""
    try:
        doc = fetch(f"{PLC}/{did}", as_json=True)
        for service in doc.get("service") or []:
            endpoint = service.get("serviceEndpoint")
            if endpoint and str(service.get("id", "")).endswith("#atproto_pds"):
                return str(endpoint).rstrip("/")
    except Exception:
        pass
    return "https://bsky.social"


def _handle_of(did: str) -> str | None:
    try:
        profile = fetch(f"{BASE}/app.bsky.actor.getProfile?actor={did}", as_json=True)
        return profile.get("handle")
    except Exception:
        return None


def _named(counts: dict[str, int], limit: int = 6) -> list[dict]:
    """did -> handle for the few authors worth naming, capped so one signal cannot cost fifty calls."""
    ranked = sorted(counts.items(), key=lambda pair: -pair[1])[:limit]
    out = []
    for did, count in ranked:
        out.append({"handle": _handle_of(did) or did, "count": count})
    return out


def _likes(docket: Docket, handle: str, did: str) -> None:
    """his like history. public records on his own PDS, which is the only platform where this is true."""
    pds = _pds(did)
    try:
        page = fetch(
            f"{pds}/xrpc/com.atproto.repo.listRecords?repo={did}&collection=app.bsky.feed.like&limit=100",
            as_json=True,
        )
    except Exception as exc:
        docket.blocked(NAME, f"likes: {exc}", f"https://bsky.app/profile/{handle}")
        return

    records = (page or {}).get("records") or []
    if not records:
        return

    stamps: list[dt.datetime] = []
    authors: dict[str, int] = {}
    recent: list[dict] = []
    for record in records:
        value = record.get("value") or {}
        subject = (value.get("subject") or {}).get("uri") or ""
        author_did = subject.split("/")[2] if subject.startswith("at://") else ""
        if author_did:
            authors[author_did] = authors.get(author_did, 0) + 1
        stamp = None
        created = value.get("createdAt")
        if created:
            try:
                stamp = dt.datetime.fromisoformat(created.replace("Z", "+00:00"))
                stamps.append(stamp)
            except ValueError:
                pass
        recent.append({"at": stamp.isoformat(timespec="seconds") if stamp else created,
                       "liked_author": author_did or None})

    docket.add(
        Signal(
            NAME,
            docket.subject,
            "activity",
            {
                "likes_sampled": len(records),
                "liked_authors": _named(authors),
                "recent_likes": recent[:15],
                **hours_of(stamps),
            },
            f"https://bsky.app/profile/{handle}",
            CONFIRMED,
            "like records are public on the account's own PDS; the hour is when he liked it",
        )
    )
