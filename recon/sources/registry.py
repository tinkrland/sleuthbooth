"""source registry: what the desk can actually reach, and what it only pretends to.

the capability matrix is the honest part of this repo. every entry marked
unavailable has a verified reason, because a receptionist that bluffs about its
tools is worse than no receptionist at all.
"""

from __future__ import annotations

from . import bluesky, github, letterboxd, steam

ADAPTERS = {
    "github": github,
    "bluesky": bluesky,
    "letterboxd": letterboxd,
    "steam": steam,
}

# source -> (status, what it gives, why not)
CAPABILITY: dict[str, tuple[str, str, str]] = {
    "github": ("live", "identity, activity, event timestamps", ""),
    "bluesky": ("live", "identity, follower ledger, post activity", ""),
    "letterboxd": ("live", "watch activity, ratings, rewatch flag", "rss only, api is dead"),
    "steam": ("live", "identity, presence, playtime", "fields withheld on private profiles"),
    "reddit": (
        "blocked",
        "post and comment history",
        "www.reddit.com returns 403 to datacenter ips without oauth; needs a registered app or a proxy",
    ),
    "venmo": (
        "unavailable",
        "payment ledger, transaction notes",
        "no public api for new integrations since the 2016 developer shutdown; "
        "public feed default changed to friends-only in may 2026; profile page is client-rendered",
    ),
    "instagram": (
        "unavailable",
        "follower graph, comment history, story activity",
        "no public api for this; logged-out scraping only, which needs a managed provider "
        "(xpoz, hikerapi, bright data) and is out of scope until someone pays for one",
    ),
    "spotify": (
        "needs-key",
        "public playlists, listening telemetry",
        "client-credentials app required; user profile endpoint is inconsistent without user auth",
    ),
    "lastfm": ("needs-key", "scrobble history", "api key required"),
    "tiktok": ("unavailable", "engagement, follows", "no public read api"),
}


def available() -> list[str]:
    return sorted(ADAPTERS)


def collect_all(docket, handle: str, only: list[str] | None = None) -> list[str]:
    """run every adapter that can take this handle. returns the sources tried."""
    tried = []
    for name in available():
        if only and name not in only:
            continue
        adapter = ADAPTERS[name]
        try:
            adapter.collect(docket, handle)
            tried.append(name)
        except Exception as exc:  # an adapter bug must never kill an intake call
            docket.blocked(name, f"adapter error: {exc}")
            tried.append(name)
    return tried
