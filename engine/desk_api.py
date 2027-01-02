"""the docket over http: who called, whose board, which target's file.

every other endpoint in the engine is about one case and forgets it in 24 hours. these are
about the client who keeps calling back, and they outlive the case on purpose. a dossier is
evidence about a person and should evaporate; a client's roster is the client's own paperwork.

the rule from the pin holds here too: changing attention never touches evidence. muting a
target moves it off the active board and leaves its cases, its notes and its history where
they are.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from roster import Registry, roster as registry

from .store import store

router = APIRouter(prefix="/api/desk", tags=["desk"])


def desk() -> Registry:
    return registry()


def _target_or_404(target_id: str) -> dict:
    target = desk().target_by_id(target_id)
    if target is None:
        raise HTTPException(status_code=404, detail="no such target")
    return target


def _client_or_404(client_id: str) -> dict:
    client = desk().client(client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="no such client")
    return client


@router.get("/clients")
def list_clients() -> dict:
    """everyone who has rung the desk, newest first."""
    return {"clients": desk().clients()}


@router.post("/clients")
def create_client(body: dict) -> dict:
    body = body or {}
    client_id = str(body.get("client_id") or body.get("name") or "").strip()
    if not client_id:
        raise HTTPException(status_code=422, detail="client_id or name is required")
    return desk().upsert_client(client_id, name=str(body.get("name") or ""),
                                alias=str(body.get("alias") or ""))


@router.get("/who")
def who_called(alias: str) -> dict:
    """the maintenance question: this number rang, whose docket is it."""
    client = desk().who_called(alias)
    if client is None:
        raise HTTPException(status_code=404, detail="that alias is not on file")
    return client


@router.get("/clients/{client_id}/docket")
def client_docket(client_id: str) -> dict:
    board = desk().docket(client_id)
    if board is None:
        raise HTTPException(status_code=404, detail="no such client")
    return board


@router.get("/clients/{client_id}/calls")
def client_calls(client_id: str, limit: int = 20) -> dict:
    _client_or_404(client_id)
    return {"client_id": client_id, "calls": desk().calls(client_id, limit=limit)}


@router.post("/clients/{client_id}/calls")
def log_call(client_id: str, body: dict) -> dict:
    body = body or {}
    return desk().touch(client_id, subject=str(body.get("subject") or ""),
                        note=str(body.get("note") or ""), channel=str(body.get("channel") or "voice"))


@router.post("/clients/{client_id}/targets")
def add_target(client_id: str, body: dict) -> dict:
    body = body or {}
    label = str(body.get("label") or body.get("name") or "").strip()
    if not label:
        raise HTTPException(status_code=422, detail="label is required")
    aliases = [str(a) for a in (body.get("aliases") or []) if str(a).strip()]
    return desk().add_target(client_id, label, aliases=aliases, note=str(body.get("note") or ""))


@router.get("/targets/{target_id}")
def target_profile(target_id: str) -> dict:
    """one target's file, plus the live dossier when the 24h window has not closed yet."""
    target = _target_or_404(target_id)
    profile = desk().profile(target_id)
    newest = profile["cases"][0]["case_id"] if profile["cases"] else None
    dossier = store().load(newest) if newest else None
    return desk().attach_live(profile, dossier)


@router.patch("/targets/{target_id}")
def change_target(target_id: str, body: dict) -> dict:
    """mute, unmute, close, or add a handle. the file is never touched."""
    body = body or {}
    _target_or_404(target_id)
    if body.get("aliases"):
        desk().add_aliases(target_id, [str(a) for a in body["aliases"]])
    if body.get("status"):
        try:
            desk().set_status(target_id, str(body["status"]), str(body.get("why") or ""))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _target_or_404(target_id)


@router.post("/targets/{target_id}/notes")
def add_note(target_id: str, body: dict) -> dict:
    body = body or {}
    _target_or_404(target_id)
    text = str(body.get("body") or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="body is required")
    return desk().note(target_id, text, kind=str(body.get("kind") or "context"),
                       url=body.get("url") or None)


@router.post("/targets/{target_id}/cases")
def file_case(target_id: str, body: dict) -> dict:
    """attach an existing case to a target. score and band are read from the case, not guessed."""
    body = body or {}
    _target_or_404(target_id)
    case_id = str(body.get("case_id") or "").strip()
    if not case_id:
        raise HTTPException(status_code=422, detail="case_id is required")
    dossier = store().load(case_id)
    if dossier is None:
        raise HTTPException(status_code=404, detail="case not found or expired (24h ttl)")
    score = dossier.score
    profile = desk().link_case(
        target_id,
        case_id,
        seed=str(body.get("seed") or dossier.subject.get("seed") or ""),
        score=getattr(score, "value", None) if score else None,
        band=getattr(score, "band", None) if score else None,
        status=dossier.status,
        signals=len(dossier.signals),
        sources=sorted({s.worker for s in dossier.signals}),
    )
    return desk().attach_live(profile, dossier)


def file_new_case(client_id: str | None, target_label: str | None, case_id: str, seed: str) -> dict | None:
    """called by /api/cases/start when the caller named a client and a target.

    the target is created on first sight: a client who says "look at joshua again" should not
    have to file paperwork first. it is filed at score null and filled in by synthesis.
    """
    if not client_id or not target_label:
        return None
    reg = desk()
    reg.upsert_client(client_id)
    target = reg.target(client_id, target_label) or reg.add_target(client_id, target_label)
    return reg.link_case(target["target_id"], case_id, seed=seed)["target"]
