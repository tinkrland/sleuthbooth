"""ghunt adapter: does this address belong to a google account, and which one.

dormant by design. ghunt 2.x reads one base64 blob at `<HOME>/.malfrats/ghunt/creds.m`
holding cookies, osids and an android master token, all belonging to a real google account.
the desk never logs in as anyone, so until an operator hands over their own session this
adapter answers `needs-key` and says why. a skeleton that returns nothing is honest; one
that returns an empty result would be a lie about a person nobody looked at.

when a session does arrive (GHUNT_CREDS_B64, or GHUNT_CREDS_FILE pointing at ghunt's own
file) it is materialised into a throwaway home, ghunt runs against it, and the home is
deleted afterwards so a case leaves no credentials behind.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile

from ._skeleton import SourceUnavailable
from .capability import CAPABILITY

NAME = "ghunt"
CAPS = ("identity",)
IMPLEMENTED = True  # real code: it just needs a session before it can say anything
STATUS, _, WHY = CAPABILITY[NAME]

GAIA_RE = re.compile(r"Gaia ID\s*:\s*(\d+)")
LAST_EDIT_RE = re.compile(r"Last profile edit\s*:\s*([0-9/: ]+)")
NOT_FOUND = "wasn't found"


def _timeout() -> int:
    try:
        return int(os.environ.get("SLEUTH_GHUNT_TIMEOUT", "90"))
    except ValueError:
        return 90


def binary() -> str | None:
    return shutil.which("ghunt")


def creds_source() -> str:
    """which handoff route the operator used, if any: a creds file, or the blob itself."""
    if os.environ.get("GHUNT_CREDS_FILE", "").strip():
        return "file"
    if os.environ.get("GHUNT_CREDS_B64", "").strip():
        return "blob"
    return ""


def status() -> tuple[str, str]:
    """(status, why) in the same vocabulary the capability matrix uses."""
    if not binary():
        return "needs-key", "ghunt binary not installed (pip install ghunt)"
    if not creds_source():
        return ("needs-key",
                "needs an authenticated google session: set GHUNT_CREDS_B64 or GHUNT_CREDS_FILE. "
                "the desk never logs in as anyone, so this stays off until an operator hands one over")
    return "live", "session present"


def creds_home() -> tuple[str, str]:
    """put the session where ghunt 2.x looks for it, in a throwaway home."""
    source = creds_source()
    if not source:
        raise SourceUnavailable(NAME, status()[1])
    home = tempfile.mkdtemp(prefix="ghunt-")
    target = pathlib.Path(home, ".malfrats", "ghunt")
    target.mkdir(parents=True, exist_ok=True)
    if source == "file":
        shutil.copyfile(os.environ["GHUNT_CREDS_FILE"].strip(), target / "creds.m")
    else:
        (target / "creds.m").write_text(os.environ["GHUNT_CREDS_B64"].strip())
    return home, source


def lookup(email: str) -> dict:
    """ghunt email <addr> --json <file>, run inside the operator's own session."""
    tool = binary()
    if not tool:
        raise SourceUnavailable(NAME, status()[1])
    home, _ = creds_home()
    out_file = pathlib.Path(home, "out.json")
    try:
        proc = subprocess.run([tool, "email", email, "--json", str(out_file)],
                              capture_output=True, text=True, timeout=_timeout(),
                              env={**os.environ, "HOME": home})
        stdout, stderr = proc.stdout or "", proc.stderr or ""
        if proc.returncode != 0:
            lines = [line for line in (stderr or stdout).strip().splitlines() if line.strip()]
            return {"email": email, "error": (lines[-1] if lines else "ghunt failed")[:200]}
        if NOT_FOUND in stdout or NOT_FOUND in stderr:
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
        return {"email": email, "error": f"ghunt exceeded {_timeout()}s"}
    finally:
        shutil.rmtree(home, ignore_errors=True)


# a module-level `collect` keeps this adapter callable the way the registry expects, even
# though the useful entry point is lookup(): there is no handle-shaped ghunt call.
def collect(docket, handle: str):
    docket.blocked(NAME, status()[1])
    return None
