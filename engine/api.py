"""fastapi gateway. stateless routing, tier-1 in the budget, everything else dispatched.

    uvicorn engine.api:app --reload --port 8080
"""

from __future__ import annotations

import datetime as dt
import re
import secrets
import time

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from recon.sources import CAPABILITY, status_table

from . import config, queue
from .desk_api import file_new_case
from .desk_api import router as desk_router
from .persistence.graph import graph
from .schemas import (CaseStatus, Dossier, IntelResponse, Progress, StartRequest, StartResponse,
                      Surface)
from .store import store
from .workers import surface as surface_worker

app = FastAPI(title="thesleuthbooth engine", version="0.1", docs_url="/docs")
app.include_router(desk_router)

SLUG = re.compile(r"[^a-z0-9]+")


def new_case_id(seed: str) -> str:
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
    slug = SLUG.sub("", seed.lower())[:12] or "unknown"
    return f"SB-{stamp}-{slug}-{secrets.token_hex(3)}"


def expires_at(ttl_s: int) -> str:
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=ttl_s)).isoformat(timespec="seconds")


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True, "mode": config.report_mode(), "graph": graph().stats(),
            "store": store().backend, "workers": queue.WORKERS}


@app.get("/api/capabilities")
def capabilities() -> dict:
    """what the engine can and cannot reach, in the same language the dossier uses."""
    table = status_table()
    return {
        "osint": {name: {"status": entry["status"], "gives": entry["gives"],
                         "why_not": entry["why"], "implemented": entry["implemented"],
                         "reachable": entry["reachable"]}
                  for name, entry in table.items()},
        "workers": queue.WORKERS,
        "mode": config.report_mode(),
    }


@app.post("/api/cases/start", response_model=StartResponse)
def start_case(request: StartRequest) -> StartResponse:
    started = time.time()
    seed = request.seed.strip().lstrip("@")
    if not seed:
        raise HTTPException(status_code=422, detail="seed is required")

    ttl = min(request.case_ttl_s or config.CASE_TTL, config.CASE_TTL)
    case_id = new_case_id(seed)

    # ---- tier 1: synchronous, budgeted, never blocks on a slow probe ----------
    surface: Surface = surface_worker.resolve(seed, budget_ms=config.TIER1_BUDGET_MS)
    if "@" in seed and not surface.resolved:
        surface.seed = seed

    dossier = Dossier(
        case_id=case_id,
        status="running",
        created_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        expires_at=expires_at(ttl),
        mode=config.report_mode(),
        subject={
            "seed": seed,
            "seed_type": request.seed_type,
            "candidates": request.candidates,
            "depth": request.depth,
            "playlist_ids": request.playlist_ids,
            "social_sources": request.social_sources,
            "window_hours": config.CO_WATCH_WINDOW_HOURS,
            "max_depth": request.max_depth,
            "max_nodes": request.max_nodes,
            "follow_variants": request.follow_variants,
        },
        surface=surface,
        progress=Progress(total=len(queue.WORKERS), done=0,
                          workers={name: "queued" for name in queue.WORKERS}),
        timings_ms={"tier1": surface.latency_ms or 0},
        pinned=({"key": request.pin.strip().lower(), "handle": request.pin.strip(), "pinned_by": "caller"}
                if request.pin else None),
    )
    store().save(dossier, ttl_s=ttl)

    params = {
        "seed": seed,
        "seed_type": request.seed_type,
        "handle": surface.handle or seed,
        "bio": surface.bio or "",
        "avatar_url": surface.avatar_url,
        "candidates": request.candidates,
        "depth": request.depth,
        "playlist_ids": request.playlist_ids,
        "social_sources": request.social_sources,
        "window_hours": config.CO_WATCH_WINDOW_HOURS,
        "max_depth": request.max_depth,
        "max_nodes": request.max_nodes,
        "follow_variants": request.follow_variants,
    }
    dispatched = queue.dispatch(case_id, params)

    # the local dossier was saved before dispatch, so the tier-1 total has to be folded
    # into the stored copy explicitly. a lambda returning the argument would drop it.
    tier1_total = int((time.time() - started) * 1000)

    def stamp(current):
        current.timings_ms["tier1_total"] = tier1_total
        return current

    store().mutate(case_id, stamp)

    # a case that names a client and a target lands on that docket immediately, at score null,
    # and synthesis fills the verdict in. the dossier still expires; the docket line does not.
    filed = file_new_case(request.client_id, request.target, case_id, seed)

    return StartResponse(
        case_id=case_id,
        status="running",
        expires_at=dossier.expires_at,
        dispatched=dispatched,
        surface=surface,
        poll=f"/api/cases/{case_id}/intel",
        filed=filed,
    )


