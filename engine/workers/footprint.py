"""worker_footprint: seed expansion.

maigret does the 2,500-site username enumeration, holehe does the email-to-account
reverse lookup. both are real binaries, both are slow, and both are rate limited by
whatever ip they run behind. the dossier reports the errors, not just the hits.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile

from .. import config
from ..persistence.graph import graph
from ..schemas import Entity, Signal, SourceAuditEntry

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

# platforms where a registration is itself the finding
SENSITIVE_SITES = {
    "hinge", "tinder", "bumble", "grindr", "okcupid", "plenty of fish", "poF".lower(),
    "onlyfans", "ashleymadison", "feeld", "coffee meets bagel", "happn", "badoo",
}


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

    found = []
    for site_name, blob in data.items():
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
    errors = len(re.findall(r"error", (proc.stderr or "").lower()))
    return {"handle": handle, "top_sites": top, "found": found, "error_mentions": errors}


def run_holehe(email: str) -> dict:
    binary = _which("holehe")
    if not binary:
        return {"error": "holehe not installed"}
    cmd = [binary, email, "--only-used", "--no-color", "--no-clear", "-T", "10"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=config.HOLEHE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"error": f"holehe exceeded {config.HOLEHE_TIMEOUT}s", "email": email}
    used = re.findall(r"\[\+\]\s*([A-Za-z0-9._\-]+)", proc.stdout or "")
    return {"email": email, "registered_on": sorted(set(used))}


def collect(case_id: str, params: dict, dossier) -> dict:
    seed = params["seed"]
    emails: set[str] = set(params.get("emails") or [])
    if "@" in seed and params.get("seed_type") in ("email", "auto"):
        emails.add(seed)

    entities: list[Entity] = []
    signals: list[Signal] = []
    audit: list[SourceAuditEntry] = []

    handle = params.get("handle") or seed
    if "@" not in handle:
        result = run_maigret(handle, top_sites=_top_for(params.get("depth")))
        if result.get("error"):
            audit.append(SourceAuditEntry(source="maigret", status="error", detail=result["error"][:300]))
        else:
            for hit in result["found"]:
                entities.append(
                    Entity(
                        kind="profile",
                        value=f"{hit['site']}:{handle}",
                        source="maigret",
                        url=hit["url"],
                        confidence="confirmed" if hit["confidence"] == "high" else "partial",
                        discovered_via="username_enumeration",
                    )
                )
            for hit in result["found"]:
                for key, value in (hit.get("ids") or {}).items():
                    if key in ("email", "mail") and isinstance(value, str):
                        for found_mail in EMAIL_RE.findall(value):
                            emails.add(found_mail.lower())
            signals.append(
                Signal(
                    worker="footprint",
                    kind="username_presence",
                    observed={
                        "handle": handle,
                        "sites_checked": result["top_sites"],
                        "profiles_found": len(result["found"]),
                        "sites": [h["site"] for h in result["found"]][:25],
                        "tags": sorted({t for h in result["found"] for t in h["tags"]})[:15],
                    },
                    confidence="confirmed",
                    note="maigret reports bot protection and rate limits from this ip; absence is not proof",
                )
            )
            audit.append(
                SourceAuditEntry(
                    source="maigret",
                    status="live",
                    detail=f"{result['top_sites']} sites, {len(result['found'])} claimed, "
                           f"{result['error_mentions']} error lines",
                )
            )
    else:
        audit.append(SourceAuditEntry(source="maigret", status="blocked", detail="seed is an email, not a username"))

    # emails from the bio text we already hold
    for text in (params.get("bio") or "", params.get("description") or ""):
        for found_mail in EMAIL_RE.findall(text or ""):
            emails.add(found_mail.lower())

    for email in sorted(emails)[:2]:
        result = run_holehe(email)
        if result.get("error"):
            audit.append(SourceAuditEntry(source="holehe", status="error", detail=result["error"][:300]))
            continue
        registered = result["registered_on"]
        sensitive = sorted({site for site in registered if site.lower() in SENSITIVE_SITES})
        entities.append(
            Entity(kind="email", value=email, source="holehe", confidence="confirmed", discovered_via="harvest")
        )
        for site in registered:
            entities.append(
                Entity(kind="profile", value=f"{site}:{email}", source="holehe", confidence="confirmed",
                       discovered_via="email_lookup")
            )
        signals.append(
            Signal(
                worker="footprint",
                kind="email_registration",
                observed={"email": email, "registered_count": len(registered),
                          "registered_on": registered[:40], "sensitive": sensitive},
                confidence="confirmed",
                note="holehe is heavily rate limited from datacenter ips; a negative is not proof of absence",
            )
        )
        audit.append(
            SourceAuditEntry(source="holehe", status="live",
                             detail=f"{email}: {len(registered)} registrations, {len(sensitive)} sensitive")
        )

    if entities:
        graph().upsert_entities(case_id, [e.model_dump() for e in entities])

    return {"entities": entities, "signals": signals, "audit": audit,
            "emails": sorted(emails), "profiles": len([e for e in entities if e.kind == "profile"])}


def _top_for(depth: str | None) -> int:
    return {"surface": 40, "standard": config.MAIGRET_TOP_SITES, "deep": 2500}.get(depth or "standard",
                                                                                config.MAIGRET_TOP_SITES)
