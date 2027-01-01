"""github adapter. the one source that behaves like a real intelligence feed."""

from __future__ import annotations

import datetime as dt
import os

from ..net import fetch
from ..signals import CONFIRMED, PARTIAL, Docket, hours_of

NAME = "github"
CAPS = ("identity", "activity", "graph")


def _headers() -> dict[str, str]:
    token = os.environ.get("GITHUB_TOKEN_2") or os.environ.get("GITHUB_TOKEN") or ""
    return {"Authorization": f"Bearer {token}"} if token else {}


def collect(docket: Docket, handle: str) -> None:
    base = "https://api.github.com"
    headers = _headers()

    try:
        user = fetch(f"{base}/users/{handle}", headers=headers, as_json=True)
    except Exception as exc:
        docket.blocked(NAME, str(exc), f"https://github.com/{handle}")
        return

    docket.add(
        _signal(
            docket,
            "identity",
            {
                "handle": user.get("login"),
                "name": user.get("name"),
                "bio": user.get("bio"),
                "company": user.get("company"),
                "location": user.get("location"),
                "blog": user.get("blog"),
                "followers": user.get("followers"),
                "following": user.get("following"),
                "public_repos": user.get("public_repos"),
                "created_at": user.get("created_at"),
                "updated_at": user.get("updated_at"),
            },
            user.get("html_url"),
        )
    )

    try:
        events = fetch(f"{base}/users/{handle}/events/public?per_page=60", headers=headers, as_json=True)
    except Exception as exc:
        docket.blocked(NAME, f"events: {exc}", f"https://github.com/{handle}")
        return

    stamps: list[dt.datetime] = []
    repos: dict[str, int] = {}
    kinds: dict[str, int] = {}
    for event in events or []:
        created = event.get("created_at")
        if created:
            try:
                stamps.append(dt.datetime.fromisoformat(created.replace("Z", "+00:00")))
            except ValueError:
                pass
        repo = (event.get("repo") or {}).get("name")
        if repo:
            repos[repo] = repos.get(repo, 0) + 1
        kinds[event.get("type", "?")] = kinds.get(event.get("type", "?"), 0) + 1

    docket.add(
        _signal(
            docket,
            "activity",
            {
                "events_sampled": len(events or []),
                "event_mix": kinds,
                "top_repos": sorted(repos.items(), key=lambda kv: -kv[1])[:5],
                **hours_of(stamps),
                "last_seen": max(stamps).isoformat(timespec="seconds") if stamps else None,
            },
            f"https://github.com/{handle}?tab=overview",
        )
    )


def _signal(docket: Docket, kind: str, observed: dict, url: str | None):
    from ..signals import Signal

    return Signal(NAME, docket.subject, kind, observed, url, CONFIRMED)


def is_bot(user: dict) -> bool:
    return str(user.get("type", "")).lower() == "bot"


PARTIAL_NOTE = PARTIAL
