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

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile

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


GAIA_RE = re.compile(r"Gaia ID\s*:\s*(\d+)")
LAST_EDIT_RE = re.compile(r"Last profile edit\s*:\s*([0-9/: ]+)")
GHUNT_NOT_FOUND = "wasn't found"


def ghunt_creds_source() -> str:
    """which handoff route the operator used, if any: a creds file, or the blob itself."""
    if os.environ.get("GHUNT_CREDS_FILE", "").strip():
        return "file"
    if os.environ.get("GHUNT_CREDS_B64", "").strip():
        return "blob"
    return ""


def _ghunt_home() -> tuple[str, str]:
    """put the session where ghunt 2.x looks for it, in a throwaway home.

    ghunt reads <HOME>/.malfrats/ghunt/creds.m: a base64 blob holding cookies, osids and
    an android master token. we never log in as anyone, so the session is always the
    operator's own, handed over deliberately. the temp home is deleted afterwards so a
    case leaves no credentials behind.
    """
    source = ghunt_creds_source()
    if not source:
        return "", "ghunt needs a session: set GHUNT_CREDS_B64 or GHUNT_CREDS_FILE"
    home = tempfile.mkdtemp(prefix="ghunt-")
    target = pathlib.Path(home, ".malfrats", "ghunt")
    target.mkdir(parents=True, exist_ok=True)
    if source == "file":
        shutil.copyfile(os.environ["GHUNT_CREDS_FILE"].strip(), target / "creds.m")
    else:
        (target / "creds.m").write_text(os.environ["GHUNT_CREDS_B64"].strip())
    return home, source


def ghunt_status() -> tuple[bool, str]:
    binary = _which("ghunt")
    if not binary:
        return False, "ghunt not installed"
    if not ghunt_creds_source():
        return False, "ghunt installed but no session: set GHUNT_CREDS_B64 or GHUNT_CREDS_FILE"
    return True, "ghunt configured"


def run_ghunt(email: str) -> dict:
    """ghunt email <addr> --json <file>, run inside the operator's session."""
    binary = _which("ghunt")
    if not binary:
        return {"error": "ghunt not installed", "email": email}
    home, note = _ghunt_home()
    if not home:
        return {"error": note, "email": email}
    out_file = pathlib.Path(home, "out.json")
    try:
        proc = subprocess.run([binary, "email", email, "--json", str(out_file)],
                              capture_output=True, text=True, timeout=config.GHUNT_TIMEOUT,
                              env={**os.environ, "HOME": home})
        stdout, stderr = proc.stdout or "", proc.stderr or ""
        if proc.returncode != 0:
            lines = [line for line in (stderr or stdout).strip().splitlines() if line.strip()]
            return {"error": (lines[-1] if lines else "ghunt failed")[:200], "email": email}
        if GHUNT_NOT_FOUND in stdout or GHUNT_NOT_FOUND in stderr:
            return {"email": email, "found": False}

        payload = {}
        if out_file.is_file():
            try:
                payload = json.loads(out_file.read_text())
            except json.JSONDecodeError:
                payload = {}
        gaia = GAIA_RE.search(stdout)
        last_edit = LAST_EDIT_RE.search(stdout)
        gaia_id = gaia.group(1) if gaia else (payload.get("personId") if isinstance(payload, dict) else None)
        return {
            "email": email,
            "found": bool(gaia_id or payload),
            "gaia_id": gaia_id,
            "last_profile_edit": last_edit.group(1).strip() if last_edit else None,
            "containers": sorted(payload.get("sourceIds", {})) if isinstance(payload, dict) else [],
            "raw": stdout[-1500:],
        }
    except subprocess.TimeoutExpired:
        return {"error": f"ghunt exceeded {config.GHUNT_TIMEOUT}s", "email": email}
    finally:
        shutil.rmtree(home, ignore_errors=True)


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
