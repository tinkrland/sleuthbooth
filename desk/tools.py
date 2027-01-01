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
            "name": "record_engagement",
            "description": "File a caller-supplied interaction with an old post (the 1:43am like on a 2021 photo). Computes how old the post was and what hour the interaction landed in.",
            "parameters": {
                "type": "object",
                "properties": {
                    "post_created_at": {"type": "string", "description": "when the post was made, ISO date or free text the caller gave"},
                    "interacted_at": {"type": "string", "description": "when the target interacted with it, ISO"},
                    "media_type": {"type": "string", "description": "photo, carousel, video, story"},
                    "author_is_caller": {"type": "boolean", "description": "true if the post is the caller's own"},
                },
                "required": ["post_created_at", "interacted_at"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_asymmetry",
            "description": "Compare the caller's unanswered message against the newest public activity already collected. Answers 'is he active and not replying' with timestamps instead of a feeling.",
            "parameters": {
                "type": "object",
                "properties": {
                    "caller_last_message_at": {"type": "string", "description": "when the caller's message went unread, ISO"},
                },
                "required": ["caller_last_message_at"],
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

    def record_engagement(self, post_created_at: str, interacted_at: str,
                          media_type: str = "photo", author_is_caller: bool = False) -> dict:
        """the years-old carousel rule, filed as caller-supplied because it always is."""
        if not self.docket:
            return {"error": "open a case first"}
        from recon.signals import PARTIAL, Signal

        post_at = _parse(post_created_at)
        seen_at = _parse(interacted_at)
        if not post_at or not seen_at:
            return {"error": "need two parseable timestamps", "got": [post_created_at, interacted_at]}
        age_days = (seen_at - post_at).days
        observed = {
            "post_created_at": post_at.isoformat(timespec="minutes"),
            "interacted_at": seen_at.isoformat(timespec="minutes"),
            "post_age_days": age_days,
            "interaction_hour": seen_at.hour,
            "media_type": (media_type or "photo").lower(),
            "author_is_caller": bool(author_is_caller),
        }
        self.docket.add(
            Signal("caller", self.docket.subject, "engagement", observed, None, PARTIAL,
                   "caller-supplied: the desk cannot see the interaction, only the caller's account of it")
        )
        deep = age_days >= 365 and not author_is_caller
        late = 0 <= seen_at.hour <= 4
        return {
            "recorded": True,
            "post_age_days": age_days,
            "interaction_hour": seen_at.hour,
            "deep_archive": deep,
            "late_night": late,
            "note": "a year-old post is profile excavation, not feed scrolling. it is still their account of it.",
        }

    def check_asymmetry(self, caller_last_message_at: str) -> dict:
        """active but ignoring: public activity newer than the unanswered message."""
        if not self.docket:
            return {"error": "open a case first"}
        from recon.signals import PARTIAL, Signal

        mine = _parse(caller_last_message_at)
        if not mine:
            return {"error": "need a parseable timestamp", "got": caller_last_message_at}
        newest, source = _newest_public_activity(self.docket)
        if not newest:
            return {"error": "no activity timestamps collected yet", "hint": "run pull_footprint first"}
        observed = {
            "caller_last_message_at": mine.isoformat(timespec="minutes"),
            "max_public_activity_at": newest.isoformat(timespec="minutes"),
            "gap_hours": round((newest - mine).total_seconds() / 3600, 2),
            "source": source,
        }
        self.docket.add(
            Signal(source or "caller", self.docket.subject, "asymmetry", observed, None, PARTIAL,
                   "the message timestamp is caller-supplied; the activity timestamp came from the source named")
        )
        return {**observed, "ignoring": observed["gap_hours"] >= 3}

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


def _parse(value: str):
    """timestamps arrive as whatever the caller typed. iso8601 or nothing."""
    import datetime as dt

    text = (value or "").strip().replace("Z", "+00:00")
    if not text:
        return None
    try:
        stamp = dt.datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%d %H:%M"):
            try:
                stamp = dt.datetime.strptime(text, fmt)
                break
            except ValueError:
                stamp = None
    if stamp is None:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=dt.timezone.utc)


def _newest_public_activity(docket):
    """the latest timestamp the docket actually holds, and which source it came from."""
    newest, source = None, None
    for sig in docket.of("activity"):
        candidates = []
        if sig.observed.get("last_seen"):
            candidates.append(sig.observed["last_seen"])
        for post in (sig.observed.get("recent") or [])[:3]:
            if post.get("at"):
                candidates.append(post["at"])
        for entry in (sig.observed.get("entries") or [])[:3]:
            if entry.get("published"):
                candidates.append(entry["published"])
        for raw in candidates:
            stamp = _parse(str(raw))
            if stamp and (newest is None or stamp > newest):
                newest, source = stamp, sig.source
    return newest, source


def _reachable() -> list[str]:
    return [name for name, (status, _, _) in CAPABILITY.items() if status == "live"]
