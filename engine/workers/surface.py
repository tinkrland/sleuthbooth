"""tier 1: surface reconnaissance inside the 800ms budget.

the contract is brutal and that is deliberate. whatever is not back in the budget is
not returned, it is dispatched. a client gets a name, a bio and an avatar instantly,
then polls for the rest.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from .. import config
from ..persistence.graph import graph
from ..schemas import Surface

GITHUB = "https://api.github.com"
BSKY = "https://public.api.bsky.app/xrpc"


def _github(handle: str) -> dict | None:
    import os

    from recon.net import fetch

    token = os.environ.get("GITHUB_TOKEN_2") or os.environ.get("GITHUB_TOKEN") or ""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        user = fetch(f"{GITHUB}/users/{handle}", headers=headers, as_json=True, timeout=6)
    except Exception:
        return None
    return {
        "source": "github",
        "handle": user.get("login"),
        "display_name": user.get("name"),
        "bio": user.get("bio"),
        "avatar_url": user.get("avatar_url"),
        "followers": user.get("followers"),
        "account_created": user.get("created_at"),
        "url": user.get("html_url"),
    }


def _bluesky(handle: str) -> dict | None:
    from recon.net import fetch

    actor = handle if "." in handle else f"{handle}.bsky.social"
    try:
        profile = fetch(f"{BSKY}/app.bsky.actor.getProfile?actor={actor}", as_json=True, timeout=6)
    except Exception:
        return None
    return {
        "source": "bluesky",
        "handle": profile.get("handle"),
        "display_name": profile.get("displayName"),
        "bio": profile.get("description"),
        "avatar_url": profile.get("avatar"),
        "followers": profile.get("followersCount"),
        "account_created": profile.get("createdAt"),
        "url": f"https://bsky.app/profile/{profile.get('handle')}",
    }


PROBES = {"github": _github, "bluesky": _bluesky}


def resolve(seed: str, budget_ms: int | None = None) -> Surface:
    """run the fast probes concurrently and keep whatever lands in time."""
    budget_ms = budget_ms or config.TIER1_BUDGET_MS
    started = time.time()
    surface = Surface(seed=seed)
    hits: list[dict] = []

    pool = ThreadPoolExecutor(max_workers=len(PROBES))
    futures = {pool.submit(fn, seed): name for name, fn in PROBES.items()}
    try:
        for future in as_completed(futures, timeout=max(0.15, (budget_ms - 150) / 1000)):
            try:
                result = future.result()
            except Exception:
                continue
            if result:
                hits.append(result)
    except TimeoutError:
        pass
    finally:
        pool.shutdown(wait=False)

    if hits:
        hits.sort(key=lambda h: (h.get("followers") or 0), reverse=True)
        best = hits[0]
        surface.resolved = True
        surface.handle = best.get("handle")
        surface.display_name = best.get("display_name")
        surface.bio = best.get("bio")
        surface.avatar_url = best.get("avatar_url")
        surface.followers = best.get("followers")
        surface.account_created = best.get("account_created")
        surface.sources = [h["source"] for h in hits]

    if surface.avatar_url:
        cached = graph().get_avatar_tags(surface.avatar_url)
        if cached:
            surface.avatar_tags = cached
            surface.avatar_tags_cached = True

    surface.latency_ms = int((time.time() - started) * 1000)
    return surface
