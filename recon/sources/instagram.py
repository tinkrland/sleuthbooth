"""instagram, through the one route that exists: a metered apify actor.

there is no public read api. a logged-out scrape of instagram.com is a captcha wall, and the
"free" libraries that pretend otherwise break weekly. so this adapter is explicit about what it
is: `apify/instagram-scraper` at $0.0023 per item, capped by `SLEUTH_APIFY_MAX_ITEMS`.

what it gives: the profile block (bio, links, follower count, business flag, public-story flag)
and recent posts with timestamps and engagement. what it does not give: who he follows, who he
dms, or anything behind a private account, because none of that is public even to a scraper.
"""

from __future__ import annotations

import datetime as dt
import os

from .. import ocr
from ..signals import CONFIRMED, PARTIAL, Docket, Signal, hours_of
from . import _apify

NAME = "instagram"
METERED = True  # costs money per item: never runs unless asked for
CAPS = ("identity", "activity")
ACTOR = "apify~instagram-scraper"
PRICE = "$0.0023 per item"
WHY_KEYLESS = (
    "APIFY_API_TOKEN is not set: instagram has no public read api, so the only route is the "
    f"managed apify actor {ACTOR.replace('~', '/')} at {PRICE}"
)


def status() -> tuple[str, str]:
    if os.environ.get("APIFY_API_TOKEN", "").strip():
        return "live", f"managed apify route, {PRICE}, capped at {_apify.max_items()} items"
    return "needs-key", WHY_KEYLESS


def profile_url(handle: str) -> str:
    return f"https://www.instagram.com/{handle.strip('@')}/"


def lookup(handle: str) -> dict:
    """the profile block alone. raises when the key is missing, like every other adapter."""
    handle = handle.strip("@")
    items, _ = _apify.run(ACTOR, {"directUrls": [profile_url(handle)], "resultsType": "details",
                                  "resultsLimit": 1})
    if not items:
        raise RuntimeError("apify returned no profile")
    item = items[0]
    return {
        "handle": item.get("username") or handle,
        "full_name": item.get("fullName"),
        "bio": item.get("biography"),
        "followers": item.get("followersCount"),
        "following": item.get("followsCount"),
        "posts": item.get("postsCount"),
        "links": [u.get("url") or u.get("lynx_url") for u in (item.get("externalUrls") or [])],
        "business": item.get("isBusinessAccount"),
        "public_story": item.get("hasPublicStory"),
    }


