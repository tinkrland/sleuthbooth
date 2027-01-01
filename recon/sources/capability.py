"""the capability matrix: what the desk can reach, what it only pretends to.

one table, in one module, because it is the honest part of this repo. every entry marked
unavailable carries a verified reason, and a receptionist that bluffs about its tools is
worse than no receptionist at all.

the adapters and the skeletons both read their status from here, so a skeleton cannot drift
into claiming it works, and the api can report a source that was never looked at instead of
leaving the caller to infer it from silence.
"""

from __future__ import annotations

# source -> (status, what it gives, why not)
CAPABILITY: dict[str, tuple[str, str, str]] = {
    "github": ("live", "identity, activity, event timestamps", ""),
    "bluesky": ("live", "identity, follower ledger, post activity", ""),
    "letterboxd": ("live", "watch activity, ratings, rewatch flag", "rss only, api is dead"),
    "steam": ("live", "identity, presence, playtime", "fields withheld on private profiles"),
    "ghunt": (
        "needs-key",
        "google account presence, gaia id, container list",
        "needs an authenticated google session (GHUNT_CREDS_B64 or GHUNT_CREDS_FILE); "
        "the desk never logs in as anyone, so it stays dormant until an operator hands one over",
    ),
    "spotify": (
        "needs-key",
        "public playlists, listening telemetry",
        "client-credentials app required; user profile endpoint is inconsistent without user auth",
    ),
    "lastfm": (
        "needs-key",
        "scrobble history, exact to the minute",
        "api key required; it would be a third clock for stage 3",
    ),
    "reddit": (
        "blocked",
        "post and comment history",
        "www.reddit.com returns 403 to datacenter ips without oauth; needs a registered app or a proxy",
    ),
    "venmo": (
        "unavailable",
        "payment ledger, transaction notes",
        "no public api for new integrations since the 2016 developer shutdown; the public feed "
        "default changed to friends-only in may 2026; the profile page is client-rendered, so "
        "there is no honest route to a payment ledger",
    ),
    "instagram": (
        "unavailable",
        "follower graph, comment history, story activity",
        "no public read api for this; logged-out scraping only, which needs a managed provider "
        "(xpoz, hikerapi, bright data) and a legal position nobody here has taken",
    ),
    "tiktok": (
        "needs-key",
        "profile, videos, engagement",
        "no public read api. the only route is the metered apify actor "
        "clockworks/free-tiktok-scraper at $0.004 per item, which needs APIFY_API_TOKEN",
    ),
    "querit": (
        "needs-key",
        "web mentions",
        "QUERIT_API_KEY is not set: a search index is how a handle we cannot read still leaves a "
        "trace, because a hit proves a page exists even when the platform will not open it",
    ),
    "x": (
        "unavailable",
        "like history, replies, follows",
        "no public read api since the free tier was withdrawn: likes and replies need an authenticated "
        "app per account, and a login is where the legal position gets bad",
    ),
    "manual": (
        "live",
        "caller-supplied screenshots, handles, dates and times",
        "reachable and never verified: the desk files what the caller reports, attributes it to them, "
        "and the report labels it caller-supplied. a filed screenshot is not an understood one unless "
        "a vision model is configured",
    ),
}
