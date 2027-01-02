"""the posts that are gone from the timeline but not from the internet.

a deleted post is the interesting one. it was written when nobody was watching, then removed when
somebody was, and the removal is itself a fact: it says he remembers the account exists. two public
dumps keep that text without asking anyone's permission, and neither costs money:

  wayback   the internet archive's cdx index lists every capture of a profile url, so the earliest
            and latest snapshots of twitter.com/{handle} and reddit.com/user/{handle} are dated
            without loading a single page. an old capture can hold posts that no longer exist.
  pullpush  a reddit archive that kept comments and submissions before they were removed. searching
            by author returns the body text, the subreddit and the minute it was posted, including
            items that now read [deleted] or [removed] on reddit itself.

what this cannot do is prove a specific archived item was deleted, unless reddit oauth is configured
to ask reddit whether that id still resolves. so the signal says what it is: text recovered from a
dump, with the date, and whether the removal was confirmed or only possible.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

from .. import net
from ..signals import CONFIRMED, PARTIAL, Docket, Signal

NAME = "archive"
METERED = False
CAPS = ("activity", "history")
WAYBACK = "https://web.archive.org/cdx/search/cdx"
PULLPUSH = "https://api.pullpush.io/reddit/search"
WHY = ("public dumps only: the internet archive's capture index and the pullpush reddit archive. "
       "a dump holds what was crawled, so a post deleted before any crawl is not recoverable here")
TOMBSTONES = ("[deleted]", "[removed]")
MAX_ITEMS = 25


def status() -> tuple[str, str]:
    return "live", "keyless wayback captures + pullpush reddit archive; deletion confirmed only with reddit oauth"


def _get(url: str, timeout: int = 25):
    req = urllib.request.Request(url, headers={"User-Agent": net.BROWSER_UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace") or "null")


def captures(host: str, handle: str, limit: int = 40) -> dict:
    """when the archive last looked at a profile, and how often.

    the wildcard form (host/handle/status/*) lists individual posts but the archive answers it
    unevenly, so the profile capture is the dependable read and the post list is best effort.
    """
    handle = handle.strip("@")
    query = urllib.parse.urlencode({
        "url": f"{host}/{handle}", "output": "json", "limit": limit,
        "collapse": "timestamp:6", "filter": "statuscode:200",
        "fl": "timestamp,original,statuscode",
    })
    rows = _get(f"{WAYBACK}?{query}") or []
    if not rows or len(rows) < 2:
        return {"host": host, "captures": 0, "first": None, "last": None, "url": f"https://{host}/{handle}"}
    stamps = [r[0] for r in rows[1:] if r and r[0]]
    return {
        "host": host,
        "captures": len(stamps),
        "first": stamps[0] if stamps else None,
        "last": stamps[-1] if stamps else None,
        "url": f"https://{host}/{handle}",
        "oldest_capture_url": (f"https://web.archive.org/web/{stamps[0]}/https://{host}/{handle}"
                               if stamps else None),
    }


def dumped(handle: str, size: int = MAX_ITEMS, kind: str = "comment") -> dict:
    """what the reddit dump kept of this author, newest first, tombstones included."""
    query = urllib.parse.urlencode({"author": handle.strip("@"), "size": size, "sort": "desc"})
    payload = _get(f"{PULLPUSH}/{kind}/?{query}") or {}
    items = payload.get("data") or []
    kept = []
    for item in items:
        body = str(item.get("body") or item.get("selftext") or "")
        kept.append({
            "id": item.get("id"),
            "at": item.get("created_utc"),
            "subreddit": item.get("subreddit"),
            "score": item.get("score") or item.get("ups"),
            "tombstone": body.strip().lower() in TOMBSTONES,
            "text": " ".join(body.split())[:280],
            "url": (f"https://reddit.com/comments/{str(item.get('link_id') or '').replace('t3_', '')}/"
                    f"_/{item.get('id')}" if item.get("link_id") else None),
        })
    return {"kind": kind, "items": kept, "count": len(kept),
            "tombstones": sum(1 for i in kept if i["tombstone"]),
            "subreddits": sorted({i["subreddit"] for i in kept if i.get("subreddit")})}


def collect(docket: Docket, handle: str, quiet_since: str | None = None) -> None:
    handle = handle.strip("@")
    url = f"https://web.archive.org/web/*/{handle}"
    captures_seen = []
    for host in ("twitter.com", "x.com", "reddit.com/user"):
        try:
            seen = captures(host, handle)
        except Exception:  # noqa: BLE001 - the archive is flaky by nature, not a case failure
            continue
        if seen.get("captures"):
            captures_seen.append(seen)
    try:
        reddit_dump = dumped(handle)
    except Exception:  # noqa: BLE001 - an empty dump is not the same as a clean history
        reddit_dump = None

    if not captures_seen and not (reddit_dump or {}).get("count"):
        docket.blocked(NAME, f"nothing archived under this handle; {WHY}", url)
        return

    observed = {"captures": captures_seen}
    if reddit_dump:
        observed["reddit_dump"] = reddit_dump
        # the dump carries bodies reddit no longer serves, so anything it kept is evidence of what
        # was said even when the live thread now reads [deleted]
        deleted = [i for i in reddit_dump["items"] if i["tombstone"]]
        if deleted:
            observed["tombstoned_in_dump"] = len(deleted)
    docket.add(Signal(NAME, docket.subject, "history", observed, url, PARTIAL,
                      "recovered from public dumps; a capture proves it existed, and deletion is "
                      "confirmed only when reddit oauth can be asked about the id"))
