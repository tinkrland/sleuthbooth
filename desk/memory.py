"""session memory: the same subject should not be collected twice in one evening.

a caller who rings back at 2:40am about the same handle does not need the desk to re-run four
adapters to learn what it learned at 2:10. this store keeps the last collection per caller and
subject, with a short ttl, and hands it back with its age attached so the desk can say how old
the picture is instead of implying it is live.

two rules keep it honest. a snapshot is never presented as fresh, and it is never a substitute
for a source: it is the desk's own earlier work, quoted back with a timestamp. the file is plain
json under `.state/memory`, because a cache you cannot read is a cache you cannot trust.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import time

from recon.signals import Docket, Signal

DEFAULT_ROOT = os.environ.get("SLEUTH_MEMORY_DIR", ".state/memory")
DEFAULT_TTL = int(os.environ.get("SLEUTH_MEMORY_TTL", "1800"))


class Memory:
    """snapshots and caller history, both on disk, both disposable."""

    def __init__(self, root: str = DEFAULT_ROOT, ttl_s: int = DEFAULT_TTL):
        self.root = pathlib.Path(root)
        self.ttl_s = int(ttl_s)

    # ---- snapshots -----------------------------------------------------------
    def _path(self, subject: str, caller: str = "") -> pathlib.Path:
        digest = hashlib.sha256(f"{caller}:{subject}".lower().encode()).hexdigest()[:16]
        return self.root / "snapshots" / f"{digest}.json"

    def save(self, subject: str, docket: Docket, caller: str = "") -> str:
        path = self._path(subject, caller)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "subject": subject,
            "caller": caller,
            "saved_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "saved_ts": time.time(),
            "docket": docket.to_dict(),
        }, indent=1))
        return str(path)

    def load(self, subject: str, caller: str = "") -> dict | None:
        path = self._path(subject, caller)
        if not path.exists():
            return None
        try:
            blob = json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        age = time.time() - float(blob.get("saved_ts") or 0)
        if age > self.ttl_s:
            return None
        return blob | {"age_s": round(age, 1), "age_minutes": round(age / 60, 1)}

    def restore(self, subject: str, caller: str = "") -> tuple[Docket, dict] | None:
        """a docket rebuilt from the snapshot, plus the metadata the desk has to disclose."""
        blob = self.load(subject, caller)
        if not blob:
            return None
        docket = Docket(blob.get("subject") or subject)
        for raw in (blob.get("docket") or {}).get("signals", []):
            try:
                docket.add(Signal(**raw))
            except TypeError:
                continue
        return docket, {"age_minutes": blob["age_minutes"], "saved_at": blob["saved_at"],
                        "observations": len(docket.signals)}

    def forget(self, subject: str, caller: str = "") -> bool:
        path = self._path(subject, caller)
        if path.exists():
            path.unlink()
            return True
        return False

    # ---- caller history ------------------------------------------------------
    def _caller_path(self, caller: str) -> pathlib.Path:
        digest = hashlib.sha256((caller or "local").lower().encode()).hexdigest()[:16]
        return self.root / "callers" / f"{digest}.json"

    def remember_caller(self, caller: str, subject: str, note: str = "") -> dict:
        path = self._caller_path(caller)
        path.parent.mkdir(parents=True, exist_ok=True)
        blob = {"caller": caller or "local", "cases": []}
        if path.exists():
            try:
                blob = json.loads(path.read_text())
            except ValueError:
                pass
        entry = {"subject": subject, "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                 "note": note}
        blob["cases"] = ([entry] + [c for c in blob.get("cases", []) if c.get("subject") != subject])[:20]
        path.write_text(json.dumps(blob, indent=1))
        return entry

    def prior_cases(self, caller: str) -> list[dict]:
        """what this caller has asked about before, newest first. empty is a normal answer."""
        path = self._caller_path(caller)
        if not path.exists():
            return []
        try:
            blob = json.loads(path.read_text())
        except ValueError:
            return []
        return list(blob.get("cases") or [])
