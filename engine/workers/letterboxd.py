"""worker_letterboxd: watch activity and temporal co-occurrence.

the join is the product: same film, both logged inside the window, especially when the
film is off-baseline for the target. the honest caveat is baked into the signal, because
rss pubDate is diary-log time in each user's own timezone, so the delta carries an offset
error of up to a few hours. it narrows a window, it does not prove a sofa.
"""

from __future__ import annotations

import datetime as dt
from email.utils import parsedate_to_datetime

from recon.sources.letterboxd import fetch_entries

from .. import config
from ..schemas import Entity, Signal, SourceAuditEntry

FILM_SPLIT = ","


def _film(title: str | None) -> str:
    return (title or "").split(FILM_SPLIT)[0].strip().lower()


def _logged_at(entry: dict) -> dt.datetime | None:
    stamp = entry.get("published")
    if not stamp:
        return None
    try:
        return parsedate_to_datetime(stamp).astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def _watched_on(entry: dict) -> dt.date | None:
    raw = entry.get("watched")
    if not raw:
        return None
    try:
        return dt.date.fromisoformat(raw)
    except ValueError:
        return None


def co_occurrences(target: list[dict], other: list[dict], window_hours: float) -> list[dict]:
    """pairs of (same film, logged within window). deterministic, no model involved."""
    by_film: dict[str, list[dict]] = {}
    for entry in target:
        by_film.setdefault(_film(entry.get("title")), []).append(entry)

    hits = []
    for entry in other:
        film = _film(entry.get("title"))
        for mine in by_film.get(film, []):
            mine_at, theirs_at = _logged_at(mine), _logged_at(entry)
            if mine_at and theirs_at:
                delta_h = abs((mine_at - theirs_at).total_seconds()) / 3600
                if delta_h <= window_hours:
                    hits.append(
                        {
                            "film": film,
                            "delta_hours": round(delta_h, 2),
                            "delta_minutes": int(delta_h * 60),
                            "target_logged": mine_at.isoformat(timespec="minutes"),
                            "other_logged": theirs_at.isoformat(timespec="minutes"),
                            "target_link": mine.get("link"),
                            "other_link": entry.get("link"),
                            "basis": "pubDate",
                        }
                    )
                continue
            mine_day, theirs_day = _watched_on(mine), _watched_on(entry)
            if mine_day and theirs_day and abs((mine_day - theirs_day).days) == 0:
                hits.append(
                    {
                        "film": film,
                        "delta_hours": None,
                        "target_logged": mine_day.isoformat(),
                        "other_logged": theirs_day.isoformat(),
                        "target_link": mine.get("link"),
                        "other_link": entry.get("link"),
                        "basis": "watchedDate (same day only, no clock)",
                    }
                )
    return sorted(hits, key=lambda h: (h["delta_hours"] is None, h["delta_hours"] or 0))


def _profile(entries: list[dict]) -> dict:
    ratings = [float(e["rating"]) for e in entries if e.get("rating")]
    rewatches = [e for e in entries if e.get("rewatch")]
    films = [_film(e.get("title")) for e in entries if e.get("title")]
    return {
        "entries": len(entries),
        "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
        "rewatch_count": len(rewatches),
        "films": films,
        "latest": entries[0]["title"] if entries else None,
    }


def collect(case_id: str, params: dict, dossier) -> dict:
    target_handle = params.get("handle") or params["seed"]
    candidates = [c for c in (params.get("candidates") or []) if c and c != target_handle]
    window = float(params.get("window_hours") or config.CO_WATCH_WINDOW_HOURS)

    signals: list[Signal] = []
    entities: list[Entity] = []
    audit: list[SourceAuditEntry] = []

    try:
        _, target_entries = fetch_entries(target_handle)
    except Exception as exc:
        audit.append(SourceAuditEntry(source="letterboxd", status="blocked",
                                      detail=f"{target_handle}: {exc}"[:300]))
        return {"signals": signals, "entities": entities, "audit": audit, "co_watch": 0}

    if not target_entries:
        audit.append(SourceAuditEntry(source="letterboxd", status="blocked",
                                      detail=f"{target_handle}: feed empty or private"))
        return {"signals": signals, "entities": entities, "audit": audit, "co_watch": 0}

    entities.append(Entity(kind="profile", value=f"letterboxd:{target_handle}", source="letterboxd",
                           url=f"https://letterboxd.com/{target_handle}/", confidence="partial",
                           discovered_via="seed"))
    signals.append(
        Signal(worker="letterboxd", kind="watch_profile", observed=_profile(target_entries),
               url=f"https://letterboxd.com/{target_handle}/films/diary/", confidence="confirmed")
    )

    total_pairs = 0
    for candidate in candidates:
        try:
            _, other_entries = fetch_entries(candidate)
        except Exception as exc:
            audit.append(SourceAuditEntry(source=f"letterboxd:{candidate}", status="blocked",
                                          detail=str(exc)[:200]))
            continue
        hits = co_occurrences(target_entries, other_entries, window)
        total_pairs += len(hits)
        entities.append(Entity(kind="profile", value=f"letterboxd:{candidate}", source="letterboxd",
                               url=f"https://letterboxd.com/{candidate}/", confidence="partial",
                               discovered_via="candidate"))
        if hits:
            signals.append(
                Signal(
                    worker="letterboxd",
                    kind="temporal_cooccurrence",
                    observed={
                        "with": candidate,
                        "window_hours": window,
                        "pairs": hits[:10],
                        "pair_count": len(hits),
                        "same_film_titles": sorted({h["film"] for h in hits})[:10],
                    },
                    url=f"https://letterboxd.com/{candidate}/films/diary/",
                    confidence="partial",
                    note="rss pubDate is each user's local diary time; the delta carries a timezone offset",
                )
            )
        audit.append(
            SourceAuditEntry(source=f"letterboxd:{candidate}", status="live",
                             detail=f"{len(other_entries)} entries, {len(hits)} co-watches inside {window}h")
        )

    audit.append(SourceAuditEntry(source="letterboxd", status="live",
                                  detail=f"{len(target_entries)} entries for {target_handle}"))
    return {"signals": signals, "entities": entities, "audit": audit, "co_watch": total_pairs,
            "target_entries": target_entries}
