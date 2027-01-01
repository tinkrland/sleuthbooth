"""worker_pivot: stage 1. seed expansion, link-in-bio traversal, email harvest.

this is the worker that turns one handle into a footprint. it runs two enumerators
(maigret, and sherlock when it is installed), then walks whatever bio links and link
aggregators it finds, then harvests every address it can see in the text it already
paid for.

honest limits, said out loud in the audit:
- both enumerators are rate limited from datacenter ips. absence is not proof.
- a variant that resolves is a candidate, not the same person. handle collision is the
  failure mode this product is actually afraid of.
- the crawl stops at max_depth and max_nodes. it is a pivot, not a spider.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time

from recon.net import BROWSER_UA, fetch

from .. import config
from ..pivot import (PivotQueue, extract_emails, extract_outbound_links, handle_variants,
                     is_aggregator, secondary_handles)
from ..persistence.graph import graph
from ..schemas import Entity, Signal, SourceAuditEntry

MAX_BIO_FETCHES = 3


# --------------------------------------------------------------- enumerators --
def _which(binary: str) -> str | None:
    return shutil.which(binary)


def run_maigret(handle: str, top_sites: int | None = None) -> dict:
    binary = _which("maigret")
    if not binary:
        return {"error": "maigret not installed"}
    top = top_sites or config.MAIGRET_TOP_SITES
    outdir = tempfile.mkdtemp(prefix="maigret-")
    cmd = [
        binary, handle,
        "--top-sites", str(top),
        "--json", "simple",
        "--folderoutput", outdir,
        "--no-color", "--no-progressbar", "--timeout", str(config.MAIGRET_TIMEOUT),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=config.WORKER_DEADLINE)
    except subprocess.TimeoutExpired:
        return {"error": f"maigret exceeded {config.WORKER_DEADLINE}s", "handle": handle}

    report = os.path.join(outdir, f"report_{handle}_simple.json")
    if not os.path.exists(report):
        return {"error": "maigret produced no report", "stderr": (proc.stderr or "")[-400:]}
    try:
        data = json.load(open(report))
    except json.JSONDecodeError as exc:
        return {"error": f"maigret report unreadable: {exc}"}

    found = parse_report(data)
    errors = len(re.findall(r"error", (proc.stderr or "").lower()))
    return {"handle": handle, "top_sites": top, "found": found, "error_mentions": errors}


def parse_report(data: dict) -> list[dict]:
    """maigret's `--json simple` shape, as pure as it gets.

    blob["status"] carries the verdict, the url, the confidence and the extracted ids. the
    fixture in tests/fixtures is real output from maigret 0.6.8, so this parser is pinned to
    something that actually existed rather than to the documentation.
    """
    found: list[dict] = []
    for site_name, blob in (data or {}).items():
        status = (blob or {}).get("status") or {}
        if str(status.get("status", "")).lower() not in ("claimed", "found"):
            continue
        found.append(
            {
                "site": site_name,
                "url": status.get("url"),
                "confidence": status.get("confidence", "unknown"),
                "tags": status.get("tags") or [],
                "ids": status.get("ids") or {},
            }
        )
    return found


SHERLOCK_LINE = re.compile(r"^\[\+\]\s*([^:]+):\s*(\S+)", re.MULTILINE)


def run_sherlock(handle: str) -> dict:
    """second enumerator. different site list, so the union beats either alone.

    sherlock writes its results to a folder, one file per claimed site.
    """
    binary = _which("sherlock")
    if not binary:
        return {"error": "sherlock not installed"}
    outdir = tempfile.mkdtemp(prefix="sherlock-")
    cmd = [binary, handle, "--output", outdir, "--print-found", "--no-color", "--timeout", "10"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=config.WORKER_DEADLINE)
    except subprocess.TimeoutExpired:
        return {"error": f"sherlock exceeded {config.WORKER_DEADLINE}s", "handle": handle}

    found: list[dict] = []
    for line in (proc.stdout or "").splitlines():
        match = SHERLOCK_LINE.match(line.strip())
        if match:
            found.append({"site": match.group(1).strip(), "url": match.group(2).strip()})
    if not found and os.path.isdir(outdir):
        for name in os.listdir(outdir):
            path = os.path.join(outdir, name)
            try:
                with open(path) as fh:
                    for match in SHERLOCK_LINE.finditer(fh.read()):
                        found.append({"site": match.group(1).strip(), "url": match.group(2).strip()})
            except OSError:
                continue
    return {"handle": handle, "found": found}


# ------------------------------------------------------------------- crawling --
def fetch_bio_text(url: str) -> tuple[str, str]:
    """returns (text, error). one fetch, browser ua, no login, ever."""
    try:
        return fetch(url, ua=BROWSER_UA, cache=True, timeout=12), ""
    except Exception as exc:
        return "", str(exc)[:160]


BIO_SITES = {"linktree", "linktr.ee", "beacons", "beacons.ai", "carrd", "carrd.co", "about.me",
             "linkr", "linkr.bio", "bio.link", "allmylinks", "komi", "tap.bio", "stan.store"}


def _is_bio_page(hit: dict) -> bool:
    """only link aggregators are worth a fetch in stage 1. everything else is already
    covered by the enumerator's own url."""
    url = hit.get("url") or ""
    site = str(hit.get("site") or "").lower()
    return is_aggregator(url) or site in BIO_SITES


