"""the managed-scraper route: apify actors, priced per item, capped on purpose.

instagram and tiktok have no public read api, so the honest options are a paid managed scraper or
nothing. this is that scraper, behind one function so every adapter reports its spend the same way
and no adapter can quietly run a thousand items.

the token is `APIFY_API_TOKEN`. without it `run` raises `MissingKey` and the adapter files the
refusal instead of scoring a silent zero.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

BASE = "https://api.apify.com/v2/acts"
DEFAULT_MAX_ITEMS = 12


class MissingKey(RuntimeError):
    """no token, no scrape. the caller turns this into a blocked signal."""


def max_items() -> int:
    try:
        return max(1, min(50, int(os.environ.get("SLEUTH_APIFY_MAX_ITEMS", DEFAULT_MAX_ITEMS))))
    except ValueError:
        return DEFAULT_MAX_ITEMS


def run(actor: str, payload: dict, timeout: int = 280) -> tuple[list[dict], str]:
    """run one actor synchronously and return its dataset items plus the spend line."""
    token = os.environ.get("APIFY_API_TOKEN", "").strip()
    if not token:
        raise MissingKey("APIFY_API_TOKEN is not set")

    url = f"{BASE}/{actor}/run-sync-get-dataset-items?token={token}"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            items = json.load(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        raise RuntimeError(f"{actor} {exc.code}: {detail}") from None
    except Exception as exc:  # timeout, dns, malformed json
        raise RuntimeError(f"{actor} failed: {type(exc).__name__}") from None

    if not isinstance(items, list):
        raise RuntimeError(f"{actor} returned {type(items).__name__}, not a dataset")
    return items, f"{actor}, {len(items)} item(s)"


def spend(actor: str, items: int) -> str:
    """a price line the report can print, so nobody pretends a scrape was free."""
    return f"{actor.replace('~', '/')} returned {items} item(s) on the metered apify route"
