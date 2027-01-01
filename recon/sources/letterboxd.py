"""letterboxd adapter. rss only, because the api is dead. watch activity with
timestamps is genuinely useful: film logging is a reliable mood and company signal."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from ..net import BROWSER_UA, fetch
from ..signals import CONFIRMED, PARTIAL, Docket, Signal

NAME = "letterboxd"
CAPS = ("identity", "activity")


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def collect(docket: Docket, handle: str) -> None:
    url = f"https://letterboxd.com/{handle}/rss/"
    try:
        raw = fetch(url, ua=BROWSER_UA)
    except Exception as exc:
        docket.blocked(NAME, str(exc), f"https://letterboxd.com/{handle}/")
        return

    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        docket.blocked(NAME, f"bad xml: {exc}", url)
        return

    channel = root.find("channel")
    if channel is None:
        docket.blocked(NAME, "no channel in feed", url)
        return

    title = (channel.findtext("title") or "").strip()
    entries = []
    for item in channel.findall("item"):
        fields: dict[str, str] = {}
        for child in item:
            fields[_local(child.tag)] = (child.text or "").strip()
        entries.append(
            {
                "title": fields.get("title"),
                "watched": fields.get("watchedDate"),
                "rating": fields.get("memberRating"),
                "rewatch": fields.get("rewatch") in ("Yes", "yes", "true", "1"),
                "published": fields.get("pubDate"),
                "link": fields.get("link"),
            }
        )

    if not entries:
        docket.blocked(NAME, "feed returned no entries (private or empty)", url)
        return

    docket.add(
        Signal(
            NAME,
            docket.subject,
            "identity",
            {"handle": handle, "feed_title": title, "entries_sampled": len(entries)},
            f"https://letterboxd.com/{handle}/",
            PARTIAL,
            "rss exists, but letterboxd does not confirm identity ownership",
        )
    )
    docket.add(
        Signal(
            NAME,
            docket.subject,
            "activity",
            {"entries": entries[:20], "entries_sampled": len(entries)},
            f"https://letterboxd.com/{handle}/films/diary/",
            CONFIRMED,
        )
    )
