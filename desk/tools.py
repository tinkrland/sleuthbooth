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
from recon import identity
from recon.signals import Docket
from recon.sources import CAPABILITY, collect_all, evidence
from roster import Registry, roster_if_present
from .memory import Memory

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
            "name": "list_candidates",
            "description": "List every identity the collection can support for this handle, and which fields they disagree on. Use when one handle looks like more than one person.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pin_subject",
            "description": "Record which candidate identity the caller says is the subject. Call only after they choose. Excluded identities stay in the file, marked.",
            "parameters": {
                "type": "object",
                "properties": {"key": {"type": "string", "description": "the candidate key exactly as list_candidates returned it, e.g. github:torvalds"}},
                "required": ["key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_evidence",
            "description": "File something the caller describes or uploads, extracting handles, urls, dates and times from their words. Goes in as caller-supplied, never verified.",
            "parameters": {
                "type": "object",
                "properties": {
                    "description": {"type": "string", "description": "what they saw, in their own words, with any handle, url or date they mention"},
                    "path": {"type": "string", "description": "optional path to an uploaded screenshot"},
                },
                "required": ["description"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recall_prior",
            "description": "What this caller has asked about before, newest first. Use when they say they called about this before, or ask what the desk already has.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_docket",
            "description": "Open this caller's docket: every target on it, which are active, which are muted, and what the desk already concluded about each. Use at the start of a repeat call, or when they ask who they have asked about before.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_target",
            "description": "Put a name on the caller's docket with whatever handles they have for him. Idempotent: the same label twice is the same target.",
            "parameters": {
                "type": "object",
                "properties": {
                    "label": {"type": "string", "description": "the name the caller uses for him, e.g. joshua"},
                    "handles": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "handles, emails or numbers the caller knows for him",
                    },
                    "why": {"type": "string", "description": "one line of context, in their words"},
                },
                "required": ["label"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "target_profile",
            "description": "What the desk already has on one target: every case filed, what it scored, what the caller told us. Read this before collecting on someone who is already on the docket.",
            "parameters": {
                "type": "object",
                "properties": {"label": {"type": "string", "description": "the name on the docket"}},
                "required": ["label"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mute_target",
            "description": "Take a target off the active board because the caller is not asking about them anymore. Keeps the file, the cases and the notes. Call only when they say someone is over.",
            "parameters": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "why": {"type": "string", "description": "their words for why, e.g. 'over since october'"},
                },
                "required": ["label"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "unmute_target",
            "description": "Put a muted target back on the active board. Nothing is re-collected: the file never went anywhere.",
            "parameters": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "why": {"type": "string", "description": "their words for why, e.g. 'he is back'"},
                },
                "required": ["label"],
            },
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

    def __init__(self, brief_dir: str = BRIEF_DIR, memory: Memory | None = None, caller: str = "local",
                 roster: Registry | None = None):
        self.docket: Docket | None = None
        self.context: str = ""
        self.flags: list[dict] = []
        self.brief_dir = brief_dir
        self.brief_path: str | None = None
        self.caller = caller or "local"
        self.memory = memory if memory is not None else Memory()
        self.reused: dict | None = None
        self._roster = roster

    # ---- tool implementations ------------------------------------------------
    def open_case(self, handle: str, context: str = "") -> dict:
        handle = handle.strip().lstrip("@")
        self.docket = Docket(handle)
        self.context = context
        self.reused = None
        prior = [c for c in self.memory.prior_cases(self.caller) if c.get("subject") == handle]
        self.memory.remember_caller(self.caller, handle, context)
        opened = {
            "case_open": True,
            "subject": handle,
            "reachable_sources": _reachable(),
            "prior_cases_on_this_subject": len(prior),
            "last_asked": prior[0]["at"] if prior else None,
        }
        docket = self._docket_context(handle)
        if docket:
            opened["docket"] = docket
        return opened

    def pull_footprint(self, handle: str | None = None, sources: list[str] | None = None,
                       fresh: bool = False, quiet_since: str | None = None) -> dict:
        """collect, then report what the counters did. `quiet_since` is the caller's own claim about
        when the subject last replied: with it, a counter that moved is the finding."""
        if not self.docket:
            handle = (handle or "").strip().lstrip("@")
            if not handle:
                return {"error": "no case open and no handle supplied"}
            self.open_case(handle)
        assert self.docket
        subject = self.docket.subject

        reused = None
        if not fresh:
            restored = self.memory.restore(subject, self.caller)
            if restored:
                cached, meta = restored
                reused = meta | {"signals_added": self._merge(cached)}
                self.reused = reused

        tried = []
        if reused is None:
            tried = collect_all(self.docket, subject, only=sources, quiet_since=quiet_since)
            self.memory.save(subject, self.docket, self.caller)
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
        excluded = identity.excluded_sources(self.docket)
        for entry in identities:
            entry["excluded"] = entry["source"] in excluded
        result = {
            "subject": self.docket.subject,
            "sources_run": tried,
            "observations": len(self.docket.usable()),
            "identities": identities,
            "blocked_or_unavailable": sorted(set(blocked)),
            "activity_sources": [s.source for s in self.docket.of("activity")],
            "disambiguation": identity.summary(self.docket),
        }
        if reused:
            result["reused"] = {
                "age_minutes": reused["age_minutes"],
                "saved_at": reused["saved_at"],
                "note": "this is the desk's earlier collection on this subject, not a fresh run. say how old it is.",
            }
        return result

    def read_activity(self, source: str) -> dict:
        if not self.docket:
            return {"error": "no case open"}
        if not identity.in_scope(self.docket, source):
            pin = identity.pinned(self.docket) or {}
            return {
                "error": f"{source} was excluded by the caller's pin",
                "pinned": pin.get("key"),
                "hint": "the caller said this identity is not the subject, so its behaviour is not theirs",
            }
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

    def list_candidates(self) -> dict:
        if not self.docket:
            return {"error": "open a case first"}
        return identity.summary(self.docket)

    def pin_subject(self, key: str) -> dict:
        if not self.docket:
            return {"error": "open a case first"}
        result = identity.apply_pin(self.docket, key)
        if "error" not in result:
            self.memory.save(self.docket.subject, self.docket, self.caller)
        return result

    def add_evidence(self, description: str, path: str = "") -> dict:
        if not self.docket:
            return {"error": "open a case first"}
        sig = evidence.file_evidence(self.docket, description, path or None)
        self.memory.save(self.docket.subject, self.docket, self.caller)
        return {
            "filed": True,
            "source": sig.source,
            "confidence": sig.confidence,
            "handles": sig.observed.get("handles"),
            "urls": sig.observed.get("urls"),
            "dates": sig.observed.get("dates"),
            "times": sig.observed.get("times"),
            "platforms": sig.observed.get("platforms"),
            "attachment": sig.observed.get("attachment"),
            "note": sig.note,
        }

    def recall_prior(self) -> dict:
        cases = self.memory.prior_cases(self.caller)
        result: dict = {"caller": self.caller, "count": len(cases), "prior_cases": cases}
        registry = self._roster or roster_if_present()
        board = registry.docket(self.caller) if registry is not None else None
        if board:
            result["docket"] = {
                "active": [t["label"] for t in board["targets"]["active"]],
                "muted": [t["label"] for t in board["targets"]["muted"]],
                "closed": [t["label"] for t in board["targets"]["closed"]],
                "counts": board["counts"],
                "note": "the docket is the long memory. the snapshot cache above expires in minutes.",
            }
        return result

    # ---- the docket ----------------------------------------------------------
    @property
    def roster(self) -> Registry:
        """the front desk's paperwork. opened on first use, never on import."""
        if self._roster is None:
            self._roster = Registry()
        return self._roster

    def _target_line(self, target: dict) -> dict:
        return {
            "target": target["label"],
            "status": target["status"],
            "why": target["status_note"] or None,
            "handles": target["aliases"],
            "checks": target["checks"],
            "last_checked": target["last_checked"],
            "last_score": target["last_score"],
            "last_band": target["last_band"],
        }

    def _docket_context(self, handle: str) -> dict | None:
        """what this caller's docket already holds for this handle, if they have one.

        reads without creating. a first-time caller should not have a client file opened on them
        because they said a name, and a case that was never filed on a docket must not make one.
        """
        registry = self._roster or roster_if_present()
        if registry is None:
            return None
        client = registry.client(self.caller)
        if client is None:
            return None
        registry.touch(self.caller, subject=handle)
        target = registry.target(client["client_id"], handle)
        if target is None:
            return {
                "known_client": client["client_id"],
                "calls_before": client["calls"],
                "target": None,
                "note": "this caller has a docket. this handle is not on it.",
            }
        profile = registry.profile(target["target_id"])
        return {
            "known_client": client["client_id"],
            "calls_before": client["calls"],
            "target": self._target_line(target),
            "prior_cases": len(profile["cases"]),
            "last_note": profile["notes"][0]["body"] if profile["notes"] else None,
            "summary": profile["summary"],
        }

    def open_docket(self) -> dict:
        """the board: active, muted, closed. muting is a change of attention, not of fact."""
        self.roster.touch(self.caller, subject="docket opened")
        board = self.roster.docket(self.caller)
        return {
            "client": board["client"]["client_id"],
            "calls_before": max(0, board["client"]["calls"] - 1),
            "active": [self._target_line(t) for t in board["targets"]["active"]],
            "muted": [self._target_line(t) for t in board["targets"]["muted"]],
            "closed": [self._target_line(t) for t in board["targets"]["closed"]],
            "counts": board["counts"],
            "last_call": board["last_call"],
            "note": "muted means the caller stopped asking about them. the file, the cases and the"
                    " notes are still there, and unmuting costs nothing.",
        }

    def add_target(self, label: str, handles: list[str] | None = None, why: str = "") -> dict:
        target = self.roster.add_target(self.caller, label, aliases=handles or [], note=why)
        board = self.roster.docket(self.caller)
        return {
            "added": target["label"],
            "status": target["status"],
            "handles": target["aliases"],
            "target_id": target["target_id"],
            "docket": board["counts"],
            "note": "the docket is not a collection. pull_footprint is what collects.",
        }

    def target_profile(self, label: str) -> dict:
        target = self.roster.target(self.caller, label)
        if target is None:
            return {"error": f"nothing on file for {label}",
                    "on_the_docket": [t["label"] for t in self.roster.targets(self.caller)]}
        profile = self.roster.profile(target["target_id"])
        return {
            "target": target["label"],
            "status": target["status"],
            "why": target["status_note"] or None,
            "handles": target["aliases"],
            "summary": profile["summary"],
            "cases": profile["cases"][:5],
            "notes": profile["notes"][:5],
            "status_history": profile["status_history"][-3:],
            "note": "case ids older than 24h point at dossiers the engine has already dropped."
                    " the verdict survives. the evidence does not, by design.",
        }

    def mute_target(self, label: str, why: str = "") -> dict:
        return self._set_status(label, "muted", why, "muted")

    def unmute_target(self, label: str, why: str = "") -> dict:
        return self._set_status(label, "active", why, "unmuted")

    def _set_status(self, label: str, status: str, why: str, verb: str) -> dict:
        target = self.roster.target(self.caller, label)
        if target is None:
            return {"error": f"no target {label} on this docket",
                    "on_the_docket": [t["label"] for t in self.roster.targets(self.caller)]}
        updated = self.roster.set_status(target["target_id"], status, why)
        profile = self.roster.profile(updated["target_id"])
        return {
            verb: updated["label"],
            "status": updated["status"],
            "why": why or None,
            "cases_kept": len(profile["cases"]),
            "notes_kept": len(profile["notes"]),
            "note": "the file stays. this changes what the desk is watching, not what it found.",
        }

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

    def _merge(self, cached: Docket) -> int:
        """fold a snapshot into the live docket without duplicating or overwriting caller work."""
        have = {(s.source, s.kind, s.collected_at, (s.url or "")) for s in self.docket.signals}
        added = 0
        for sig in cached.signals:
            key = (sig.source, sig.kind, sig.collected_at, (sig.url or ""))
            if key in have:
                continue
            self.docket.add(sig)
            have.add(key)
            added += 1
        return added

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
