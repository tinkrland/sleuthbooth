"""worker_email_recon: stage 2. email to account reverse lookup.

stage 1 hands over addresses; this worker asks which platforms already know them. that
is the pivot that survives a changed username: he can be `tyler_` on instagram and
`tdawg` on hinge, and the address is the only thread that connects them.

holehe is the workhorse. ghunt (google account) needs authenticated cookies, so it is
wired but honestly reported as unconfigured until GHUNT_COOKIES exists, because the
alternative is pretending.

rate limits are real and the audit says so: holehe from a datacenter ip is loud, and a
negative is not proof of absence.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess

from .. import config
from ..pivot import extract_emails
from ..schemas import Entity, Signal, SourceAuditEntry

MAX_EMAILS = 3

USED_RE = re.compile(r"\[\+\]\s*([A-Za-z0-9._\-]+)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}")


def _which(binary: str) -> str | None:
    return shutil.which(binary)


def run_holehe(email: str) -> dict:
    binary = _which("holehe")
    if not binary:
        return {"error": "holehe not installed"}
    cmd = [binary, email, "--only-used", "--no-color", "--no-clear", "-T", "10"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=config.HOLEHE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"error": f"holehe exceeded {config.HOLEHE_TIMEOUT}s", "email": email}
    used = USED_RE.findall(proc.stdout or "")
    return {"email": email, "registered_on": sorted({u.strip() for u in used if u.strip()})}


def ghunt_status() -> tuple[bool, str]:
    """ghunt needs a logged-in google session cookie file. we never log in as anyone,
    so this stays off until the operator supplies their own cookies for their own
    account. reported, never faked."""
    binary = _which("ghunt")
    if not binary:
        return False, "ghunt not installed"
    if not os.environ.get("GHUNT_COOKIES"):
        return False, "ghunt installed but GHUNT_COOKIES is unset: it needs an authenticated google session"
    return True, "ghunt configured"


def run_ghunt(email: str) -> dict:
    binary = _which("ghunt")
    cookies = os.environ.get("GHUNT_COOKIES", "")
    if not binary or not cookies:
        return {"error": "ghunt not configured"}
    try:
        proc = subprocess.run([binary, "email", email, "--json", cookies],
                              capture_output=True, text=True, timeout=config.HOLEHE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"error": f"ghunt exceeded {config.HOLEHE_TIMEOUT}s"}
    if proc.returncode != 0:
        return {"error": (proc.stderr or "ghunt failed")[:200]}
    return {"email": email, "raw": (proc.stdout or "")[:2000],
            "google_account": '"accountId"' in (proc.stdout or "")}


def emails_for(dossier, params: dict) -> list[str]:
    """every address the case already holds, cheapest source first."""
    out: list[str] = []
    seed = str(params.get("seed") or "")
    out.extend(extract_emails(seed))
    for entity in dossier.entities:
        if entity.kind == "email" and entity.value and entity.value not in out:
            out.append(entity.value)
    for text in (params.get("bio") or "", params.get("description") or ""):
        for email in extract_emails(text):
            if email not in out:
                out.append(email)
    return out


def collect(case_id: str, params: dict, dossier) -> dict:
    emails = emails_for(dossier, params)
    signals: list[Signal] = []
    entities: list[Entity] = []
    audit: list[SourceAuditEntry] = []

    if not emails:
        audit.append(SourceAuditEntry(
            source="holehe", status="blocked",
            detail="no address reached stage 2: stage 1 found no public email, so there is nothing to reverse-look-up",
        ))
        return {"signals": signals, "entities": entities, "audit": audit, "emails_checked": 0}

    configured, why = ghunt_status()
    if not configured:
        audit.append(SourceAuditEntry(source="ghunt", status="needs-key", detail=why))

    for email in emails[:MAX_EMAILS]:
        result = run_holehe(email)
        if result.get("error"):
            audit.append(SourceAuditEntry(source=f"holehe:{email}", status="error",
                                          detail=result["error"][:250]))
            continue

        registered = result["registered_on"]
        sensitive = sorted({site for site in registered if site.lower() in config.SENSITIVE_SITES})
        entities.append(Entity(kind="email", value=email, source="holehe", confidence="confirmed",
                               discovered_via="stage2_lookup"))
        for site in registered:
            entities.append(Entity(kind="profile", value=f"{site}:{email}", source="holehe",
                                   confidence="confirmed", discovered_via="email_lookup"))

        observed = {"email": email, "registered_count": len(registered),
                    "registered_on": registered[:40], "sensitive": sensitive}
        if configured:
            ghunt = run_ghunt(email)
            observed["google_account"] = bool(ghunt.get("google_account"))
            if ghunt.get("error"):
                audit.append(SourceAuditEntry(source=f"ghunt:{email}", status="error",
                                              detail=ghunt["error"][:200]))

        signals.append(
            Signal(worker="email_recon", kind="email_registration", observed=observed,
                   confidence="confirmed",
                   note="holehe is heavily rate limited from datacenter ips; a negative is not proof of absence")
        )
        audit.append(SourceAuditEntry(
            source=f"holehe:{email}", status="live",
            detail=f"{len(registered)} registrations, {len(sensitive)} dating-shaped"
                   + (f" ({', '.join(sensitive[:4])})" if sensitive else "")))

    return {"signals": signals, "entities": entities, "audit": audit,
            "emails_checked": min(len(emails), MAX_EMAILS), "emails_seen": len(emails)}
