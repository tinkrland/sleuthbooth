"""task plumbing. one `execute` used by celery tasks and by the inline thread pool,
so the collector code has no idea which one is running it.
"""

from __future__ import annotations

from . import queue
from .schemas import Dossier, Entity, Signal, SourceAuditEntry
from .store import store

WORKER_MODULES = {
    "pivot": "engine.workers.pivot",
    "email_recon": "engine.workers.email_recon",
    "letterboxd": "engine.workers.letterboxd",
    "spotify": "engine.workers.spotify",
    "streams": "engine.workers.streams",
    "social_diff": "engine.workers.social_diff",
    "vision": "engine.workers.vision",
    "forensics": "engine.workers.forensics",
    "resolve": "engine.workers.resolve",
}


def build_params(dossier: Dossier) -> dict:
    """everything a worker needs, flattened out of the dossier."""
    subject = dossier.subject or {}
    surface = dossier.surface
    return {
        "seed": subject.get("seed"),
        "seed_type": subject.get("seed_type", "auto"),
        "handle": (surface.handle if surface and surface.handle else subject.get("seed")),
        "bio": surface.bio if surface else "",
        "avatar_url": surface.avatar_url if surface else None,
        "candidates": subject.get("candidates") or [],
        "playlist_ids": subject.get("playlist_ids") or [],
        "social_sources": subject.get("social_sources") or ["bluesky", "github"],
        "window_hours": subject.get("window_hours"),
        "depth": subject.get("depth", "standard"),
        "max_depth": subject.get("max_depth"),
        "max_nodes": subject.get("max_nodes"),
        "follow_variants": subject.get("follow_variants", True),
    }


def execute(worker: str, case_id: str, params: dict) -> dict:
    """run one collector and fold its output into the dossier."""
    import importlib

    dossier = store().load(case_id)
    if dossier is None:
        return {"error": "case not found"}

    module = importlib.import_module(WORKER_MODULES[worker])
    result = module.collect(case_id, params, dossier) or {}

    def apply(current: Dossier) -> Dossier:
        for entity in result.get("entities") or []:
            entity = entity if isinstance(entity, Entity) else Entity(**entity)
            if not any(e.kind == entity.kind and e.value == entity.value and e.source == entity.source
                       for e in current.entities):
                current.entities.append(entity)
        for signal in result.get("signals") or []:
            current.signals.append(signal if isinstance(signal, Signal) else Signal(**signal))
        for entry in result.get("audit") or []:
            current.source_audit.append(
                entry if isinstance(entry, SourceAuditEntry) else SourceAuditEntry(**entry)
            )
        return current

    store().mutate(case_id, apply)
    return {k: v for k, v in result.items() if k not in ("entities", "signals", "audit")}


def worker_names() -> list[str]:
    return list(WORKER_MODULES)


__all__ = ["execute", "build_params", "worker_names", "queue"]
