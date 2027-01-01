"""worker_resolve: stage 4. one person, many accounts, or the honest admission of many.

the only stage that sees the whole dossier at once, which is why it runs last. it resolves
identifiers into people, and it is deliberately stingy: a handle permutation with nothing
else behind it stays two people, because a generator can invent a variant for anyone.

the dating-platform flag comes from config.SENSITIVE_SITES, so "this resolved person also
holds a dating-shaped account" is answered by the resolution rather than guessed per source.
"""

from __future__ import annotations

from .. import config
from ..analysis.resolve import resolve
from ..schemas import Entity, Signal, SourceAuditEntry


def collect(case_id: str, params: dict, dossier) -> dict:
    resolution = resolve(dossier.entities, config.SENSITIVE_SITES)
    clusters = resolution["clusters"]
    signals: list[Signal] = []
    entities: list[Entity] = []
    audit: list[SourceAuditEntry] = []

    if not clusters:
        audit.append(SourceAuditEntry(
            source="resolve", status="live",
            detail=(f"{resolution['identifiers']} identifier(s) and no join survived corroboration: "
                    "a handle permutation on its own is a candidate, not a person"),
        ))
        return {"signals": signals, "entities": entities, "audit": audit,
                "clusters": 0, "resolved_people": 0}

    for cluster in clusters:
        entities.append(Entity(kind="person", value=cluster["label"], source="resolve",
                               confidence=cluster["confidence"], discovered_via="stage4_resolution"))

    every_confirmed = all(cluster["confidence"] == "confirmed" for cluster in clusters)
    dating = sorted({platform for cluster in clusters
                     for platform in (cluster.get("platforms") or [])
                     if platform in config.SENSITIVE_SITES})
    signals.append(
        Signal(
            worker="resolve", kind="identity_cluster", observed=resolution,
            confidence="confirmed" if every_confirmed else "partial",
            note=("a cluster is a join the dossier can support, not a claim about who someone is. "
                  "email local-part joins stay partial because firstname@ is not ownership"),
        )
    )
    audit.append(SourceAuditEntry(
        source="resolve", status="live",
        detail=(f"{resolution['identifiers']} identifiers joined by {resolution['edges']} edge(s) into "
                f"{resolution['resolved_people']} person(s) across "
                f"{len({s for c in clusters for s in c['sources']})} source(s)"
                + (f"; dating-shaped: {', '.join(dating[:4])}" if dating else "")),
    ))
    return {"signals": signals, "entities": entities, "audit": audit,
            "clusters": len(clusters), "resolved_people": resolution["resolved_people"]}
