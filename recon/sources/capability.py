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
    "adult": (
        "live",
        "handle edge on adult tube and cam sites",
        "registration only: a hit proves the handle is registered and never that he logged in, paid "
        "or watched. several of these sites answer an age gate or a login wall from a datacenter ip, "
        "so a miss is unverified rather than a clean history",
    ),
    "whatsapp": (
        "unavailable",
        "—",
        "no public presence, last-seen or location surface: whatsapp exposes nothing about a number "
        "without the subject's own device, and a linked-device check needs their code",
    ),
    "apple_location": (
        "unavailable",
        "—",
        "find my and apple's location sharing are account-to-account: a share is visible to the "
        "people he shared it with, never publicly, so there is no route to it from outside",
    ),
    "snapmap": (
        "unavailable",
        "—",
        "snap map location is shared only with friends he added. the public scraper returns profile "
        "and spotlights, never location, and the friends-only snap score stays partial",
    ),
    "linkedin": (
        "needs-key",
        "identity anchor from a caller-supplied profile",
        "no keyless scrape. a caller-supplied linkedin url, or a full name plus city matched to his "
        "linktree or instagram, is filed as a verified pin for his real name, employer and school, "
        "which is what makes fuzzy handle matching safe afterwards",
    ),
    "reverse_image": (
        "needs-key",
        "—",
        "no keyless reverse image api: tineye, yandex and lens need a browser session or a paid key. "
        "the input is a caller-supplied solo photo, and a hit is a candidate to pin, not a match",
    ),
    "archive": (
        "live",
        "deleted or archived posts recovered from public dumps",
        "keyless: the internet archive's cdx capture index and the pullpush reddit archive. a dump "
        "only holds what was crawled before deletion, so a post removed before any capture is not "
        "recoverable, and an archived item counts as deleted only once reddit oauth can be asked "
        "whether its id still resolves",
    ),
    "twitch": (
        "live",
        "channel profile, live state, category, tags",
        "keyless through the public web graphql endpoint, no token. what it cannot give is a viewer: "
        "twitch publishes no watch history, no follow list for anyone but the token holder, and no "
        "viewer list, so 'he was watching X' has no route here and only his own channel is a statement",
    ),
    "discord": (
        "live",
        "opt-in presence: status, current activity, spotify track, devices",
        "discord itself publishes no presence: presence lives on the gateway, and reaching it needs a "
        "bot in the same guild or a user token, which is against the terms. so this reads lanyard, "
        "which answers only for someone who joined its public server, and a 404 there means not "
        "monitored rather than offline. a linked twitch or youtube shows up as a streaming activity, "
        "never as watch history, and guild widgets anonymise ids so they describe a room, not a person",
    ),
    "statsfm": (
        "live",
        "recent spotify streams with utc end times, top artists",
        "public stats.fm profile only, and keyless: someone who never linked their listening "
        "account there has no profile, which is absence of opt-in and not evidence. this is the "
        "third clock stage 3 wanted, without spotify keys. it exposes no follower counts "
        "(followers/following endpoints 404, no follower field on the profile), so a follower jump "
        "still needs spotify's own api",
    ),
    "lastfm": (
        "needs-key",
        "profile totals, top artists and albums, scrobbling-since",
        "last.fm's own api is free but needs a key, and its html returns 403 to datacenter ips "
        "(/user/rj, 424-byte body, 2027-01-02). the route is the metered apify actor "
        "memo23/lastfm-scraper at $0.0005 per run plus a per-item charge, which needs "
        "APIFY_API_TOKEN. it returns profile, top albums and top tracks only: three input shapes "
        "(user mode, recent_tracks section, library url) all came back without a recent-track row, "
        "so the scrobble clock stage 3 wanted is still missing and needs a free api key instead",
    ),
    "reddit": (
        "needs-key",
        "account block, comments, submissions, last activity",
        "unauthenticated reddit json returns 403 to datacenter ips, but reddit's own oauth api is free: "
        "a script app at reddit.com/prefs/apps gives client_credentials reads of public comments. needs "
        "REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET",
    ),
    "audible": (
        "unavailable",
        "nothing public",
        "audible publishes no listening history, no library and no per-user api at all; amazon keeps "
        "it behind an account session, so there is no public read to wire and no follower or review "
        "surface that would stand in for one",
    ),
    "podcasts": (
        "unavailable",
        "nothing public",
        "podcast listening is private by design: apple podcasts, pocket casts and overcast expose no "
        "per-user activity, spotify publishes no listening history, and stats.fm's streams carry music "
        "only (no episode fields). the one public surface spotify does have is a saved episode inside "
        "a public playlist, which the spotify worker now reads as podcast_playlist (show, publisher, "
        "added_at) once its key exists; a played-but-never-saved episode leaves nothing. a podcast "
        "appearance is covered separately by querit's web mentions",
    ),
    "venmo": (
        "unavailable",
        "—",
        "no public feed. a transaction is visible to his friends on the app, so the only routes are a mutual friend reading it or a screenshot the caller supplies, and neither is public data we can verify"
        "default changed to friends-only in may 2026; the profile page is client-rendered, so "
        "there is no honest route to a payment ledger",
    ),
    "instagram": (
        "needs-key",
        "profile, posts, engagement",
        "no public read api. the only route is the metered apify actor apify/instagram-scraper at "
        "$0.0023 per item, which needs APIFY_API_TOKEN",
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
        "needs-key",
        "profile, posts, replies, reposts, last post",
        "no free read api: v2 free allows writing and almost no reading, basic reads start at $200 a "
        "month. the route is the metered apify actor apidojo/tweet-scraper at $0.0001 per tweet, which "
        "needs APIFY_API_TOKEN. likes he made are not public on any plan",
    ),
    "snapchat": (
        "needs-key",
        "public profile, public stories, snap-count delta between checks",
        "no public api for accounts at all. the route is the metered apify actor "
        "tri_angle/snapchat-scraper at $0.005 per profile, which needs APIFY_API_TOKEN, and it reads "
        "the public add page only. the reading that matters is a difference: story snap count, "
        "spotlight count and views are stored per handle (recon/counters.py) and the second check says "
        "whether they moved while he was supposedly quiet. the snap score beside his name is friend-only",
    ),
    "imessage": (
        "unavailable",
        "nothing remote",
        "there is no last-seen to read: read receipts are per-conversation and end-to-end encrypted, "
        "apple publishes no status endpoint, and no proxy exists. the only route is a chat.db export "
        "the caller owns, which recon/sources/imessage.py parses for the newest message per handle",
    ),
    "manual": (
        "live",
        "caller-supplied screenshots, handles, dates and times",
        "reachable and never verified: the desk files what the caller reports, attributes it to them, "
        "and the report labels it caller-supplied. a filed screenshot is not an understood one unless "
        "a vision model is configured",
    ),
}
