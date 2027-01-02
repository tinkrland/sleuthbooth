"""discord, through the one public route that exists: lanyard.

discord itself publishes no presence. a stranger cannot see that you are playing something, and no
api answers "what is this id doing": presence lives on the gateway, and reaching it needs either a
bot installed in the same guild or a user token, which is against the terms and not something this
desk will do. that is why the profile-lookup services (cord.cat, osintcat, osint.ly) can resolve a
snowflake to a username, an avatar and a creation date, and still cannot tell you what he is playing.

lanyard is the exception, and it is opt-in: someone who joined lanyard's public server has their own
presence republished at api.lanyard.rest, keylessly. for that person this reads status, the current
activity (a game, or a linked twitch/youtube stream), the spotify track, and which devices are
online. for everyone else it answers user_not_monitored, which is not "offline".

guild widgets are the other public door and a narrow one: /guilds/{id}/widget.json lists online
members with their game, but discord anonymises the ids (0, 1, 2...) and truncates the names, so a
widget can describe a room and cannot confirm a person.
"""

from __future__ import annotations

import datetime as dt

from .. import net, watchlist
from ..signals import CONFIRMED, PARTIAL, Docket, Signal

NAME = "discord"
METERED = False
CAPS = ("identity", "activity")
LANYARD = "https://api.lanyard.rest/v1/users"
WIDGET = "https://discord.com/api/guilds"
EPOCH_MS = 1420070400000  # discord's own epoch, 2015-01-01
WHY = (
    "discord publishes no presence: this reads lanyard, which only answers for someone who joined "
    "its public server, and a guild widget anonymises ids so it cannot confirm a person"
)


def status() -> tuple[str, str]:
    return "live", "opt-in presence via lanyard (status, activity, spotify, device); nobody else is visible"


def snowflake_created(discord_id: str) -> str | None:
    """a snowflake carries its own creation time, which is the one fact any id lookup can prove."""
    try:
        stamp = (int(discord_id) >> 22) + EPOCH_MS
    except (TypeError, ValueError):
        return None
    return dt.datetime.fromtimestamp(stamp / 1000, dt.timezone.utc).isoformat(timespec="seconds")


def _activity(raw: dict) -> dict:
    return {
        "name": raw.get("name"),
        "type": raw.get("type"),
        "state": raw.get("state"),
        "details": raw.get("details"),
        "url": raw.get("url"),
        "since": raw.get("timestamps", {}).get("start") if isinstance(raw.get("timestamps"), dict) else None,
    }


def lookup(discord_id: str) -> dict:
    """lanyard's view of one id. raises when the id is not monitored, which is not a quiet zero."""
    discord_id = str(discord_id).strip()
    if not discord_id.isdigit():
        raise RuntimeError(
            "lanyard is keyed by the numeric snowflake, and discord has no public username-to-id "
            "route, so supply the id (from a shared server, or a lookup site) rather than a name"
        )
    payload = net.fetch(f"{LANYARD}/{discord_id}", as_json=True) or {}
    if not payload.get("success"):
        error = (payload.get("error") or {}).get("message") or "not monitored"
        raise RuntimeError(error)
    data = payload.get("data") or {}
    user = data.get("discord_user") or {}
    avatar = user.get("avatar")
    return {
        "id": user.get("id") or discord_id,
        "username": user.get("username"),
        "display_name": user.get("global_name"),
        "avatar": (f"https://cdn.discordapp.com/avatars/{user.get('id')}/{avatar}.png"
                   if avatar and user.get("id") else None),
        "created_at": snowflake_created(user.get("id") or discord_id),
        "status": data.get("discord_status"),
        "devices": [name for name in ("web", "desktop", "mobile", "embedded", "vr")
                    if data.get(f"active_on_discord_{name}")],
        "activities": [_activity(a) for a in (data.get("activities") or [])],
        "spotify": ({"track": (data.get("spotify") or {}).get("song"),
                     "artist": (data.get("spotify") or {}).get("artist"),
                     "album": (data.get("spotify") or {}).get("album")}
                    if data.get("listening_to_spotify") else None),
        "url": f"https://discord.com/users/{user.get('id') or discord_id}",
    }


def widget(guild_id: str) -> dict:
    """what a public guild widget can and cannot say. anonymous by design, so it names no one."""
    payload = net.fetch(f"{WIDGET}/{str(guild_id).strip()}/widget.json", as_json=True) or {}
    members = payload.get("members") or []
    games = sorted({m.get("game", {}).get("name") for m in members if isinstance(m.get("game"), dict)})
    return {
        "guild": payload.get("name"),
        "online": len(members),
        "presence_count": payload.get("presence_count"),
        "games_being_played": [g for g in games if g],
        "identifies_a_person": False,
        "note": "widget ids are anonymised and names truncated, so this describes a room, not a member",
    }


def collect(docket: Docket, handle: str, quiet_since: str | None = None) -> None:
    discord_id = str(handle).strip().lstrip("@")
    url = f"https://discord.com/users/{discord_id}"
    try:
        profile = lookup(discord_id)
    except Exception as exc:
        docket.blocked(NAME, f"{exc}; {WHY}", url)
        return

    docket.add(Signal(NAME, docket.subject, "identity", profile, profile["url"], CONFIRMED,
                      "opt-in public presence via lanyard; creation date from the snowflake itself"))

    texts = [a.get("name") for a in profile["activities"]]
    texts += [a.get("state") for a in profile["activities"]]
    texts += [a.get("details") for a in profile["activities"]]
    if profile["spotify"]:
        texts += [profile["spotify"].get("track"), profile["spotify"].get("artist")]
    hits = watchlist.scan(texts=[t for t in texts if t])

    observed = {
        "status": profile["status"],
        "devices": profile["devices"],
        "activities": profile["activities"],
        "spotify": profile["spotify"],
    }
    if quiet_since:
        observed["quiet_since"] = quiet_since
        observed["online_at_check"] = profile["status"] in ("online", "idle", "dnd")
    if hits:
        observed["watchlist"] = hits
    docket.add(Signal(NAME, docket.subject, "activity", observed, profile["url"],
                      CONFIRMED if profile["status"] != "offline" else PARTIAL,
                      "presence is opt-in through lanyard; a 404 means not monitored, never offline"))
