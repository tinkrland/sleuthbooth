"""worker_email_recon: stage 2. email to account reverse lookup.

stage 1 hands over addresses; this worker asks which platforms already know them. that
is the pivot that survives a changed username: he can be `tyler_` on instagram and
`tdawg` on hinge, and the address is the only thread that connects them.

holehe is the workhorse. ghunt answers the question holehe cannot: does this address
belong to a google account, and which one. it needs a real google session, so it stays
off until the operator hands one over as GHUNT_CREDS_B64 or GHUNT_CREDS_FILE, and it is
reported as unconfigured until then rather than guessed at.

rate limits are real and the audit says so: holehe from a datacenter ip is loud, and a
negative is not proof of absence.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess

from recon.sources import ghunt as ghunt_source

from .. import config
from ..pivot import extract_emails
from ..schemas import Entity, Signal, SourceAuditEntry

MAX_EMAILS = 3

USED_RE = re.compile(r"\[\+\]\s*([A-Za-z0-9._\-]+)")
PHONE_RE = re.compile(r"\+?\d[\d\s().\-]{7,17}\d")
# ignorant takes the dialling code as its own argument, so the number has to be split before it is
# asked. longest match first, or 1 would swallow 1x numbers that belong to another country
DIAL_CODES = ("1", "7", "20", "27", "30", "31", "32", "33", "34", "36", "39", "40", "41", "43",
              "44", "45", "46", "47", "48", "49", "51", "52", "54", "55", "56", "57", "58", "60",
              "61", "62", "63", "64", "65", "66", "81", "82", "84", "86", "90", "91", "92", "94",
              "95", "98", "212", "213", "216", "218", "220", "221", "233", "234", "254", "255",
              "256", "260", "263", "264", "351", "352", "353", "358", "380", "420", "421", "852",
              "880", "886", "961", "962", "971", "972", "973", "974", "977")


def split_phone(phone: str) -> tuple[str | None, str]:
    """country code and subscriber number, the two things ignorant wants separately."""
    digits = re.sub(r"\D", "", phone or "")
    for code in sorted(DIAL_CODES, key=len, reverse=True):
        if digits.startswith(code) and len(digits) > len(code) + 4:
            return code, digits[len(code):]
    return None, digits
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


def run_ignorant(phone: str) -> dict:
    """phone to account reverse lookup, the same trick as holehe with a number instead of an address.

    mobile dating apps have no public usernames, so a handle sweep returns nothing and the number is
    the only thread. ignorant asks the sign-up and password-reset endpoints which platforms already
    know it. a hit proves an account exists; it cannot say whether he opened the app this year, and
    the note says so rather than implying activity.
    """
    binary = _which("ignorant")
    if not binary:
        return {"error": "ignorant not installed", "phone": phone}
    code, subscriber = split_phone(phone)
    if not code:
        return {"error": "ignorant needs a dialling code and this number has none", "phone": phone}
    try:
        proc = subprocess.run([binary, code, subscriber, "--only-used", "--no-color", "-T", "8"],
                              capture_output=True, text=True, timeout=config.HOLEHE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"error": f"ignorant exceeded {config.HOLEHE_TIMEOUT}s", "phone": phone}
    used = USED_RE.findall(proc.stdout or "")
    return {"phone": phone, "registered_on": sorted({u.strip() for u in used if u.strip()}),
            "note": "account existence only: last active is unobservable via public routes"}


def phones_for(dossier, params: dict) -> list[str]:
    """numbers come from the caller, the same way addresses do, and are never guessed."""
    found: list[str] = []
    supplied = params.get("phones") or params.get("phone") or []
    if isinstance(supplied, str):
        supplied = [supplied]
    for value in supplied:
        if value:
            found.append(str(value).strip())
    for entity in getattr(dossier, "entities", []) or []:
        kind = getattr(entity, "kind", "")
        value = getattr(entity, "value", "")
        if kind == "phone" and value:
            found.append(str(value))
        elif value and PHONE_RE.fullmatch(str(value).strip()):
            found.append(str(value).strip())
    return sorted(set(found))


def ghunt_status() -> tuple[bool, str]:
    status, why = ghunt_source.status()
    return status == "live", why


def run_ghunt(email: str) -> dict:
    """delegate to the adapter, which owns the session and the throwaway home."""
    try:
        return ghunt_source.lookup(email)
    except ghunt_source.SourceUnavailable as exc:
        return {"error": str(exc), "email": email}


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
            observed["google_account"] = bool(ghunt.get("found"))
            if ghunt.get("error"):
                audit.append(SourceAuditEntry(source=f"ghunt:{email}", status="error",
                                              detail=ghunt["error"][:200]))
            elif ghunt.get("found"):
                observed["gaia_id"] = ghunt.get("gaia_id")
                entities.append(Entity(kind="google_account", value=email, source="ghunt",
                                       confidence="confirmed", discovered_via="stage2_lookup"))
                signals.append(Signal(
                    worker="email_recon", kind="google_account_presence",
                    observed={"email": email, "gaia_id": ghunt.get("gaia_id"),
                              "containers": ghunt.get("containers") or [],
                              "last_profile_edit": ghunt.get("last_profile_edit")},
                    confidence="confirmed"))
                audit.append(SourceAuditEntry(
                    source=f"ghunt:{email}", status="live",
                    detail=f"google account gaia {ghunt.get('gaia_id') or 'unknown'}"))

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