def collect(docket: Docket, handle: str) -> None:
    handle = handle.strip("@")
    url = profile_url(handle)
    try:
        profile = lookup(handle)
    except _apify.MissingKey:
        docket.blocked(NAME, WHY_KEYLESS, url)
        return
    except Exception as exc:
        docket.blocked(NAME, str(exc), url)
        return

    docket.add(Signal(NAME, docket.subject, "identity", profile, url, CONFIRMED,
                      f"read through {ACTOR.replace('~', '/')}, {PRICE}"))

    try:
        posts, spend = _apify.run(ACTOR, {"directUrls": [url], "resultsType": "posts",
                                          "resultsLimit": _apify.max_items()})
    except Exception as exc:
        docket.blocked(NAME, f"posts: {exc}", url)
        return

    stamps: list[dt.datetime] = []
    recent: list[dict] = []
    for post in posts:
        stamp = None
        raw = post.get("timestamp")
        if raw:
            try:
                stamp = dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                stamps.append(stamp)
            except ValueError:
                pass
        recent.append({
            "at": stamp.isoformat(timespec="seconds") if stamp else raw,
            "type": post.get("type"),
            "likes": post.get("likesCount"),
            "comments": post.get("commentsCount"),
            "caption": (post.get("caption") or "")[:180],
            "media_url": post.get("displayUrl") or ((post.get("images") or [None])[0]),
            # the thumbnail is the first frame of a reel, which is usually the least interesting one
            "video_url": post.get("videoUrl") or post.get("video_url"),
            "pinned": post.get("isPinned"),
            "tagged": [t.get("username") for t in (post.get("taggedUsers") or [])][:6],
        })

    # the account name says little about a meme and nothing about a repost, so the pixels are read:
    # on-image text is matched against the watchlist the same way a caption is, and it is labelled
    # as on-image text so the two voices never get confused in a report.
    read = ocr.scan(recent, limit=int(os.environ.get("SLEUTH_OCR_MAX_ITEMS", "6") or 6))
    # matched on the media url rather than the timestamp, because a post without a parseable
    # timestamp still has a picture and the picture is the point.
    by_url = {item.get("url"): item.get("text") for item in read.get("texts") or [] if item.get("url")}
    for post in recent:
        text = by_url.get(post.get("video_url")) or by_url.get(post.get("media_url"))
        if text:
            post["media_text"] = text

    observed = {"posts_sampled": len(posts), "recent": recent[:12], **hours_of(stamps),
                "ocr": {"route": read.get("route"), "checked": read.get("checked"),
                        "found": read.get("found"), "refusals": (read.get("refusals") or [])[:3]}}
    if read.get("texts"):
        observed["media_text"] = [t["text"] for t in read["texts"]]
    note = _apify.spend(ACTOR, len(posts))
    note += (f"; on-image text: {read.get('found')}/{read.get('checked')} read via {read.get('route')}"
             if read.get("route") else f"; on-image text not read: {(read.get('refusals') or ['no route'])[0]}")
    docket.add(Signal(NAME, docket.subject, "activity", observed, url,
                      CONFIRMED if stamps else PARTIAL, note))

    # tagged posts are other people's pictures of him, and they are a pivot rather than a transcript.
    # a man rarely curates his own grid, so his newest and cleanest photos are usually the ones friends
    # posted at a wedding, a night out or a group trip, and those are the exact candid shots he crops
    # for hinge or tinder. so the urls leave here as reverse-image candidates with the tagger, the date
    # and the place attached, and nothing is read out of the pixels: a friend's caption says what she
    # thought of the evening, never what he is doing on a dating app.
    tagged: list[dict] = []
    tagged_note = ""
    try:
        tagged, _ = _apify.run(ACTOR, {"directUrls": [url], "resultsType": "tagged",
                                       "resultsLimit": _apify.max_items()})
    except Exception as exc:  # noqa: BLE001 - one input shape failing is not a case failure
        tagged_note = f"tagged posts not read: {exc}"
    tagged_recent: list[dict] = []
    for post in tagged or []:
        media = post.get("displayUrl") or ((post.get("images") or [None])[0])
        tagged_recent.append({
            "at": post.get("timestamp"),
            "by": post.get("ownerUsername") or post.get("username"),
            "caption": (post.get("caption") or "")[:180],
            "media_url": media,
            "video_url": post.get("videoUrl"),
            "location": post.get("locationName") or post.get("location"),
            "likes": post.get("likesCount"),
        })
    pivots = [{"media_url": t["media_url"], "video_url": t.get("video_url"), "at": t["at"],
               "by": t["by"], "location": t.get("location"),
               "why": "candidate for reverse image search against a dating profile photo"}
              for t in tagged_recent if t["media_url"] or t.get("video_url")]
    taggers = sorted({t["by"] for t in tagged_recent if t.get("by")})
    docket.add(Signal(NAME, docket.subject, "activity",
                      {"tagged_sampled": len(tagged_recent), "tagged_recent": tagged_recent[:8],
                       "taggers": taggers[:12], "reverse_image_candidates": pivots[:8]},
                      url, CONFIRMED if tagged_recent else PARTIAL,
                      "; ".join(x for x in (
                          f"{len(tagged_recent)} post(s) tagging him, by {', '.join(taggers[:4])}"
                          if tagged_recent else tagged_note or "no tagged posts returned",
                          "tagged media is a pivot, not a transcript: the candid shot is the one he "
                          "crops for a dating profile, so these urls go to reverse image search and "
                          "are never OCR'd",
                      ) if x)))
