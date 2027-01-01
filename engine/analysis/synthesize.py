"""synthesis: the join between collectors, baseline and score. runs once per case,
after the last worker lands, whether that came from a celery chord or a thread pool.
"""

from __future__ import annotations

import datetime as dt

from ..persistence.graph import graph
from ..store import store
from . import baseline, disambiguate, threat_score

VERDICT_PREFIX = {
    "high": "ASSESSMENT: elevated roster risk.",
    "elevated": "ASSESSMENT: pattern present, strength moderate.",
    "clear": "ASSESSMENT: no threshold crossed.",
    "insufficient": "ASSESSMENT: insufficient coverage.",
}


def synthesize(case_id: str) -> dict | None:
    dossier = store().load(case_id)
    if dossier is None:
        return None

    new_signals = baseline.evaluate(dossier)
    dossier.signals.extend(new_signals)

    # a pin narrows identity, never evidence: entities on other handles leave the identity graph,
    # the signals they produced stay, and the score is unaffected by construction
    dossier.excluded_entities = disambiguate.narrow(dossier)

    score = threat_score.compute(dossier)
    dossier.score = score
    dossier.verdict = f"{VERDICT_PREFIX.get(score.band, '')} {threat_score.verdict(score)}".strip()

    blocked = [a for a in dossier.source_audit if a.status in ("blocked", "unavailable", "needs-key", "error")]
    errored = [w for w, state in dossier.progress.workers.items() if state == "error"]
    dossier.status = "partial" if (blocked or errored) else "complete"
    dossier.progress.total = len(dossier.progress.workers)
    dossier.progress.done = sum(1 for v in dossier.progress.workers.values() if v in ("done", "error"))

    if dossier.created_at:
        created = dt.datetime.fromisoformat(dossier.created_at)
        dossier.progress.elapsed_ms = int((dt.datetime.now(dt.timezone.utc) - created).total_seconds() * 1000)

    entity_key = f"seed:{dossier.subject.get('seed')}"
    prior = [p for p in graph().prior_lore(entity_key, limit=5) if p["case_id"] != case_id]
    dossier.prior_lore = prior

    graph().record_case(
        case_id=case_id,
        seed=str(dossier.subject.get("seed")),
        entity_key=entity_key,
        score=score.value,
        band=score.band,
        embedding=_embedding(dossier),
    )

    store().save(dossier)
    return dossier.model_dump()


EMBEDDING_DIMS = 384


def _embedding(dossier) -> list[float] | None:
    """cheap deterministic fingerprint of the case shape, not a semantic embedding.

    good enough to make 'have i looked at this person before' cheap, and honest about
    what it is. it is exactly EMBEDDING_DIMS long because the postgres column is
    vector(384): a 32-dim digest would fail the insert, and the schema does not pad.
    """
    import hashlib

    tokens: list[str] = []
    for entity in dossier.entities[:40]:
        tokens.append(f"{entity.kind}:{entity.source}")
    for signal in dossier.signals[:40]:
        tokens.append(f"{signal.worker}:{signal.kind}")
    if not tokens:
        return None

    seed = "|".join(sorted(tokens)).encode()
    out: list[float] = []
    digest = hashlib.sha256(seed).digest()
    while len(out) < EMBEDDING_DIMS:
        out.extend(byte / 255 for byte in digest)
        digest = hashlib.sha256(digest).digest()
    return out[:EMBEDDING_DIMS]
