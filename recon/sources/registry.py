"""source registry: what the desk can actually reach, and what it only pretends to.

the capability matrix is the honest part of this repo. every entry marked
unavailable has a verified reason, because a receptionist that bluffs about its
tools is worse than no receptionist at all.
"""

from __future__ import annotations

import inspect
import os

from . import (adult, archive, audible, bluesky, discord, evidence, github, ghunt, imessage, instagram, lastfm,
               letterboxd, podcasts, querit,
               reddit, snapchat, statsfm, steam, tiktok, twitch, venmo, x)

ADAPTERS = {
    "github": github,
    "bluesky": bluesky,
    "letterboxd": letterboxd,
    "steam": steam,
    "querit": querit,
    "statsfm": statsfm,
    "twitch": twitch,
    "archive": archive,
    "adult": adult,
    "discord": discord,
    "reddit": reddit,
    "imessage": imessage,
    # metered: real, but they cost money per item and never run unless asked for
    "instagram": instagram,
    "tiktok": tiktok,
    "x": x,
    "snapchat": snapchat,
    "lastfm": lastfm,
}

# adapters that exist as a seam and cannot return data yet. they are registered separately
# so collect_all never pretends to have looked, and so status_table() can still name them.
SKELETONS = {
    "audible": audible,
    "podcasts": podcasts,
    "ghunt": ghunt,
    "venmo": venmo,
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
        module = ADAPTERS.get(name) or SKELETONS.get(name)
        if name in ADAPTERS and hasattr(module, "status"):
            status, why = module.status()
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


def metered() -> list[str]:
    return sorted(name for name, module in ADAPTERS.items() if getattr(module, "METERED", False))


def collect_all(docket, handle: str, only: list[str] | None = None,
                quiet_since: str | None = None) -> list[str]:
    """run every adapter that can take this handle. returns the sources tried.

    metered adapters are skipped unless named in `only` or SLEUTH_ALLOW_METERED is set, because a
    default that spends money on every intake is a trap, not a feature.

    `quiet_since` is the caller's claim about when the subject last replied. only adapters that can
    compare two readings take it, and an adapter that cannot is simply called without it.
    """
    allow_metered = os.environ.get("SLEUTH_ALLOW_METERED", "").strip().lower() in {"1", "true", "yes"}
    tried = []
    for name in available():
        if only and name not in only:
            continue
        adapter = ADAPTERS[name]
        explicit = bool(only and name in only)
        if getattr(adapter, "METERED", False) and not (allow_metered or explicit):
            docket.blocked(name, "metered source, not run by default: name it in --sources or set "
                                 "SLEUTH_ALLOW_METERED=1")
            continue
        try:
            if quiet_since and "quiet_since" in inspect.signature(adapter.collect).parameters:
                adapter.collect(docket, handle, quiet_since=quiet_since)
            else:
                adapter.collect(docket, handle)
            tried.append(name)
        except Exception as exc:  # an adapter bug must never kill an intake call
            docket.blocked(name, f"adapter error: {exc}")
            tried.append(name)
    return tried
