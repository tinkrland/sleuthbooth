"""findings: honest, computable observations. no vibes, no tarot.

every finding names the heuristic that produced it and the signal it came from,
so the briefing can be argued with. a finding is a prompt for the caller to look,
not a verdict about a person.
"""

from __future__ import annotations

import datetime as dt
import re

from recon.signals import Docket

MENTION = re.compile(r"@([A-Za-z0-9_.\-]{2,40})")
NAMEISH = re.compile(r"\b([A-Z][a-z]{2,12})\b")


def analyse(docket: Docket) -> list[dict]:
    findings: list[dict] = []
    findings += _late_night(docket)
    findings += _freshness(docket)
    findings += _ratio(docket)
    findings += _presence(docket)
    findings += _mentions(docket)
    findings += _silence(docket)
    findings += _collision(docket)
    findings += _deep_archive(docket)
    findings += _asymmetry(docket)
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(findings, key=lambda f: order.get(f["severity"], 3))


def _finding(severity: str, headline: str, detail: str, evidence: str, heuristic: str) -> dict:
    return {
        "severity": severity,
        "headline": headline,
        "detail": detail,
        "evidence": evidence,
        "heuristic": heuristic,
    }


def _late_night(docket: Docket) -> list[dict]:
    out = []
    for sig in docket.of("activity"):
        share = sig.observed.get("late_night_share")
        if share is None or not sig.observed.get("n"):
            continue
        if share >= 0.3:
            out.append(
                _finding(
                    "high",
                    f"{sig.source} activity concentrates between 01:00 and 04:00",
                    f"{round(share * 100)}% of the last {sig.observed['n']} timestamps fall in the 01:00-04:00 window.",
                    sig.url or "",
                    "posting-hour histogram, late-night share >= 30%",
                )
            )
        elif share >= 0.15:
            out.append(
                _finding(
                    "medium",
                    f"{sig.source} shows elevated late-night activity",
                    f"{round(share * 100)}% of sampled timestamps land in the 01:00-04:00 window.",
                    sig.url or "",
                    "posting-hour histogram, late-night share >= 15%",
                )
            )
    return out


def _freshness(docket: Docket) -> list[dict]:
    out = []
    now = dt.datetime.now(dt.timezone.utc)
    for sig in docket.of("identity"):
        created = sig.observed.get("created_at")
        if not created:
            continue
        try:
            stamp = dt.datetime.fromisoformat(str(created).replace("Z", "+00:00"))
        except ValueError:
            continue
        age = (now - stamp).days
        if age < 120:
            out.append(
                _finding(
                    "high",
                    f"{sig.source} account is {age} days old",
                    "Account age under 120 days. New accounts explain a lot and confirm nothing.",
                    sig.url or "",
                    "identity created_at age < 120 days",
                )
            )
    return out


def _ratio(docket: Docket) -> list[dict]:
    out = []
    for sig in docket.of("identity"):
        followers = sig.observed.get("followers")
        following = sig.observed.get("following") or sig.observed.get("followsCount")
        if not isinstance(followers, int) or not isinstance(following, int) or followers < 0:
            continue
        if following > 0 and followers / max(following, 1) < 0.15 and following >= 50:
            out.append(
                _finding(
                    "medium",
                    f"{sig.source} follower to following ratio is lopsided",
                    f"{followers} followers against {following} follows. Heavy follow-side activity with little return.",
                    sig.url or "",
                    "follower/following ratio < 0.15 with following >= 50",
                )
            )
    return out


def _presence(docket: Docket) -> list[dict]:
    out = []
    for sig in docket.of("identity"):
        state = sig.observed.get("online_state")
        if not state:
            continue
        if state.lower() != "offline":
            out.append(
                _finding(
                    "low",
                    f"subject was {state} on steam at intake",
                    "Presence observed at the moment of the call. Presence is not attention.",
                    sig.url or "",
                    "steam online_state != offline",
                )
            )
    return out


def _mentions(docket: Docket) -> list[dict]:
    """lateral movement: other handles and repeated first names inside the subject's own posts."""
    out = []
    for sig in docket.of("activity"):
        posts = sig.observed.get("recent") or []
        if not posts:
            continue
        handles: dict[str, int] = {}
        names: dict[str, int] = {}
        for post in posts:
            text = post.get("text") or ""
            for handle in MENTION.findall(text):
                handles[handle.lower()] = handles.get(handle.lower(), 0) + 1
            for word in NAMEISH.findall(text):
                if word.lower() in {"the", "and", "this", "that", "just", "when", "with", "from"}:
                    continue
                names[word] = names.get(word, 0) + 1
        repeated = {k: v for k, v in names.items() if v >= 3}
        if handles:
            top = ", ".join(f"@{h} x{n}" for h, n in sorted(handles.items(), key=lambda kv: -kv[1])[:5])
            out.append(
                _finding(
                    "medium",
                    "named accounts recur in the subject's own posting",
                    f"Repeated mentions: {top}.",
                    sig.url or "",
                    "mention extraction across sampled posts, >= 2 hits",
                )
            )
        if repeated:
            top = ", ".join(f"{k} x{v}" for k, v in sorted(repeated.items(), key=lambda kv: -kv[1])[:5])
            out.append(
                _finding(
                    "medium",
                    "recurring names in the subject's posting",
                    f"Repeated capitalised names: {top}. Names are not evidence, frequency is a lead.",
                    sig.url or "",
                    "capitalised-token frequency >= 3 occurrences",
                )
            )
    return out


