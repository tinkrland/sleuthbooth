"""twitch, keyless through the web player's own graphql endpoint.

twitch's helix api wants a client id and a token, and even then it will not tell you what a person
watches: follows are not public, watch history is not public, and the viewer list of a channel is
not in any api. what the public graphql endpoint answers, with the site's own web client id and no
token at all, is the channel: created date, bio, follower count, partner status, and whether it is
live right now with a category, a title and tags.

so this reads a channel, not a viewer. for the manosphere question that means the subject's own
channel is checkable (a red-pill tag on a live stream is a public statement) and a watchlist
channel's live state is checkable, while "he was watching" stays refused with a reason.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from .. import net, watchlist
from ..signals import CONFIRMED, PARTIAL, Docket, Signal

NAME = "twitch"
METERED = False
CAPS = ("identity", "activity", "taste")
GQL = "https://gql.twitch.tv/gql"
CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"  # the public web player's own client id, not a secret
WHY = "twitch publishes channels, never viewers: follows, watch history and viewer lists are not public"

QUERY = (
    "query($login:String!){user(login:$login){id login displayName createdAt description "
    "followers{totalCount} roles{isPartner isAffiliate} "
    "stream{id viewersCount title game{name} tags{localizedName}}}}"
)


def status() -> tuple[str, str]:
    return "live", "keyless graphql: channel profile, live state, category and tags; viewers stay refused"


def profile_url(handle: str) -> str:
    return f"https://www.twitch.tv/{handle.strip('@').lower()}"


def _post(login: str) -> dict:
    body = json.dumps({"query": QUERY, "variables": {"login": login}}).encode()
    req = urllib.request.Request(
        GQL, data=body,
        headers={"Client-Id": CLIENT_ID, "Content-Type": "application/json", "User-Agent": net.BROWSER_UA},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.load(resp)
    if payload.get("errors"):
        raise RuntimeError(str(payload["errors"])[:200])
    return ((payload.get("data") or {}).get("user") or {})


def lookup(handle: str) -> dict:
    login = handle.strip("@").lower()
    user = _post(login)
    if not user.get("id"):
        raise RuntimeError("twitch has no channel with that login")
    stream = user.get("stream") or {}
    roles = user.get("roles") or {}
    return {
        "login": user.get("login"),
        "display_name": user.get("displayName"),
        "id": user.get("id"),
        "created_at": user.get("createdAt"),
        "description": user.get("description"),
        "followers": (user.get("followers") or {}).get("totalCount"),
        "partner": roles.get("isPartner"),
        "affiliate": roles.get("isAffiliate"),
        "live": bool(stream),
        "game": ((stream.get("game") or {}).get("name")),
        "title": stream.get("title"),
        "viewers": stream.get("viewersCount"),
        "tags": [t.get("localizedName") for t in (stream.get("tags") or [])],
        "url": profile_url(login),
    }


def collect(docket: Docket, handle: str, quiet_since: str | None = None) -> None:
    login = handle.strip("@").lower()
    url = profile_url(login)
    try:
        channel = lookup(login)
    except Exception as exc:
        docket.blocked(NAME, f"{exc}; {WHY}", url)
        return

    docket.add(Signal(NAME, docket.subject, "identity", channel, url, CONFIRMED,
                      "public graphql read, no token"))

    hits = watchlist.scan(logins=[login],
                          texts=[channel.get("description"), channel.get("game"), channel.get("title"),
                                 " ".join(t for t in (channel.get("tags") or []) if t)])
    observed = {
        "live": channel["live"], "game": channel["game"], "title": channel["title"],
        "viewers": channel["viewers"], "tags": channel["tags"],
        "followers": channel["followers"],
    }
    if quiet_since:
        observed["quiet_since"] = quiet_since
    if hits:
        observed["watchlist"] = hits
    docket.add(Signal(NAME, docket.subject, "activity", observed, url,
                      CONFIRMED if channel["live"] else PARTIAL,
                      "a live channel is a public statement; what he watches is not published by twitch"))
