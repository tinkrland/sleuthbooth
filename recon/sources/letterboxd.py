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


def fetch_entries(handle: str) -> tuple[str, list[dict]]:
    """parse a public rss feed into watch entries. raises on network or xml failure."""
    url = f"https://letterboxd.com/{handle}/rss/"
    raw = fetch(url, ua=BROWSER_UA)
    root = ET.fromstring(raw)
    channel = root.find("channel")
    if channel is None:
        raise ValueError("no channel in feed")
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
    return title, entries


def collect(docket: Docket, handle: str) -> None:
    url = f"https://letterboxd.com/{handle}/rss/"
    try:
        title, entries = fetch_entries(handle)
    except Exception as exc:
        docket.blocked(NAME, str(exc), f"https://letterboxd.com/{handle}/")
        return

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