def _top_for(depth: str | None) -> int:
    return {"surface": 40, "standard": config.MAIGRET_TOP_SITES, "deep": 2500}.get(
        depth or "standard", config.MAIGRET_TOP_SITES
    )


def _variant_budget(depth: str | None, follow: bool) -> int:
    if not follow:
        return 0
    return {"surface": 0, "standard": 2, "deep": 5}.get(depth or "standard", 2)


# -------------------------------------------------------------------- collect --
def collect(case_id: str, params: dict, dossier) -> dict:
    seed = params["seed"]
    handle = (params.get("handle") or seed).strip().lstrip("@")
    depth = params.get("depth") or "standard"
    max_depth = int(params.get("max_depth") or 1)
    max_nodes = int(params.get("max_nodes") or 6)
    follow = bool(params.get("follow_variants", True))
    top_sites = _top_for(depth)

    emails: set[str] = set()
    entities: list[Entity] = []
    signals: list[Signal] = []
    audit: list[SourceAuditEntry] = []
    bio_links: list[dict] = []
    enumerators_used: list[str] = []
    bio_fetches = 0

    deadline = time.monotonic() + max(30, config.WORKER_DEADLINE - 15)

    queue = PivotQueue(max_depth=max_depth, max_nodes=max_nodes)
    queue.push("handle", handle, depth=0)
    variants = handle_variants(handle, limit=_variant_budget(depth, follow))
    for variant in variants:
        queue.push("handle", variant, depth=0)

    if "@" in seed:
        emails.update(extract_emails(seed))

    def add_profile(source: str, value: str, url: str | None, confidence: str, via: str) -> None:
        """value is the site-scoped identifier, source is who found it. the two are kept
        apart so the same handle claimed on two sites stays two entities."""
        entities.append(
            Entity(kind="profile", value=value, source=source, url=url,
                   confidence=confidence, discovered_via=via)
        )

    while not queue.exhausted and time.monotonic() < deadline:
        node = queue.pop()
        if node is None:
            break
        node_depth, kind, value = node

        if kind == "handle":
            result = run_maigret(value, top_sites=top_sites if node_depth == 0 else max(40, top_sites // 4))
            if result.get("error"):
                audit.append(SourceAuditEntry(source=f"maigret:{value}", status="error",
                                              detail=result["error"][:250]))
            else:
                enumerators_used.append(f"maigret:{value}")
                sites = [hit["site"] for hit in result["found"]]
                for hit in result["found"]:
                    add_profile("maigret", f"{hit['site']}:{value}", hit["url"],
                                "confirmed" if hit["confidence"] == "high" else "partial",
                                "username_enumeration" if node_depth == 0 else "handle_variant")
                    for key, blob in (hit.get("ids") or {}).items():
                        if key in ("email", "mail") and isinstance(blob, str):
                            emails.update(extract_emails(blob))
                    if hit.get("url") and _is_bio_page(hit):
                        queue.push("url", hit["url"], depth=node_depth)
                signals.append(
                    Signal(worker="pivot", kind="username_presence",
                           observed={"handle": value, "sites_checked": result["top_sites"],
                                     "profiles_found": len(result["found"]), "sites": sites[:25],
                                     "tags": sorted({t for hit in result["found"] for t in hit["tags"]})[:15],
                                     # a variant is a permutation of the seed. a pivot is a handle
                                     # reached through a bio link. neither is the same person yet.
                                     "variant": value in variants,
                                     "depth": node_depth},
                           confidence="confirmed",
                           note="maigret reports bot protection and rate limits from this ip; absence is not proof")
                )
                audit.append(SourceAuditEntry(
                    source=f"maigret:{value}", status="live",
                    detail=f"{result['top_sites']} sites, {len(result['found'])} claimed, "
                           f"{result['error_mentions']} error lines"))

            sherlock = run_sherlock(value)
            if sherlock.get("error"):
                audit.append(SourceAuditEntry(source=f"sherlock:{value}", status="unavailable",
                                              detail=sherlock["error"][:200]))
            else:
                enumerators_used.append(f"sherlock:{value}")
                for hit in sherlock["found"]:
                    add_profile("sherlock", f"{hit['site']}:{value}", hit["url"], "partial",
                                "username_enumeration")
                    if hit.get("url") and _is_bio_page(hit):
                        queue.push("url", hit["url"], depth=node_depth)
                audit.append(SourceAuditEntry(source=f"sherlock:{value}", status="live",
                                              detail=f"{len(sherlock['found'])} claimed"))

        elif kind == "url":
            if bio_fetches >= MAX_BIO_FETCHES:
                continue
            bio_fetches += 1
            text, error = fetch_bio_text(value)
            if error:
                audit.append(SourceAuditEntry(source=f"bio:{value[:60]}", status="blocked", detail=error))
                continue
            links = extract_outbound_links(text, base=value)
            handles = secondary_handles(links)
            found_emails = extract_emails(text)
            emails.update(found_emails)
            bio_links.append({"from": value, "links": len(links), "handles": handles[:10],
                              "emails": found_emails[:5], "aggregator": is_aggregator(value)})
            for item in handles:
                add_profile(item["platform"], item["handle"], item["url"], "partial", "bio_link")
                entities.append(Entity(kind="handle", value=item["handle"], source=item["platform"],
                                       confidence="partial", discovered_via="bio_link"))
                if node_depth + 1 <= max_depth:
                    queue.push("handle", item["handle"], depth=node_depth + 1)
            for email in found_emails:
                entities.append(Entity(kind="email", value=email, source="bio",
                                       confidence="partial", discovered_via="bio_harvest"))
            audit.append(SourceAuditEntry(
                source=f"bio:{value[:60]}", status="live",
                detail=f"{len(links)} links, {len(handles)} platform handles, {len(found_emails)} addresses"))

    if bio_links:
        signals.append(
            Signal(worker="pivot", kind="bio_links",
                   observed={"pages": bio_links[:5], "count": len(bio_links),
                             "handles": sorted({h["handle"] for page in bio_links for h in page["handles"]})[:20],
                             "emails": sorted({e for page in bio_links for e in page["emails"]})[:10]},
                   confidence="partial",
                   note="bio links are self-published, so they are the strongest ownership evidence we get "
                        "without logging in as anyone")
        )

    if emails:
        signals.append(
            Signal(worker="pivot", kind="email_harvest",
                   observed={"emails": sorted(emails)[:10], "count": len(emails),
                             "routes": ["seed", "maigret ids", "bio text"]},
                   confidence="partial",
                   note="an address in a public bio is published, not verified; holehe decides what it is registered on")
        )

    for email in sorted(emails)[:6]:
        entities.append(Entity(kind="email", value=email, source="pivot", confidence="partial",
                               discovered_via="harvest"))

    if entities:
        graph().upsert_entities(case_id, [e.model_dump() for e in entities])

    return {
        "entities": entities,
        "signals": signals,
        "audit": audit,
        "emails": sorted(emails),
        "profiles": len([e for e in entities if e.kind == "profile"]),
        "nodes_expanded": queue.expanded,
        "enumerators": enumerators_used,
        "bio_pages": bio_fetches,
    }
