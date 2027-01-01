"""source registry: what the desk can actually reach, and what it only pretends to.

the capability matrix is the honest part of this repo. every entry marked
unavailable has a verified reason, because a receptionist that bluffs about its
tools is worse than no receptionist at all.
"""

from __future__ import annotations

from . import bluesky, evidence, github, ghunt, instagram, lastfm, letterboxd, reddit, steam, tiktok, venmo, x

ADAPTERS = {
    "github": github,
    "bluesky": bluesky,
    "letterboxd": letterboxd,
    "steam": steam,
}

# adapters that exist as a seam and cannot return data yet. they are registered separately
# so collect_all never pretends to have looked, and so status_table() can still name them.
SKELETONS = {
    "ghunt": ghunt,
    "reddit": reddit,
    "venmo": venmo,
    "instagram": instagram,
    "lastfm": lastfm,
    "tiktok": tiktok,
    "x": x,
}

# sources that are not platforms and take no handle: caller-supplied material. they are
# implemented, they are reachable, and they are never verified.
SUPPLEMENTAL = {"manual": evidence}

from .capability import CAPABILITY  # noqa: F401  re-exported: this module owns the registry view


def status_table() -> dict[str, dict]:
    """every source the desk knows about, what it gives, and why not.

    one table for the api and the demo, so a caller can see that venmo was never looked at
    rather than inferring it from silence. statuses come from CAPABILITY, which is the
    single source of truth; a test fails if a skeleton disagrees with it.
    """
    table: dict[str, dict] = {}
    for name, (status, gives, why) in CAPABILITY.items():
        table[name] = {
            "status": status,
            "gives": gives,
            "why": why,
            "implemented": (name in ADAPTERS or name in SUPPLEMENTAL
                            or bool(getattr(SKELETONS.get(name), "IMPLEMENTED", False))),
            "reachable": status == "live",
        }
    for name in SKELETONS:
        table.setdefault(name, {"status": "unavailable", "gives": "", "why": "", "implemented": False,
                                "reachable": False})
    return dict(sorted(table.items()))


def available() -> list[str]:
    return sorted(ADAPTERS)


def collect_all(docket, handle: str, only: list[str] | None = None) -> list[str]:
    """run every adapter that can take this handle. returns the sources tried."""
    tried = []
    for name in available():
        if only and name not in only:
            continue
        adapter = ADAPTERS[name]
        try:
            adapter.collect(docket, handle)
            tried.append(name)
        except Exception as exc:  # an adapter bug must never kill an intake call
            docket.blocked(name, f"adapter error: {exc}")
            tried.append(name)
    return tried