def _silence(docket: Docket) -> list[dict]:
    out = []
    for sig in docket.of("activity"):
        last = sig.observed.get("last_seen")
        if not last:
            continue
        try:
            stamp = dt.datetime.fromisoformat(str(last).replace("Z", "+00:00"))
        except ValueError:
            continue
        days = (dt.datetime.now(dt.timezone.utc) - stamp).days
        if days >= 14:
            out.append(
                _finding(
                    "low",
                    f"{sig.source} has been quiet for {days} days",
                    "A gap in public activity. Absence is data, not a conclusion.",
                    sig.url or "",
                    "last activity older than 14 days",
                )
            )
    return out


def _deep_archive(docket: Docket) -> list[dict]:
    """the years-old carousel rule. caller-supplied, and labelled as such in the report."""
    out = []
    for sig in docket.of("engagement"):
        obs = sig.observed
        age = obs.get("post_age_days")
        if not isinstance(age, int) or age < 365 or obs.get("author_is_caller"):
            continue
        hour = obs.get("interaction_hour")
        late = isinstance(hour, int) and 0 <= hour <= 4
        carousel = str(obs.get("media_type") or "").lower() == "carousel"
        if not (late or carousel):
            continue
        shape = ", ".join(x for x in [("carousel" if carousel else ""),
                                      (f"at {hour:02d}:00" if late else "")] if x)
        out.append(
            _finding(
                "high" if (late and carousel) else "medium",
                f"engagement with a {age}-day-old post ({shape})",
                "Deliberate profile excavation rather than feed scrolling: the post is older than a year and the "
                "interaction landed in the small hours or on a multi-photo dump. Caller-supplied, not observed by the desk.",
                f"post {obs.get('post_created_at')} / interaction {obs.get('interacted_at')}",
                "post age >= 365 days AND (carousel OR 00:00-04:00), caller-supplied",
            )
        )
    return out


def _asymmetry(docket: Docket) -> list[dict]:
    """active but ignoring: the newest public timestamp beats the unanswered message."""
    out = []
    for sig in docket.of("asymmetry"):
        obs = sig.observed
        gap = obs.get("gap_hours")
        if not isinstance(gap, (int, float)) or gap < 3:
            continue
        out.append(
            _finding(
                "high",
                f"public activity {gap:.1f}h after the caller's message went unanswered",
                f"The message has been sitting since {obs.get('caller_last_message_at')} and {obs.get('source')} "
                f"shows activity at {obs.get('max_public_activity_at')}. That rules out 'he has not looked at his "
                "phone', and rules out nothing else.",
                f"{obs.get('source')} activity timestamp",
                "max public activity > caller last message AND gap >= 3h",
            )
        )
    return out


def _collision(docket: Docket) -> list[dict]:
    """the same handle is not the same person. say so before the caller builds on it."""
    places: dict[str, str] = {}
    names: dict[str, str] = {}
    for sig in docket.of("identity"):
        if sig.confidence not in ("confirmed", "partial"):
            continue
        where = sig.observed.get("location")
        if where:
            places[sig.source] = str(where).strip().lower()
        who = sig.observed.get("name") or sig.observed.get("display_name") or sig.observed.get("real_name")
        if who:
            names[sig.source] = str(who).strip().lower()
    out = []
    if len(set(places.values())) > 1:
        spread = ", ".join(f"{src}={where}" for src, where in places.items())
        out.append(
            _finding(
                "high",
                "handle collision: sources disagree on location",
                f"{spread}. a shared handle across platforms is not a shared person. treat unlinked sources as separate subjects until the caller confirms one.",
                "",
                "cross-source location disagreement",
            )
        )
    if len(set(names.values())) > 1 and len(names) > 1:
        spread = ", ".join(f"{src}={who}" for src, who in names.items())
        out.append(
            _finding(
                "medium",
                "handle collision: sources disagree on name",
                f"{spread}.",
                "",
                "cross-source name disagreement",
            )
        )
    return out
