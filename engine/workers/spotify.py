"""worker_spotify: public playlist telemetry, and the truth about what is reachable.

client credentials get us public playlists and their added_at timestamps. they do not
get us a user's follower list, a user's private listening, or a profile that the user
has not made public. the worker says which of those it hit instead of guessing.
"""

from __future__ import annotations

import datetime as dt
import json
import urllib.parse
import urllib.request

from .. import config
from ..schemas import Entity, Signal, SourceAuditEntry

TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"


def _token() -> tuple[str | None, str]:
    if not (config.SPOTIFY_CLIENT_ID and config.SPOTIFY_CLIENT_SECRET):
        return None, "no SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET in env"
    body = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode()
    auth = f"{config.SPOTIFY_CLIENT_ID}:{config.SPOTIFY_CLIENT_SECRET}"
    import base64

    req = urllib.request.Request(
        TOKEN_URL,
        data=body,
        headers={
            "Authorization": "Basic " + base64.b64encode(auth.encode()).decode(),
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.load(resp).get("access_token"), ""
    except Exception as exc:
        return None, f"token request failed: {exc}"


def _get(token: str, path: str) -> tuple[dict | None, str]:
    req = urllib.request.Request(f"{API}{path}", headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.load(resp), ""
    except Exception as exc:
        return None, str(exc)[:200]


def _hour(iso: str | None) -> int | None:
    if not iso:
        return None
    try:
        return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).hour
    except ValueError:
        return None


def playlist_telemetry(token: str, playlist_id: str) -> dict:
    """added_at timestamps are the interesting part: they reveal curation at 2am."""
    data, error = _get(token, f"/playlists/{playlist_id}/tracks?limit=100&fields=items(added_at,added_by.id,track(name,artists(name)))")
    if error:
        return {"error": error, "playlist_id": playlist_id}
    items = (data or {}).get("items", [])
    hours: dict[int, int] = {}
    late = 0
    for item in items:
        hour = _hour(item.get("added_at"))
        if hour is None:
            continue
        hours[hour] = hours.get(hour, 0) + 1
        if config.LATE_NIGHT_HOURS[0] <= hour <= config.LATE_NIGHT_HOURS[1]:
            late += 1
    return {
        "playlist_id": playlist_id,
        "tracks": len(items),
        "added_hour_histogram": dict(sorted(hours.items())),
        "late_night_share": round(late / len(items), 3) if items else None,
        "sample": [
            {
                "track": ((i.get("track") or {}).get("name")),
                "artists": [a.get("name") for a in (((i.get("track") or {}).get("artists")) or [])],
                "added_at": i.get("added_at"),
                "added_by": ((i.get("added_by") or {}).get("id")),
            }
            for i in items[:10]
        ],
    }


def collect(case_id: str, params: dict, dossier) -> dict:
    signals: list[Signal] = []
    entities: list[Entity] = []
    audit: list[SourceAuditEntry] = []
    playlist_ids = [p for p in (params.get("playlist_ids") or []) if p]

    token, why = _token()
    if not token:
        audit.append(SourceAuditEntry(
            source="spotify", status="needs-key",
            detail=f"{why}. public playlist telemetry is one app registration away; nothing else here is reachable without a user login.",
        ))
        return {"signals": signals, "entities": entities, "audit": audit}

    handle = params.get("handle") or params["seed"]
    profile, error = _get(token, f"/users/{urllib.parse.quote(handle)}")
    if error:
        audit.append(SourceAuditEntry(source="spotify", status="blocked",
                                      detail=f"/users/{handle}: {error}"))
    elif profile:
        entities.append(Entity(kind="profile", value=f"spotify:{profile.get('id')}", source="spotify",
                               url=(profile.get("external_urls") or {}).get("spotify"),
                               confidence="confirmed", discovered_via="seed"))
        signals.append(Signal(worker="spotify", kind="profile", confidence="confirmed",
                              observed={"id": profile.get("id"), "followers": (profile.get("followers") or {}).get("total"),
                                        "public_playlists": (profile.get("playlists") or {}).get("total")},
                              url=(profile.get("external_urls") or {}).get("spotify")))

    if not playlist_ids:
        audit.append(SourceAuditEntry(
            source="spotify", status="live",
            detail="profile reachable; no playlist_ids supplied, so no added_at telemetry this run",
        ))
        return {"signals": signals, "entities": entities, "audit": audit}

    for playlist_id in playlist_ids[:5]:
        telemetry = playlist_telemetry(token, playlist_id)
        if telemetry.get("error"):
            audit.append(SourceAuditEntry(source=f"spotify:{playlist_id}", status="blocked",
                                          detail=str(telemetry["error"])[:200]))
            continue
        signals.append(Signal(worker="spotify", kind="playlist_telemetry", observed=telemetry,
                              url=f"https://open.spotify.com/playlist/{playlist_id}", confidence="confirmed"))
        audit.append(SourceAuditEntry(source=f"spotify:{playlist_id}", status="live",
                                      detail=f"{telemetry['tracks']} tracks, late-night share {telemetry['late_night_share']}"))

    return {"signals": signals, "entities": entities, "audit": audit}
