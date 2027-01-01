"""reddit, through reddit's own free oauth api.

reddit is the one platform here that hands out a real read api for nothing: register a script app at
reddit.com/prefs/apps, take the client id and secret, and client_credentials gets a token that reads
public users, comments and submissions. unauthenticated json gets 403, which is why this adapter sat
as a refusal for so long, but the key is free and takes two minutes.

what it gives: the account block (karma, account age, verified email, mod flags) and recent comments
and submissions with timestamps, which is the best "last active" any of these platforms publish.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from ..signals import CONFIRMED, PARTIAL, Docket, Signal, hours_of

NAME = "reddit"
CAPS = ("identity", "activity")
TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
API = "https://oauth.reddit.com"
WHY_KEYLESS = (
    "REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET are not set: unauthenticated reddit json returns 403, "
    "but a free script app at reddit.com/prefs/apps gives client_credentials reads of public comments"
)
UA = "sleuthbooth/1.0 (osint intake; contact via github.com/tinkrland/sleuthbooth)"


def status() -> tuple[str, str]:
    if all(_creds()):
        return "live", "reddit oauth api, free script app, public comments and submissions"
    return "needs-key", WHY_KEYLESS


def _creds() -> tuple[str, str]:
    ident = os.environ.get("REDDIT_CLIENT_ID", "").strip()
    secret = os.environ.get("REDDIT_CLIENT_SECRET", "").strip()
    return (ident, secret) if ident and secret else ("", "")


def _token(timeout: int = 25) -> str:
    ident, secret = _creds()
    if not ident:
        raise RuntimeError(WHY_KEYLESS)
    basic = base64.b64encode(f"{ident}:{secret}".encode()).decode()
    body = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode()
    request = urllib.request.Request(TOKEN_URL, data=body, method="POST", headers={
        "Authorization": f"Basic {basic}",
        "User-Agent": os.environ.get("REDDIT_USER_AGENT") or UA,
        "Content-Type": "application/x-www-form-urlencoded",
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.load(response)
    token = payload.get("access_token")
    if not token:
        raise RuntimeError(f"reddit refused the credentials: {payload.get('error', 'no token')}")
    return token


def _get(path: str, token: str, timeout: int = 25) -> dict:
    request = urllib.request.Request(f"{API}{path}", headers={
        "Authorization": f"Bearer {token}",
        "User-Agent": os.environ.get("REDDIT_USER_AGENT") or UA,
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _when(created_utc) -> dt.datetime | None:
    try:
        return dt.datetime.fromtimestamp(float(created_utc), tz=dt.timezone.utc)
    except (TypeError, ValueError, OSError):
        return None


def profile_url(handle: str) -> str:
    return f"https://www.reddit.com/user/{handle.strip('@')}"


def collect(docket: Docket, handle: str) -> None:
    handle = handle.strip("@")
    url = profile_url(handle)
    try:
        token = _token()
    except Exception as exc:
        docket.blocked(NAME, str(exc), url)
        return

    try:
        about = (_get(f"/user/{handle}/about", token) or {}).get("data") or {}
    except urllib.error.HTTPError as exc:
        reason = "reddit says the user does not exist" if exc.code == 404 else f"reddit {exc.code}"
        docket.blocked(NAME, reason, url)
        return
    except Exception as exc:
        docket.blocked(NAME, f"reddit about: {type(exc).__name__}", url)
        return

    if not about:
        docket.blocked(NAME, "reddit returned no account for this handle", url)
        return

    created = _when(about.get("created_utc"))
    docket.add(Signal(NAME, docket.subject, "identity", {
        "handle": about.get("name") or handle,
        "id": about.get("id"),
        "karma": (about.get("link_karma") or 0) + (about.get("comment_karma") or 0),
        "link_karma": about.get("link_karma"),
        "comment_karma": about.get("comment_karma"),
        "account_created": created.isoformat(timespec="seconds") if created else None,
        "verified_email": about.get("has_verified_email"),
        "mod": about.get("is_mod"),
        "gold": about.get("is_gold"),
        "over_18": about.get("over_18"),
    }, url, CONFIRMED, "read through reddit's own oauth api, free script app"))

    stamps: list[dt.datetime] = []
    comments: list[dict] = []
    try:
        listing = _get(f"/user/{handle}/comments?limit={_apify_cap()}&sort=new", token)
        for child in (listing.get("data") or {}).get("children") or []:
            data = child.get("data") or {}
            stamp = _when(data.get("created_utc"))
            if stamp:
                stamps.append(stamp)
            comments.append({
                "at": stamp.isoformat(timespec="seconds") if stamp else None,
                "subreddit": data.get("subreddit"),
                "score": data.get("score"),
                "body": (data.get("body") or "")[:180],
                "link": f"https://reddit.com{data.get('permalink', '')}",
            })
    except Exception:
        comments = []

    posts: list[dict] = []
    try:
        listing = _get(f"/user/{handle}/submitted?limit=10&sort=new", token)
        for child in (listing.get("data") or {}).get("children") or []:
            data = child.get("data") or {}
            stamp = _when(data.get("created_utc"))
            if stamp:
                stamps.append(stamp)
            posts.append({
                "at": stamp.isoformat(timespec="seconds") if stamp else None,
                "subreddit": data.get("subreddit"),
                "score": data.get("score"),
                "title": (data.get("title") or "")[:140],
            })
    except Exception:
        posts = []

    docket.add(Signal(NAME, docket.subject, "activity", {
        "comments_sampled": len(comments),
        "posts_sampled": len(posts),
        "last_activity": max(stamps).isoformat(timespec="seconds") if stamps else None,
        "recent_comments": comments[:12],
        "recent_posts": posts[:10],
        **hours_of(stamps),
    }, url, CONFIRMED if stamps else PARTIAL,
        "newest comment or submission is the closest reddit gets to a last-seen"))


def _apify_cap() -> int:
    """reddit's own api has no price, but it does have a rate limit, so keep the sample small."""
    try:
        return max(1, min(100, int(os.environ.get("SLEUTH_REDDIT_MAX_ITEMS", "25"))))
    except ValueError:
        return 25
