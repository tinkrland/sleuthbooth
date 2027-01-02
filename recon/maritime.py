"""running the osint binaries where they live: a maritime sandbox, not this box.

the enumeration tools (maigret, sherlock, holehe, ignorant) are installed in the sandbox's own venv
at /home/user/osint/bin, and this module is the one door to them. two things about maritime are easy
to get wrong and are encoded here rather than remembered:

the e2b bridge is served under /e2b, so the sdk's domain is `maritime.sh/e2b` and not `maritime.sh`.
pointing it at the bare host gives a 404 on /v2/sandboxes/{id}/connect and the sdk reports it as a
KeyError 'code', which reads like an auth failure and is not one.

and a sandbox idles to paused. connecting wakes it, so a call that arrives after the pause still
runs, but the answer arrives later than a caller expects.
"""

from __future__ import annotations

import os

OSINT_BIN = "/home/user/osint/bin"
DEFAULT_DOMAIN = "maritime.sh/e2b"


def _config() -> tuple[str, str, str]:
    token = os.environ.get("MARITIME_TOKEN", "").strip()
    sandbox = os.environ.get("MARITIME_SANDBOX", "").strip()
    domain = os.environ.get("MARITIME_E2B_DOMAIN", DEFAULT_DOMAIN).strip() or DEFAULT_DOMAIN
    return token, sandbox, domain


def status() -> tuple[str, str]:
    token, sandbox, domain = _config()
    if not token:
        return "needs-key", "MARITIME_TOKEN is not set, so the osint binaries cannot be reached"
    if not sandbox:
        return "needs-key", "MARITIME_SANDBOX is not set: name the sandbox that holds the tools"
    return "live", f"exec in {sandbox} over the e2b bridge at {domain}"


def run(command: str, sandbox_id: str | None = None, timeout: int = 600) -> dict:
    """one command inside the sandbox, with the tools' venv on PATH."""
    token, configured, domain = _config()
    sandbox_id = (sandbox_id or configured).strip()
    if not token:
        raise RuntimeError("MARITIME_TOKEN is not set")
    if not sandbox_id:
        raise RuntimeError("no sandbox id: set MARITIME_SANDBOX or pass sandbox_id")
    os.environ["E2B_API_KEY"] = token
    os.environ["E2B_DOMAIN"] = domain
    from e2b import Sandbox  # imported here so the rest of the engine does not need the sdk

    box = Sandbox.connect(sandbox_id)
    result = box.commands.run(f"export PATH={OSINT_BIN}:$PATH; {command}", timeout=timeout)
    return {"sandbox": sandbox_id, "exit_code": result.exit_code,
            "stdout": (result.stdout or "").strip(), "stderr": (result.stderr or "").strip()}


def tool_paths() -> dict:
    """which of the enumeration binaries the sandbox actually has, and where."""
    listing = run("for t in maigret sherlock holehe ignorant whatsmyname blackbird; do "
                  "printf '%s=%s\\n' $t \"$(command -v $t || echo -)\"; done", timeout=120)
    found = {}
    for line in listing["stdout"].splitlines():
        name, _, path = line.partition("=")
        if name:
            found[name] = path or "-"
    return found
