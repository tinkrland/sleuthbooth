"""worker_spotify: resolve the account, then find the playlists ourselves.

the important correction: a playlist can be public and still absent from the profile,
because publishing to profile is a separate toggle from visibility. so the caller must
never have to hand us playlist ids. the engine resolves the account, enumerates what it
can reach, and then diffs that against what the profile actually shows. the difference
is the finding: a public playlist the subject chose not to put on their profile.

strategy ladder, best first, all of them attempted:

  1. GET /users/{id}/playlists      profile listing. deprecated for apps created after
                                    nov 2024, so treat 403 as normal, not as an error.
  2. GET /search?type=playlist      the only route to a public-but-unpublished playlist.
                                    query the handle and display name, keep owner.id == target.
  3. web profile scrape             needs a browser; the page is a js shell, so this is
                                    playwright-only and reported as such when absent.
  4. caller-supplied ids            still accepted, no longer required.

a playlist found by 2 or 4 but missing from 1 is flagged `listed_on_profile: false`.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import urllib.error
import urllib.parse
import urllib.request

from recon import counters

from .. import config
from ..schemas import Entity, Signal, SourceAuditEntry

TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
EMBED = "https://open.spotify.com/oembed"


# ---------------------------------------------------------------- auth -------
def _token() -> tuple[str | None, str]:
    if not (config.SPOTIFY_CLIENT_ID and config.SPOTIFY_CLIENT_SECRET):
        return None, "no SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET in env"
    body = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode()
    auth = base64.b64encode(f"{config.SPOTIFY_CLIENT_ID}:{config.SPOTIFY_CLIENT_SECRET}".encode()).decode()
    req = urllib.request.Request(
        TOKEN_URL, data=body,
        headers={"Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.load(resp).get("access_token"), ""
    except urllib.error.HTTPError as exc:
        return None, f"token request {exc.code}: {exc.read().decode('utf-8', 'replace')[:150]}"
    except Exception as exc:
        return None, f"token request failed: {exc}"


def _get(token: str | None, path: str) -> tuple[dict | None, int, str]:
    """returns (json, status, detail). status 0 means transport failure."""
    url = path if path.startswith("http") else f"{API}{path}"
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.load(resp), resp.status, ""
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        try:
            detail = json.loads(detail).get("error", {}).get("message", detail)
        except Exception:
            pass
        return None, exc.code, str(detail)[:200]
    except Exception as exc:
        return None, 0, str(exc)[:200]


# ------------------------------------------------------- account resolution --
def account_from_seed(seed: str) -> tuple[str | None, str]:
    """accepts a profile url, a spotify:user uri, a bare id, or a handle."""
    seed = seed.strip().rstrip("/")
    for marker in ("open.spotify.com/user/", "spotify:user:"):
        if marker in seed:
            return seed.split(marker, 1)[1].split("?")[0], "url"
    if seed.startswith("http"):
        return None, "url is not a spotify profile"
    local, _, domain = seed.partition("@")
    if local and "." in domain:  # an email, not an @-prefixed handle
        return None, "email seeds are not spotify handles"
    return seed.lstrip("@"), "handle"


def resolve_account(token: str | None, seed: str) -> dict:
    user_id, how = account_from_seed(seed)
    if not user_id:
        return {"error": how}
    profile, status, detail = _get(token, f"/users/{urllib.parse.quote(user_id)}")
    if profile:
        return {
            "id": profile.get("id") or user_id,
            "display_name": profile.get("display_name"),
            "followers": (profile.get("followers") or {}).get("total"),
            "public_playlists": (profile.get("playlists") or {}).get("total"),
            "url": (profile.get("external_urls") or {}).get("spotify"),
            "avatar": (profile.get("images") or [{}])[0].get("url") if profile.get("images") else None,
            "resolved_via": how,
        }
    # the user object is one of the endpoints apps lose first; the id is still usable
    return {"id": user_id, "resolved_via": f"{how} (unverified: /users {status} {detail})".strip()}


# ------------------------------------------------------------ discovery ------
def profile_playlists(token: str | None, user_id: str) -> tuple[list[dict], str]:
    """strategy 1. 403 is the expected answer on modern apps, not a bug."""
    data, status, detail = _get(token, f"/users/{urllib.parse.quote(user_id)}/playlists?limit=50")
    if not data:
        return [], f"profile listing unavailable ({status} {detail})"
    items = [_shape_playlist(item) for item in (data.get("items") or []) if item]
    return items, f"profile listing: {len(items)} playlists"


def search_playlists(token: str | None, user_id: str, hints: list[str]) -> tuple[list[dict], str]:
    """strategy 2. public playlists are search-indexed even when unpublished to profile.
    we keep only the ones whose owner is the subject."""
    if not token:
        return [], "search needs a token"
    found: dict[str, dict] = {}
    queries = [q for q in dict.fromkeys([user_id, *hints]) if q]
    tried = 0
    for query in queries[:4]:
        path = f"/search?{urllib.parse.urlencode({'q': query, 'type': 'playlist', 'limit': '50'})}"
        data, status, _ = _get(token, path)
        if not data:
            continue
        tried += 1
        for item in ((data.get("playlists") or {}).get("items") or []):
            if not item:
                continue
            owner = ((item.get("owner") or {}).get("id") or "")
            if owner.lower() != user_id.lower():
                continue
            shaped = _shape_playlist(item)
            shaped["discovered_via"] = f"search:{query}"
            found[shaped["id"]] = shaped
    return list(found.values()), f"search: {len(found)} owned playlists across {tried} queries"


def browser_playlists(user_id: str) -> tuple[list[dict], str]:
    """strategy 3. the profile page is a js shell, so this needs a real browser."""
    try:
        import playwright  # noqa: F401
    except ImportError:
        return [], "browser scrape unavailable: playwright not installed"
    return [], "browser scrape not implemented in this build"


def _shape_playlist(item: dict) -> dict:
    tracks = item.get("tracks") or {}
    owner = item.get("owner") or {}
    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "owner_id": owner.get("id"),
        "owner_name": owner.get("display_name"),
        "public": item.get("public"),
        "collaborative": item.get("collaborative"),
        "tracks": tracks.get("total"),
        "snapshot_id": item.get("snapshot_id"),
        "url": (item.get("external_urls") or {}).get("spotify"),
        "discovered_via": "profile",
    }


def inventory(profile_listed: list[dict], discovered: list[dict], caller_ids: list[str]) -> list[dict]:
    """merge the routes into one view and mark what the profile does not show.

    this is the function that answers the actual question: which public playlists exist
    that the subject did not publish to their profile."""
    listed_ids = {p["id"] for p in profile_listed if p.get("id")}
    merged: dict[str, dict] = {p["id"]: {**p, "listed_on_profile": True} for p in profile_listed if p.get("id")}
    for item in discovered:
        if not item.get("id"):
            continue
        if item["id"] in merged:
            merged[item["id"]]["discovered_via"] = f"{merged[item['id']]['discovered_via']}+{item.get('discovered_via')}"
            continue
        merged[item["id"]] = {**item, "listed_on_profile": item["id"] in listed_ids}
    for playlist_id in caller_ids:
        merged.setdefault(playlist_id, {
            "id": playlist_id, "name": None, "owner_id": None, "public": None, "collaborative": None,
            "tracks": None, "url": f"https://open.spotify.com/playlist/{playlist_id}",
            "discovered_via": "caller", "listed_on_profile": False,
        })
    return sorted(merged.values(), key=lambda p: (p.get("listed_on_profile") is False, p.get("name") or ""))


# ------------------------------------------------------------ telemetry ------
def _hour(iso: str | None) -> int | None:
    if not iso:
        return None
    try:
        return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).hour
    except ValueError:
        return None


def playlist_items(token: str | None, playlist_id: str) -> dict:
    """added_at is the interesting field: it reveals curation at 2am, and added_by
    reveals every other account contributing to a shared playlist.

    a playlist can hold episodes as well as tracks, and an episode is the only place spotify ever
    puts podcast listening in public: the item carries the show, the publisher and the added_at, so
    a saved episode is a timestamped trace of what he was listening to, the same way a saved track
    is. the older `track` key still answers for music-only playlists, and `item` is the current
    spelling, so both are read rather than assuming music.
    """
    fields = "items(added_at,added_by.id,item(name,type,artists(name),show(name,publisher))),next"
    legacy = "items(added_at,added_by.id,track(name,artists(name))),next"
    data, status, detail = _get(token, f"/playlists/{playlist_id}/items?limit=100&fields={fields}")
    if not data:  # music-only playlists answer the pre-2025 spelling
        data, status, detail = _get(token, f"/playlists/{playlist_id}/items?limit=100&fields={legacy}")
    if not data:  # and the endpoint itself was renamed once
        data, status, detail = _get(token, f"/playlists/{playlist_id}/tracks?limit=100")
    if not data:
        return {"error": f"{status} {detail}", "playlist_id": playlist_id}

    items = data.get("items") or []
    hours: dict[int, int] = {}
    late = 0
    contributors: dict[str, int] = {}
    episodes: list[dict] = []
    for item in items:
        hour = _hour(item.get("added_at"))
        if hour is not None:
            hours[hour] = hours.get(hour, 0) + 1
            if config.LATE_NIGHT_HOURS[0] <= hour <= config.LATE_NIGHT_HOURS[1]:
                late += 1
        adder = (item.get("added_by") or {}).get("id")
        if adder:
            contributors[adder] = contributors.get(adder, 0) + 1
        payload = item.get("item") or item.get("track") or {}
        show = payload.get("show") or {}
        if payload.get("type") == "episode" or show:
            episodes.append({
                "episode": payload.get("name"),
                "show": show.get("name"),
                "publisher": show.get("publisher"),
                "added_at": item.get("added_at"),
                "added_by": adder,
            })
    return {
        "playlist_id": playlist_id,
        "tracks": len(items),
        "episode_count": len(episodes),
        "episodes": episodes[:10],
        "added_hour_histogram": dict(sorted(hours.items())),
        "late_night_share": round(late / len(items), 3) if items else None,
        "contributors": contributors,
        "sample": [
            {
                "track": (i.get("item") or i.get("track") or {}).get("name"),
                "artists": [a.get("name") for a in (((i.get("item") or i.get("track") or {}).get("artists")) or [])],
                "added_at": i.get("added_at"),
                "added_by": (i.get("added_by") or {}).get("id"),
            }
            for i in items[:10]
        ],
    }


def podcast_trace(token: str | None, playlists: list[dict], limit: int = 5) -> Signal | None:
    """the only public podcast surface spotify has, read as what it is.

    a saved episode in a public playlist is a timestamped statement, and the show name says what
    kind of listening it was. it is not a listening history: spotify publishes none, and a played
    episode that was never saved leaves no public trace at all.
    """
    episodes: list[dict] = []
    checked = 0
    for playlist in playlists:
        if not playlist.get("id") or checked >= limit:
            continue
        checked += 1
        found = playlist_items(token, playlist["id"])
        for episode in found.get("episodes") or []:
            episodes.append({**episode, "playlist": playlist.get("name") or playlist["id"]})
    if not episodes:
        return None
    shows = sorted({e["show"] for e in episodes if e.get("show")})
    return Signal(worker="spotify", kind="podcast_playlist", observed={
        "count": len(episodes),
        "shows": shows,
        "episodes": episodes[:10],
        "playlists_checked": checked,
    }, url="https://open.spotify.com", confidence="confirmed" if any(e.get("added_at") for e in episodes) else "partial",
        note="episodes saved into public playlists, with the date each was added; spotify publishes no listening history")


# ---------------------------------------------------------------- collect ---
def _follower_snapshot(params: dict, account: dict) -> Signal | None:
    """two checks are what turn a follower count into a fact about movement.

    `/users/{id}` is readable with the desk's own client-credentials token and carries
    followers.total and playlists.total, so the same counters store that watches snapchat's public
    numbers watches these. the first check is a baseline and says so; a caller's claim about when
    the subject went quiet is tested against the movement, not against the number itself.
    """
    numbers = {name: account.get(name) for name in ("followers", "public_playlists")}
    numbers = {name: value for name, value in numbers.items() if isinstance(value, int)}
    if not numbers or not account.get("id"):
        return None
    reading = counters.remember("spotify", str(account["id"]), numbers,
                                quiet_since=params.get("quiet_since"))
    return Signal(worker="spotify", kind="follower_snapshot", observed=reading,
                  url=account.get("url"),
                  confidence="confirmed" if reading["comparable"] else "partial",
                  note=counters.describe(reading))


def collect(case_id: str, params: dict, dossier) -> dict:
    seed = params["seed"]
    caller_ids = [p for p in (params.get("playlist_ids") or []) if p]
    signals: list[Signal] = []
    entities: list[Entity] = []
    audit: list[SourceAuditEntry] = []

    token, why = _token()
    account = resolve_account(token, seed if "spotify" in seed or "@" not in seed else params.get("handle") or seed)
    user_id = account.get("id")
    if not user_id:
        audit.append(SourceAuditEntry(source="spotify", status="blocked", detail=str(account.get("error"))[:200]))
        return {"signals": signals, "entities": entities, "audit": audit}

    entities.append(Entity(kind="profile", value=f"spotify:{user_id}", source="spotify",
                           url=account.get("url") or f"https://open.spotify.com/user/{user_id}",
                           confidence="confirmed" if account.get("display_name") else "partial",
                           discovered_via="seed"))

    snapshot = _follower_snapshot(params, account)
    if snapshot:
        signals.append(snapshot)

    if not token:
        audit.append(SourceAuditEntry(
            source="spotify", status="needs-key",
            detail=f"{why}. account resolved as {user_id}, but enumerating playlists needs a token: "
                   "the anonymous web token endpoint is blocked from datacenter ips, so there is no keyless path.",
        ))
        if caller_ids:
            signals.append(Signal(worker="spotify", kind="playlist_inventory",
                                  observed={"account": user_id, "playlists": inventory([], [], caller_ids)},
                                  confidence="partial",
                                  note="caller-supplied ids only; nothing was enumerated by the engine"))
        return {"signals": signals, "entities": entities, "audit": audit}

    profile_listed, profile_note = profile_playlists(token, user_id)
    hints = [h for h in [account.get("display_name"), params.get("handle"), *dossier.subject.get("candidates", [])] if h]
    searched, search_note = search_playlists(token, user_id, hints)
    scraped, scrape_note = browser_playlists(user_id)

    playlists = inventory(profile_listed, searched + scraped, caller_ids)
    unlisted = [p for p in playlists if p.get("listed_on_profile") is False and p.get("discovered_via") != "caller"]

    signals.append(
        Signal(worker="spotify", kind="playlist_inventory",
               observed={"account": user_id, "display_name": account.get("display_name"),
                         "profile_playlist_count": account.get("public_playlists"),
                         "playlists": playlists[:40], "total": len(playlists),
                         "unlisted_count": len(unlisted)},
               url=f"https://open.spotify.com/user/{user_id}", confidence="confirmed")
    )
    podcast = podcast_trace(token, [p for p in playlists if p.get("id")])
    if podcast:
        signals.append(podcast)

    if unlisted:
        signals.append(
            Signal(worker="spotify", kind="unlisted_public_playlist",
                   observed={"account": user_id, "playlists": [
                       {"id": p["id"], "name": p.get("name"), "url": p.get("url"),
                        "found_via": p.get("discovered_via"), "tracks": p.get("tracks")} for p in unlisted[:10]],
                       "count": len(unlisted)},
                   url=f"https://open.spotify.com/user/{user_id}", confidence="confirmed",
                   note="public and reachable, deliberately not published to the profile")
        )

    for playlist in playlists[:8]:
        if not playlist.get("id"):
            continue
        telemetry = playlist_items(token, playlist["id"])
        if telemetry.get("error"):
            audit.append(SourceAuditEntry(source=f"spotify:{playlist['id']}", status="blocked",
                                          detail=str(telemetry["error"])[:180]))
            continue
        telemetry["name"] = playlist.get("name")
        telemetry["listed_on_profile"] = playlist.get("listed_on_profile")
        signals.append(Signal(worker="spotify", kind="playlist_telemetry", observed=telemetry,
                              url=playlist.get("url") or f"https://open.spotify.com/playlist/{playlist['id']}",
                              confidence="confirmed"))
        for contributor, count in (telemetry.get("contributors") or {}).items():
            if contributor and contributor != user_id:
                entities.append(Entity(kind="handle", value=contributor, source="spotify",
                                       confidence="confirmed", discovered_via="playlist_contributor"))
                signals.append(Signal(worker="spotify", kind="playlist_collaborator",
                                      observed={"playlist": playlist.get("name") or playlist["id"],
                                                "account": contributor, "tracks_added": count,
                                                "url": playlist.get("url")},
                                      confidence="confirmed"))
        audit.append(SourceAuditEntry(
            source=f"spotify:{playlist.get('name') or playlist['id']}", status="live",
            detail=f"{telemetry['tracks']} tracks, late-night {telemetry['late_night_share']}"
                   + ("" if playlist.get("listed_on_profile") else ", not on profile"),
        ))

    audit.append(SourceAuditEntry(source="spotify", status="live",
                                  detail=f"{profile_note}; {search_note}; {scrape_note}"))
    return {"signals": signals, "entities": entities, "audit": audit,
            "unlisted": len(unlisted), "playlists": len(playlists)}
