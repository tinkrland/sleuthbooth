"""baseline: recent activity against this target's own history.

the engine never compares a person to a population, only to themselves over time. that
is the only comparison that survives contact with real people, and it is why the first
case on a target establishes a baseline and says so instead of pretending to a verdict.
"""

from __future__ import annotations

from ..persistence.graph import graph
from ..schemas import Dossier, Signal

# crude, named, and admitted: a keyword map is not a genre model
ROMANCE_HINTS = (
    "notebook", "before sunrise", "before sunset", "la la land", "pride and prejudice",
    "bridget jones", "titanic", "me before you", "the vow", "love actually", "about time",
    "eternal sunshine", "500 days of summer", "call me by your name", "past lives",
)


def _film_set(dossier: Dossier) -> set[str]:
    """union across every watch_profile signal: a second collection adds to the set,
    it does not replace it."""
    films: set[str] = set()
    for signal in dossier.signals:
        if signal.worker == "letterboxd" and signal.kind == "watch_profile":
            films |= set(signal.observed.get("films") or [])
    return films


def _co_watch_films(dossier: Dossier) -> list[str]:
    films: list[str] = []
    for signal in dossier.signals:
        if signal.worker == "letterboxd" and signal.kind == "temporal_cooccurrence":
            films.extend(signal.observed.get("same_film_titles") or [])
    return sorted(set(films))


def evaluate(dossier: Dossier) -> list[Signal]:
    store = graph()
    entity_key = f"seed:{dossier.subject.get('seed')}"
    out: list[Signal] = []

    films = _film_set(dossier)
    if films:
        previous = store.get_baseline(entity_key, "watch")
        if not previous:
            store.put_baseline(entity_key, "watch", {"films": sorted(films), "count": len(films)})
            out.append(
                Signal(worker="baseline", kind="baseline_established",
                       observed={"metric": "watch", "films": len(films)},
                       confidence="confirmed",
                       note="first case on this target: no prior history to deviate from yet")
            )
        else:
            prior = set(previous.get("films") or [])
            new_films = sorted(films - prior)
            if prior and new_films:
                overlap = len(films & prior) / max(1, len(films | prior))
                out.append(
                    Signal(worker="baseline", kind="watch_shift",
                           observed={"new_films": new_films[:15], "jaccard": round(overlap, 3),
                                     "prior_count": len(prior), "now_count": len(films)},
                           confidence="confirmed",
                           note="jaccard overlap against the stored watch baseline"))
            store.put_baseline(entity_key, "watch", {"films": sorted(films | prior), "count": len(films | prior)})

    co_watched = _co_watch_films(dossier)
    off_baseline = [film for film in co_watched if any(hint in film for hint in ROMANCE_HINTS)]
    off_baseline = [film for film in off_baseline if film not in films]
    if off_baseline:
        out.append(
            Signal(worker="baseline", kind="off_baseline_co_watch",
                   observed={"films": off_baseline, "target_baseline_size": len(films)},
                   confidence="partial",
                   note="romance-shaped title absent from the target's own logged films; keyword heuristic, not a genre model")
        )

    for signal in dossier.signals:
        share = signal.observed.get("late_night_share")
        if share is None or signal.worker == "baseline":
            continue
        key = f"late_night:{signal.worker}"
        previous = store.get_baseline(entity_key, key)
        if previous and isinstance(previous.get("share"), (int, float)):
            delta = round(float(share) - float(previous["share"]), 3)
            if abs(delta) >= 0.15:
                out.append(
                    Signal(worker="baseline", kind="late_night_shift",
                           observed={"source": signal.worker, "was": previous["share"], "now": share,
                                     "delta": delta},
                           confidence="confirmed")
                )
        store.put_baseline(entity_key, key, {"share": share})

    return out
