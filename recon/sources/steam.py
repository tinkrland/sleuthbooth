"""steam adapter. public xml profile, plus playtime when the profile is open.
online state and playtime are the closest thing to a live presence feed."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from ..net import BROWSER_UA, fetch
from ..signals import CONFIRMED, PARTIAL, Docket, Signal

NAME = "steam"
CAPS = ("identity", "activity")


def collect(docket: Docket, handle: str) -> None:
    url = f"https://steamcommunity.com/id/{handle}/?xml=1"
    try:
        raw = fetch(url, ua=BROWSER_UA)
    except Exception as exc:
        docket.blocked(NAME, str(exc), f"https://steamcommunity.com/id/{handle}")
        return

    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        docket.blocked(NAME, f"bad xml: {exc}", url)
        return

    def text(tag: str) -> str | None:
        node = root.find(tag)
        return (node.text or "").strip() if node is not None and node.text else None

    privacy = text("privacyState")
    docket.add(
        Signal(
            NAME,
            docket.subject,
            "identity",
            {
                "vanity": handle,
                "steam_id": text("steamID"),
                "steam_id64": text("steamID64"),
                "online_state": text("onlineState"),
                "state_message": text("stateMessage"),
                "privacy": privacy,
                "member_since": text("memberSince"),
                "location": text("location"),
                "real_name": text("realname"),
            },
            f"https://steamcommunity.com/id/{handle}",
            CONFIRMED if privacy == "public" else PARTIAL,
            "" if privacy == "public" else f"profile is {privacy}, most fields withheld",
        )
    )

    if privacy != "public":
        return

    try:
        games_raw = fetch(f"https://steamcommunity.com/id/{handle}/games?xml=1", ua=BROWSER_UA)
        games_root = ET.fromstring(games_raw)
    except Exception:
        return

    played = []
    for game in games_root.findall("games/game"):
        played.append(
            {
                "name": (game.findtext("name") or "").strip(),
                "hours": (game.findtext("hoursLast2Weeks") or "").strip() or None,
                "hours_total": (game.findtext("hoursOnRecord") or "").strip() or None,
            }
        )
    if played:
        docket.add(
            Signal(
                NAME,
                docket.subject,
                "activity",
                {"games": played[:15], "games_sampled": len(played)},
                f"https://steamcommunity.com/id/{handle}/games?tab=all",
                CONFIRMED,
            )
        )
