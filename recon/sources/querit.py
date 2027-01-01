"""querit: a search index, used to prove an account exists where we cannot read it.

this is not a platform adapter. it is a search api, and its job here is the one thing a search
index is honest for: finding where a handle shows up in public pages. a hit on instagram.com/tyler
tells the desk the account exists. it does not tell the desk what is in it, and the signal says so.

that distinction is the whole reason this file exists. before it, a handle we could not read left no
trace at all, and silence read as absence.

probed honestly: this index rarely returns the platform url itself for a bare handle, it returns
mirrors and aggregators. so `surfaces` is opportunistic, the capability says "web mentions" rather
than "profile discovery", and nothing downstream treats a hit as a profile.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from ..signals import PARTIAL, Docket, Signal

NAME = "querit"
CAPS = ("identity",)
BASE = "https://api.querit.ai/v1/search"
WHY_KEYLESS = "QUERIT_API_KEY is not set: no search index, so web mentions and profile discovery are not looked for"

# host fragments -> the platform they imply. a hit is presence, not content.
SURFACES = {
    "instagram.com": "instagram",
    "tiktok.com": "tiktok",
    "x.com": "x",
    "twitter.com": "x",
    "spotify.com": "spotify",
    "venmo.com": "venmo",
    "reddit.com": "reddit",
    "last.fm": "lastfm",
    "letterboxd.com": "letterboxd",
    "steamcommunity.com": "steam",
    "github.com": "github",
    "bsky.app": "bluesky",
}


def status() -> tuple[str, str]:
    if os.environ.get("QUERIT_API_KEY", "").strip():
        return "live", "search index, free tier, used for mentions and profile discovery"
    return "needs-key", WHY_KEYLESS


def search(query: str, limit: int = 6, timeout: int = 25) -> list[dict]:
    """one query, top hits, no pagination. the index charges nothing for this and we do not push it."""
    key = os.environ.get("QUERIT_API_KEY", "").strip()
    if not key:
        raise RuntimeError(WHY_KEYLESS)
    body = json.dumps({"query": query}).encode()
    request = urllib.request.Request(
        BASE, data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"querit {exc.code}: {exc.read().decode('utf-8', 'replace')[:160]}") from None
    except Exception as exc:
        raise RuntimeError(f"querit failed: {type(exc).__name__}") from None

    hits = ((payload.get("results") or {}).get("result") or [])[:limit]
    return [
        {
            "url": hit.get("url"),
            "title": (hit.get("title") or "")[:140],
            "snippet": (hit.get("snippet") or hit.get("description") or "")[:220],
            "age": hit.get("page_age"),
        }
        for hit in hits
        if hit.get("url")
    ]


def surfaces(hits: list[dict]) -> dict[str, list[str]]:
    """which platforms the handle was seen on, from the hosts of the hits themselves."""
    found: dict[str, list[str]] = {}
    for hit in hits:
        url = hit.get("url") or ""
        for host, platform in SURFACES.items():
            if host in url:
                found.setdefault(platform, []).append(url)
    return found


def collect(docket: Docket, handle: str) -> None:
    handle = handle.strip("@")
    try:
        hits = search(f'"{handle}"')
    except RuntimeError as exc:
        docket.blocked(NAME, str(exc))
        return
    if not hits:
        return

    seen = surfaces(hits)
    docket.add(
        Signal(
            NAME,
            docket.subject,
            "identity",
            {
                "query": handle,
                "hits": hits,
                "surfaces": {platform: urls[:3] for platform, urls in seen.items()},
            },
            hits[0]["url"],
            PARTIAL,
            "a search hit is a mention, not the person: it proves a page exists, never what is on it",
        )
    )
