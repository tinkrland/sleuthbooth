"""one handle is not one person, and stage 1 deliberately finds more handles than the caller gave.

pivot enumerates variants on purpose: tyler, tyler_, tylerr, nottyler. those are candidates, never
matches. this module turns that difference into a decision the caller can make over REST, which is
what a decoupled engine owes a thin voice client: the server does not guess which string the caller
meant, it asks.

a pin narrows identity, never evidence. signals stay in the dossier and the score is unaffected,
because excluding a handle is a statement about who the subject is not, not a reason to delete what
a source said.
"""

from __future__ import annotations

from ..schemas import Dossier, Entity


def handle_of(entity: Entity) -> str | None:
    """the handle an entity carries, whether it is a bare handle or a platform profile."""
    if entity.kind == "handle":
        return entity.value.strip() or None
    if entity.kind == "profile" and ":" in entity.value:
        return entity.value.split(":", 1)[1].strip() or None
    if entity.kind == "profile":
        return entity.value.strip() or None
    return None


def candidates(dossier: Dossier) -> list[dict]:
    """every distinct handle the case found, the seed first, with the sources behind each."""
    seed = str(dossier.subject.get("seed") or "").strip().lower()
    table: dict[str, dict] = {}
    for entity in dossier.entities:
        handle = handle_of(entity)
        if not handle:
            continue
        key = handle.lower()
        row = table.setdefault(key, {
            "key": key,
            "handle": handle,
            "sources": [],
            "observations": 0,
            "is_seed": key == seed,
        })
        if entity.source not in row["sources"]:
            row["sources"].append(entity.source)
        row["observations"] += 1
    rows = sorted(table.values(), key=lambda r: (not r["is_seed"], -r["observations"], r["key"]))
    for row in rows:
        row["sources"].sort()
    return rows


def summary(dossier: Dossier) -> dict:
    rows = candidates(dossier)
    pinned = dossier.pinned
    return {
        "required": len(rows) >= 2 and not pinned,
        "candidates": rows,
        "pinned": pinned,
        "excluded": list(dossier.excluded),
        "note": (
            "stage 1 found more than one handle. variants are candidates, not matches: pin the one "
            "the caller means, or say that the case should stay unmerged."
            if len(rows) >= 2 and not pinned
            else ""
        ),
    }


def apply_pin(dossier: Dossier, key: str, pinned_by: str = "caller") -> dict:
    rows = candidates(dossier)
    chosen = next((row for row in rows if row["key"] == (key or "").strip().lower()), None)
    if chosen is None:
        return {
            "error": "no such candidate",
            "key": key,
            "have": [row["key"] for row in rows],
            "hint": "pin one of the candidate keys exactly as returned by GET /api/cases/{id}/candidates",
        }
    dossier.pinned = {"key": chosen["key"], "handle": chosen["handle"], "pinned_by": pinned_by}
    dossier.excluded = [row["key"] for row in rows if row["key"] != chosen["key"]]
    return summary(dossier)


def narrow(dossier: Dossier) -> int:
    """drop entities on other handles, returning how many were excluded. nothing is deleted."""
    if not dossier.pinned:
        return 0
    key = str(dossier.pinned.get("key") or "").lower()
    kept = [entity for entity in dossier.entities
            if (handle_of(entity) or "").strip().lower() in ("", key)]
    dropped = len(dossier.entities) - len(kept)
    dossier.entities = kept
    return dropped
