"""worker_social_diff: following-list snapshots and set differences.

the interesting artifact is never the list, it is the delta between two snapshots:
who appeared since last time, and whether that account looks like a burner. the
snapshot survives the 24h case ttl in the entity graph, because a diff needs a past.
"""

from __future__ import annotations

import datetime as dt

from recon.net import fetch

from ..persistence.graph import graph
from ..schemas import Entity, Signal, SourceAuditEntry

BSKY = "https://public.api.bsky.app/xrpc"
GITHUB = "https://api.github.com"


def bluesky_follows(handle: str) -> list[dict]:
    actor = handle if "." in handle else f"{handle}.bsky.social"
    data = fetch(f"{BSKY}/app.bsky.graph.getFollows?actor={actor}&limit=100", as_json=True, timeout=15)
    return [
        {
            "handle": f.get("handle"),
            "did": f.get("did"),
            "display_name": f.get("displayName"),
            "description": f.get("description"),
            "avatar": f.get("avatar"),
            "created_at": f.get("createdAt"),
            "followers": f.get("followersCount"),
        }
        for f in (data or {}).get("follows", [])
    ]


def github_following(handle: str) -> list[dict]:
    import os

    token = os.environ.get("GITHUB_TOKEN_2") or os.environ.get("GITHUB_TOKEN") or ""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    data = fetch(f"{GITHUB}/users/{handle}/following?per_page=100", headers=headers, as_json=True, timeout=15)
    return [{"handle": u.get("login"), "did": None, "avatar": u.get("avatar_url"), "created_at": None,
             "followers": None, "display_name": None, "description": None} for u in (data or [])]


COLLECTORS = {"bluesky": bluesky_follows, "github": github_following}


def burner_score(account: dict) -> tuple[int, list[str]]:
    """cheap, explainable heuristics. no model, no vibes, and every point is named."""
    score = 0
    reasons: list[str] = []
    if not account.get("avatar"):
        score += 25
        reasons.append("no avatar")
    if not account.get("description"):
        score += 15
        reasons.append("empty bio")
    followers = account.get("followers")
    if isinstance(followers, int) and followers <= 5:
        score += 25
        reasons.append(f"{followers} followers")
    created = account.get("created_at")
    if created:
        try:
            age = (dt.datetime.now(dt.timezone.utc)
                   - dt.datetime.fromisoformat(str(created).replace("Z", "+00:00"))).days
            if age <= 90:
                score += 30
                reasons.append(f"account {age} days old")
        except ValueError:
            pass
    handle = (account.get("handle") or "")
    if handle.count("-") + handle.count(".") >= 2 or any(ch.isdigit() for ch in handle[-4:]):
        score += 5
        reasons.append("handle shape is generated-looking")
    return min(score, 100), reasons


def collect(case_id: str, params: dict, dossier) -> dict:
    handle = params.get("handle") or params["seed"]
    sources = params.get("social_sources") or ["bluesky", "github"]
    entity_key = f"seed:{params['seed']}"
    store = graph()

    signals: list[Signal] = []
    entities: list[Entity] = []
    audit: list[SourceAuditEntry] = []

    for source in sources:
        collector = COLLECTORS.get(source)
        if not collector:
            audit.append(SourceAuditEntry(source=source, status="unavailable",
                                          detail="no public read route for following lists; needs a browser session"))
            continue
        try:
            current = collector(handle)
        except Exception as exc:
            audit.append(SourceAuditEntry(source=f"social_diff:{source}", status="blocked", detail=str(exc)[:250]))
            continue

        previous = store.get_snapshot(entity_key, source) or {}
        prev_handles = set(previous.get("handles") or [])
        now_handles = {a["handle"] for a in current if a.get("handle")}
        added = sorted(now_handles - prev_handles) if prev_handles else []
        removed = sorted(prev_handles - now_handles) if prev_handles else []

        if added:
            enriched = []
            for item in current:
                if item.get("handle") in added:
                    score, reasons = burner_score(item)
                    enriched.append({**item, "burner_score": score, "reasons": reasons})
                    entities.append(Entity(kind="handle", value=item["handle"], source=source,
                                           confidence="confirmed", discovered_via="new_follow"))
            signals.append(
                Signal(worker="social_diff", kind="new_follows",
                       observed={"source": source, "added": added[:25], "count": len(added),
                                 "burner_candidates": [e for e in enriched if e["burner_score"] >= 50]},
                       url=f"https://bsky.app/profile/{handle}" if source == "bluesky" else f"https://github.com/{handle}",
                       confidence="confirmed",
                       note="first snapshot establishes a baseline; a delta needs a second run")
            )
        if removed:
            signals.append(Signal(worker="social_diff", kind="unfollows",
                                  observed={"source": source, "removed": removed[:25], "count": len(removed)},
                                  confidence="confirmed"))

        store.put_snapshot(entity_key, source, {
            "handles": sorted(now_handles),
            "taken_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "count": len(now_handles),
        })
        audit.append(SourceAuditEntry(
            source=f"social_diff:{source}", status="live",
            detail=f"{len(now_handles)} following, {len(added)} new, {len(removed)} dropped"
                   + ("" if prev_handles else " (baseline established)"),
        ))

    return {"signals": signals, "entities": entities, "audit": audit}
