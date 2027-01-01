"""recursive discovery primitives for stage 1.

the pivot is the part of the engine that makes one handle worth more than one handle:
variants of the handle, link-in-bio traversal, and email harvest. everything here is a
pure function except the two fetchers, and those take an injectable `get` so the tests
never touch the network.

the rule that keeps this honest: a variant is a *candidate*, never the same person. every
signal this module produces carries the path it was discovered through, so the dossier can
show the caller exactly how far it walked and on what evidence.
"""

from __future__ import annotations

import re
import urllib.parse

# --------------------------------------------------------------------- links --
AGGREGATORS = (
    "linktr.ee",
    "beacons.ai",
    "stan.store",
    "carrd.co",
    "bio.link",
    "linkin.bio",
    "komi.io",
    "allmylinks.com",
    "tap.bio",
    "milkshake.app",
    "linkr.bio",
)

# platform -> url pattern. first capture group is the handle.
PLATFORM_PATTERNS: tuple[tuple[str, str], ...] = (
    ("instagram", r"instagram\.com/([A-Za-z0-9_.]{2,40})"),
    ("tiktok", r"tiktok\.com/@([A-Za-z0-9_.]{2,40})"),
    ("github", r"github\.com/([A-Za-z0-9-]{1,39})"),
    ("letterboxd", r"letterboxd\.com/([A-Za-z0-9_-]{2,40})"),
    ("spotify", r"open\.spotify\.com/user/([A-Za-z0-9]{2,40})"),
    ("soundcloud", r"soundcloud\.com/([A-Za-z0-9_-]{2,40})"),
    ("pinterest", r"pinterest\.[a-z.]+/([A-Za-z0-9_-]{2,40})"),
    ("strava", r"strava\.com/athletes/([0-9]+)"),
    ("venmo", r"venmo\.com/(?:u/)?([A-Za-z0-9_-]{2,40})"),
    ("reddit", r"reddit\.com/user/([A-Za-z0-9_-]{2,40})"),
    ("twitter", r"(?:twitter|x)\.com/([A-Za-z0-9_]{2,40})"),
    ("youtube", r"youtube\.com/@([A-Za-z0-9_.-]{2,40})"),
)

# path segments that look like handles and are not people
RESERVED = {
    "p", "u", "about", "help", "explore", "login", "signup", "signin", "settings", "home",
    "search", "watch", "reel", "reels", "stories", "privacy", "terms", "legal", "share",
    "api", "static", "assets", "images", "img", "css", "js", "s", "i", "embed", "oembed",
}

URL_RE = re.compile(r"https?://[^\s\"'<>)\]]+", re.IGNORECASE)
HREF_RE = re.compile(r"href=[\"']([^\"']+)[\"']", re.IGNORECASE)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}")

# mailboxes that belong to a platform, not a person
EMAIL_NOISE = (
    "noreply", "no-reply", "donotreply", "support@", "privacy@", "abuse@", "postmaster@",
    "sentry", "wixpress", "example.com", "domain.com", "email.com", "yourname",
)
# file extensions that the email regex happily eats out of html
EMAIL_FALSE_TLDS = ("png", "jpg", "jpeg", "gif", "webp", "svg", "css", "js", "json", "html", "php")


def handle_variants(handle: str, limit: int = 10) -> list[str]:
    """common permutations of a handle, cheapest and most likely first.

    tyler -> tyler_, _tyler, tylerr, tyler1, nottyler, itsytyler. deterministic, no model.
    a variant is a lead to check, never a claim that it is the same account.
    """
    base = (handle or "").strip().lstrip("@").lower()
    if not base or limit <= 0:
        return []
    last = base[-1]
    candidates = [
        base + "_",
        "_" + base,
        base + last,
        base + "1",
        base + "2",
        base + ".",
        "not" + base,
        "its" + base,
        base + ".official",
        base + "_" + last,
        base.replace(".", "_"),
        base.replace("_", "."),
    ]
    out: list[str] = []
    for candidate in candidates:
        if candidate == base or candidate in out:
            continue
        if not re.fullmatch(r"[a-z0-9._-]{2,30}", candidate):
            continue
        out.append(candidate)
        if len(out) >= limit:
            break
    return out


def is_aggregator(url: str) -> bool:
    host = urllib.parse.urlparse(url).netloc.lower().removeprefix("www.")
    return any(host == agg or host.endswith("." + agg) for agg in AGGREGATORS)


def extract_outbound_links(text: str, base: str | None = None) -> list[str]:
    """every absolute http(s) link in a bio page or bio string, deduped and ordered."""
    if not text:
        return []
    found: list[str] = []
    for match in URL_RE.findall(text):
        found.append(match)
    for match in HREF_RE.findall(text):
        if match.startswith(("http://", "https://")):
            found.append(match)
        elif match.startswith("/") and base:
            found.append(urllib.parse.urljoin(base, match))

    out: list[str] = []
    for raw in found:
        url = raw.rstrip(".,;:)]}\"'")
        if not url.lower().startswith(("http://", "https://")):
            continue
        if url not in out:
            out.append(url)
    return out


def secondary_handles(urls: list[str]) -> list[dict]:
    """map outbound links onto (platform, handle) pairs. this is the pivot itself."""
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for url in urls:
        for platform, pattern in PLATFORM_PATTERNS:
            match = re.search(pattern, url, re.IGNORECASE)
            if not match:
                continue
            handle = urllib.parse.unquote(match.group(1)).strip().rstrip("/").lower()
            if not handle or handle in RESERVED or handle.isdigit() and platform != "strava":
                continue
            key = (platform, handle)
            if key in seen:
                continue
            seen.add(key)
            out.append({"platform": platform, "handle": handle, "url": url})
    return out


def extract_emails(text: str) -> list[str]:
    """addresses out of bio text, html or a commit header. noise filtered, order kept."""
    out: list[str] = []
    for raw in EMAIL_RE.findall(text or ""):
        email = raw.strip().strip(".").lower()
        if not email or "@" not in email:
            continue
        local, _, domain = email.partition("@")
        if not local or "." not in domain:
            continue
        if domain.rsplit(".", 1)[-1] in EMAIL_FALSE_TLDS:
            continue
        if any(token in email for token in EMAIL_NOISE):
            continue
        if email not in out:
            out.append(email)
    return out


class PivotQueue:
    """breadth-first node queue with a hard node budget and a depth ceiling.

    nodes are (kind, value) where kind is "handle" or "url". the budget exists because
    recursive discovery without a ceiling is how a recon job turns into a crawler.
    """

    def __init__(self, max_depth: int = 1, max_nodes: int = 6):
        self.max_depth = max(0, int(max_depth))
        self.max_nodes = max(1, int(max_nodes))
        self._nodes: list[tuple[int, str, str]] = []
        self._seen: set[tuple[str, str]] = set()
        self.expanded = 0

    def push(self, kind: str, value: str, depth: int = 0, path: str = "seed") -> bool:
        if depth > self.max_depth:
            return False
        value = (value or "").strip()
        if not value:
            return False
        key = (kind, value.lower())
        if key in self._seen:
            return False
        self._seen.add(key)
        self._nodes.append((depth, kind, value))
        return True

    def pop(self) -> tuple[int, str, str] | None:
        if not self._nodes or self.expanded >= self.max_nodes:
            return None
        node = self._nodes.pop(0)
        self.expanded += 1
        return node

    def __len__(self) -> int:
        return len(self._nodes)

    @property
    def exhausted(self) -> bool:
        return not self._nodes or self.expanded >= self.max_nodes
