"""the desk's callable tool surface.

these are the functions the voice model calls mid-sentence. they are deliberately
small and fast to serialize, because every one of them costs the caller silence.
"""

from __future__ import annotations

import json
import os
import pathlib

from brief.analyse import analyse
from brief.render import render
from recon.signals import Docket
from recon.sources import CAPABILITY, collect_all

TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "open_case",
            "description": "Open an investigation file on one subject handle. Call once per subject, before any collection.",
            "parameters": {
                "type": "object",
                "properties": {
                    "handle": {"type": "string", "description": "the handle the caller gave, lowercase, no @"},
                    "context": {"type": "string", "description": "one line of what the caller says the situation is"},
                },
                "required": ["handle"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pull_footprint",
            "description": "Run public-source collection across every reachable platform for the open case. Takes a few seconds. Returns counts and identity basics only.",
            "parameters": {
                "type": "object",
                "properties": {
                    "handle": {"type": "string", "description": "handle to collect on; omit to use the open case subject"},
                    "sources": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "optional subset: github, bluesky, letterboxd, steam",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_activity",
            "description": "Return the activity read for one source: posting-hour histogram, late-night share, recent items.",
            "parameters": {
                "type": "object",
                "properties": {"source": {"type": "string"}},
                "required": ["source"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_observation",
            "description": "Record something the caller saw with their own eyes (a like, a follower, a 02:14am venmo). Goes in the file as caller-supplied, never as verified.",
            "parameters": {
                "type": "object",
                "properties": {
                    "what": {"type": "string", "description": "the observation, in the caller's own words"},
                    "when": {"type": "string", "description": "when they saw it, free text"},
                },
                "required": ["what"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "flag_signal",
            "description": "Flag a pattern as worth reporting. Use after collection, not before.",
            "parameters": {
                "type": "object",
                "properties": {
                    "headline": {"type": "string"},
                    "why": {"type": "string", "description": "the reasoning, one clause"},
                },
                "required": ["headline"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "source_audit",
            "description": "Report which sources are reachable, which refuse, and which do not exist. Call this when asked about a platform the desk cannot see.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "file_briefing",
            "description": "Write the finished situation report to disk and return its path plus the assessment paragraph. Call once, at the end of the intake.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

BRIEF_DIR = os.environ.get("SLEUTH_BRIEF_DIR", "briefings")


class IntakeDesk:
    """one call, one docket, one caller. state lives here and nowhere else."""

    def __init__(self, brief_dir: str = BRIEF_DIR):
        self.docket: Docket | None = None
        self.context: str = ""
        self.flags: list[dict] = []
        self.brief_dir = brief_dir
        self.brief_path: str | None = None

    # ---- tool implementations ------------------------------------------------
    def open_case(self, handle: str, context: str = "") -> dict:
        handle = handle.strip().lstrip("@")
        self.docket = Docket(handle)
        self.context = context
        return {"case_open": True, "subject": handle, "reachable_sources": _reachable()}

    def pull_footprint(self, handle: str | None = None, sources: list[str] | None = None) -> dict:
        if not self.docket:
            handle = (handle or "").strip().lstrip("@")
            if not handle:
                return {"error": "no case open and no handle supplied"}
            self.open_case(handle)
        assert self.docket
        tried = collect_all(self.docket, self.docket.subject, only=sources)
        identities = []
        for sig in self.docket.of("identity"):
            if sig.confidence in ("blocked", "unavailable"):
                continue
            identities.append(
                {
                    "source": sig.source,
                    "handle": sig.observed.get("handle") or sig.observed.get("vanity"),
                    "followers": sig.observed.get("followers"),
                    "created": sig.observed.get("created_at") or sig.observed.get("member_since"),
                    "url": sig.url,
                }
            )
        blocked = [s.source for s in self.docket.signals if s.confidence in ("blocked", "unavailable")]
        return {
            "subject": self.docket.subject,
            "sources_run": tried,
            "observations": len(self.docket.usable()),
            "identities": identities,
            "blocked_or_unavailable": sorted(set(blocked)),
            "activity_sources": [s.source for s in self.docket.of("activity")],
        }

    def read_activity(self, source: str) -> dict:
        if not self.docket:
            return {"error": "no case open"}
        for sig in self.docket.of("activity"):
            if sig.source != source:
                continue
            obs = dict(sig.observed)
            obs.pop("entries", None) if len(json.dumps(obs)) > 2500 else None
            return {"source": source, "url": sig.url, **obs}
        return {"error": f"no activity collected from {source}", "have": [s.source for s in self.docket.of("activity")]}

    def record_observation(self, what: str, when: str = "") -> dict:
        if not self.docket:
            return {"error": "open a case first"}
        from recon.signals import Signal

        self.docket.add(
            Signal("caller", self.docket.subject, "manual", {"what": what, "when": when}, None, "partial",
                   "caller-supplied, not verified by the desk")
        )
        return {"recorded": what, "total_caller_observations": len(self.docket.of("manual"))}

    def flag_signal(self, headline: str, why: str = "") -> dict:
        self.flags.append({"headline": headline, "why": why, "source": "desk"})
        return {"flagged": headline, "flags": len(self.flags)}

    def source_audit(self) -> dict:
        return {
            name: {"status": status, "gives": gives, "why_not": why}
            for name, (status, gives, why) in CAPABILITY.items()
        }

    def file_briefing(self) -> dict:
        if not self.docket:
            return {"error": "no case open"}
        findings = analyse(self.docket)
        findings += [
            {"severity": "medium", "headline": f["headline"], "detail": f["why"], "evidence": "", "heuristic": "desk flag"}
            for f in self.flags
        ]
        markdown = render(self.docket, findings)
        pathlib.Path(self.brief_dir).mkdir(parents=True, exist_ok=True)
        from brief.render import _case_id

        path = pathlib.Path(self.brief_dir) / f"{_case_id(self.docket)}.md"
        path.write_text(markdown)
        self.brief_path = str(path)
        self.docket.save(str(path).replace(".md", ".json"))
        return {
            "written": str(path),
            "findings": len(findings),
            "assessment": markdown.split("## 4. assessment")[1].split("## 5.")[0].strip(),
        }

    # ---- dispatch -----------------------------------------------------------
    def dispatch(self, name: str, args: dict) -> dict:
        fn = getattr(self, name, None)
        if not callable(fn):
            return {"error": f"unknown tool {name}"}
        try:
            return fn(**args) if args else fn()
        except TypeError as exc:
            return {"error": f"bad arguments for {name}: {exc}"}
        except Exception as exc:
            return {"error": f"{name} failed: {exc}"}


def _reachable() -> list[str]:
    return [name for name, (status, _, _) in CAPABILITY.items() if status == "live"]
