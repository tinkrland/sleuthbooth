"""disambiguation: one string is not one person.

the first live test resolved `torvalds` to a github account in portland, a steam account in
indonesia, and a letterboxd account logging jurassic world rebirth at four stars. three people,
one handle. the desk's failure mode is not "found nothing", it is "confidently briefed the wrong
man", so the disagreement has to become a decision the caller makes before anything is read as
that person's behaviour.

this module does three things and nothing else: it lists the candidates the docket can actually
support, it says which fields they disagree on, and it records the caller's pin. a pin is a
caller-supplied signal like any other, which is why it lands as `manual` and never as verified.
"""

from __future__ import annotations

import dataclasses

from .signals import BLOCKED, PARTIAL, UNAVAILABLE, Docket, Signal

PIN_KIND = "subject_pinned"


@dataclasses.dataclass
class Candidate:
    """one source's claim to be the subject, with the fields a person can be told apart by."""

    key: str          # github:torvalds, the string the caller pins
    source: str
    handle: str
    url: str | None = None
    name: str | None = None
    location: str | None = None
    created: str | None = None
    confidence: str = "confirmed"
    observations: int = 1
    evidence: list[str] = dataclasses.field(default_factory=list)

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    def label(self) -> str:
        """how the desk says it out loud: platform, then the detail that separates it."""
        bits = [self.source]
        if self.location:
            bits.append(str(self.location))
        if self.name:
            bits.append(str(self.name))
        if self.created:
            bits.append(f"since {self.created}")
        return f"{bits[0]} ({', '.join(bits[1:])})" if len(bits) > 1 else bits[0]


def candidates(docket: Docket) -> list[Candidate]:
    """every identity the docket can support, one per source. refusals are not candidates."""
    out: list[Candidate] = []
    for sig in docket.of("identity"):
        if sig.confidence in (BLOCKED, UNAVAILABLE):
            continue
        obs = sig.observed or {}
        handle = obs.get("handle") or obs.get("vanity") or obs.get("username") or docket.subject
        if not handle:
            continue
        detail = [
            f"{key}: {obs[key]}"
            for key in ("followers", "following", "public_repos", "posts", "bio", "privacy")
            if obs.get(key) not in (None, "", [], 0)
        ]
        out.append(
            Candidate(
                key=f"{sig.source}:{handle}",
                source=sig.source,
                handle=str(handle),
                url=sig.url,
                name=obs.get("name") or obs.get("display_name") or obs.get("real_name"),
                location=obs.get("location") or obs.get("country"),
                created=obs.get("created_at") or obs.get("member_since") or obs.get("created"),
                confidence=sig.confidence,
                observations=1,
                evidence=detail,
            )
        )
    return out


def disagreement(cands: list[Candidate]) -> dict[str, list[str]]:
    """the fields the candidates disagree on. agreement on nothing is not agreement."""
    fields: dict[str, list[str]] = {}
    for field in ("location", "name"):
        values = sorted({str(getattr(c, field)).strip().lower() for c in cands if getattr(c, field)})
        if len(values) > 1:
            fields[field] = values
    return fields


def needs_pin(cands: list[Candidate]) -> bool:
    """two or more identities that contradict each other on something a person would recognise."""
    return len(cands) >= 2 and bool(disagreement(cands))


def summary(docket: Docket) -> dict:
    """the disambiguation block the desk reads out, and the api returns."""
    cands = candidates(docket)
    found = disagreement(cands)
    current = pinned(docket)
    return {
        "required": needs_pin(cands) and current is None,
        "candidates": [c.to_dict() | {"label": c.label()} for c in cands],
        "disagreement": found,
        "pinned": current,
        "note": (
            "one handle, more than one person. ask which identity is the subject before reading "
            "any behaviour as theirs."
            if needs_pin(cands) and current is None
            else ""
        ),
    }


def pinned(docket: Docket) -> dict | None:
    """the pin in force, if the caller has made one."""
    for sig in docket.signals:
        if sig.kind == "manual" and sig.observed.get("pin_kind") == PIN_KIND:
            return {
                "key": sig.observed.get("key"),
                "source": sig.observed.get("source"),
                "handle": sig.observed.get("handle"),
                "url": sig.observed.get("url"),
                "excluded": list(sig.observed.get("excluded") or []),
                "pinned_by": sig.observed.get("pinned_by", "caller"),
            }
    return None


def excluded_sources(docket: Docket) -> set[str]:
    """sources the pin ruled out. their signals stay in the file, marked, never deleted."""
    pin = pinned(docket)
    if not pin:
        return set()
    return {key.split(":", 1)[0] for key in pin["excluded"]}


def in_scope(docket: Docket, source: str) -> bool:
    return source not in excluded_sources(docket)


def apply_pin(docket: Docket, key: str, pinned_by: str = "caller") -> dict:
    """record the caller's choice, and keep the others as excluded rather than deleted."""
    cands = candidates(docket)
    chosen = next((c for c in cands if c.key == key), None)
    if chosen is None:
        return {
            "error": "no such candidate",
            "key": key,
            "have": [c.key for c in cands],
            "hint": "pin one of the candidate keys exactly as returned by list_candidates",
        }
    excluded = [c.key for c in cands if c.key != key]
    docket.add(
        Signal(
            "caller",
            docket.subject,
            "manual",
            {
                "pin_kind": PIN_KIND,
                "key": chosen.key,
                "source": chosen.source,
                "handle": chosen.handle,
                "url": chosen.url,
                "excluded": excluded,
                "pinned_by": pinned_by,
                "disagreement": disagreement(cands),
            },
            chosen.url,
            PARTIAL,
            "caller-supplied: the desk cannot tell which person holds the handle, only the caller can",
        )
    )
    return {
        "pinned": chosen.key,
        "excluded": excluded,
        "sources_in_scope": sorted({c.source for c in cands if c.key == key}),
        "note": "the other identities stay in the file as excluded, not deleted. the report says so.",
    }