@app.get("/api/cases/{case_id}/intel", response_model=IntelResponse)
def case_intel(case_id: str) -> IntelResponse:
    dossier = store().load(case_id)
    if dossier is None:
        raise HTTPException(status_code=404, detail="case not found or expired (24h ttl)")
    return IntelResponse(case_id=case_id, status=dossier.status, progress=dossier.progress, dossier=dossier)


@app.get("/api/cases/{case_id}/dossier.json")
def case_dossier(case_id: str):
    dossier = store().load(case_id)
    if dossier is None:
        raise HTTPException(status_code=404, detail="case not found or expired")
    return JSONResponse(dossier.model_dump())


@app.get("/api/cases/{case_id}/briefing")
def case_briefing(case_id: str):
    """plain text, ready for any voice synthesizer. no markdown, no json."""
    from fastapi.responses import PlainTextResponse

    from .analysis.payload import plain_text

    dossier = store().load(case_id)
    if dossier is None:
        raise HTTPException(status_code=404, detail="case not found or expired")
    return PlainTextResponse(plain_text(dossier))


@app.get("/api/cases/{case_id}/candidates")
def case_candidates(case_id: str) -> dict:
    """every distinct handle the case found. variants are candidates, never matches."""
    from .analysis import disambiguate

    dossier = store().load(case_id)
    if dossier is None:
        raise HTTPException(status_code=404, detail="case not found or expired")
    return {"case_id": case_id, **disambiguate.summary(dossier)}


@app.post("/api/cases/{case_id}/pin")
def pin_case(case_id: str, body: dict) -> dict:
    """the caller says which handle is the subject. the server does not guess."""
    from .analysis import disambiguate
    from .analysis.synthesize import synthesize

    dossier = store().load(case_id)
    if dossier is None:
        raise HTTPException(status_code=404, detail="case not found or expired")
    key = str((body or {}).get("key") or "").strip()
    if not key:
        raise HTTPException(status_code=422, detail="key is required")
    result = disambiguate.apply_pin(dossier, key)
    if "error" in result:
        raise HTTPException(status_code=422, detail=result)
    store().save(dossier)
    if dossier.status in ("complete", "partial"):
        synthesize(case_id)
    return {"case_id": case_id, **result}


@app.get("/api/cases/{case_id}/ttl")
def case_ttl(case_id: str) -> dict:
    remaining = store().ttl_remaining(case_id)
    if remaining is None:
        raise HTTPException(status_code=404, detail="case not found or expired")
    return {"case_id": case_id, "ttl_remaining_s": remaining, "policy": "24h hard ttl, no extension"}


@app.delete("/api/cases/{case_id}")
def purge_case(case_id: str) -> dict:
    """opsec hygiene: the caller can make the file disappear early."""
    if store().load(case_id) is None:
        raise HTTPException(status_code=404, detail="case not found")
    store().purge(case_id)
    return {"purged": case_id}


@app.post("/api/cases/{case_id}/resynthesize")
def resynthesize(case_id: str) -> dict:
    """re-run the join without re-running collection. used after a second snapshot."""
    from .analysis.synthesize import synthesize

    if store().load(case_id) is None:
        raise HTTPException(status_code=404, detail="case not found")
    result = synthesize(case_id)
    return {"case_id": case_id, "score": (result or {}).get("score", {}).get("value")}
