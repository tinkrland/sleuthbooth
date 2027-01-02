"""the dossier contract. this is the only thing clients depend on: a voice agent,
a cli, a dashboard, or a webhook all read this json and nothing else.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Confidence = Literal["confirmed", "partial", "blocked", "unavailable"]
CaseStatus = Literal["running", "complete", "partial", "failed"]
Band = Literal["clear", "elevated", "high", "insufficient"]


class StartRequest(BaseModel):
    seed: str = Field(description="username, handle, display name, email, or profile url")
    seed_type: Literal["username", "email", "url", "auto"] = "auto"
    candidates: list[str] = Field(
        default_factory=list,
        description="third-party handles to correlate against (the recurring name in his posts)",
    )
    playlist_ids: list[str] = Field(default_factory=list, description="public spotify playlist ids to read added_at from")
    social_sources: list[str] = Field(default_factory=lambda: ["bluesky", "github"])
    depth: Literal["surface", "standard", "deep"] = "standard"
    case_ttl_s: int | None = Field(default=None, description="override the 24h default, never above it")
    max_depth: int = Field(default=1, ge=0, le=3, description="how many pivots deep to recurse")
    max_nodes: int = Field(default=6, ge=1, le=25, description="hard ceiling on expanded nodes")
    follow_variants: bool = Field(default=True, description="enumerate tyler_, tylerr, nottyler too")
    pin: str | None = Field(
        default=None,
        description="handle the caller has already confirmed as the subject; other handles stay as candidates",
    )
    client_id: str | None = Field(
        default=None, description="the caller's account, so the case lands on their docket"
    )
    target: str | None = Field(
        default=None,
        description="which target on that docket this case is about: a label or any handle already on file",
    )


class Entity(BaseModel):
    kind: Literal["handle", "email", "profile", "person", "google_account"]
    value: str
    source: str
    url: str | None = None
    confidence: Confidence = "confirmed"
    discovered_via: str = "seed"


class Signal(BaseModel):
    worker: str
    kind: str
    observed: dict[str, Any]
    url: str | None = None
    confidence: Confidence = "confirmed"
    note: str = ""


class Indicator(BaseModel):
    id: str
    label: str
    weight: int
    evidence: list[str] = Field(default_factory=list)
    capped: bool = False


class Score(BaseModel):
    value: int | None
    band: Band
    confidence: Confidence
    rationale: str
    indicators: list[Indicator] = Field(default_factory=list)


class SourceAuditEntry(BaseModel):
    source: str
    status: Literal["live", "needs-key", "blocked", "unavailable", "error"]
    detail: str = ""


class Progress(BaseModel):
    total: int = 0
    done: int = 0
    workers: dict[str, str] = Field(default_factory=dict)  # worker -> queued|running|done|error
    elapsed_ms: int | None = None


class Surface(BaseModel):
    """tier 1. everything in here is served in under 800ms or not at all."""
    seed: str
    resolved: bool = False
    handle: str | None = None
    display_name: str | None = None
    bio: str | None = None
    avatar_url: str | None = None
    avatar_tags: list[str] = Field(default_factory=list)
    avatar_tags_cached: bool = False
    followers: int | None = None
    account_created: str | None = None
    sources: list[str] = Field(default_factory=list)
    latency_ms: int | None = None


class Dossier(BaseModel):
    case_id: str
    status: CaseStatus = "running"
    created_at: str
    expires_at: str
    mode: dict[str, Any] = Field(default_factory=dict)
    subject: dict[str, Any] = Field(default_factory=dict)
    surface: Surface | None = None
    progress: Progress = Field(default_factory=Progress)
    entities: list[Entity] = Field(default_factory=list)
    signals: list[Signal] = Field(default_factory=list)
    score: Score | None = None
    verdict: str | None = None
    source_audit: list[SourceAuditEntry] = Field(default_factory=list)
    timings_ms: dict[str, int] = Field(default_factory=dict)
    prior_lore: list[dict[str, Any]] = Field(default_factory=list)
    pinned: dict[str, Any] | None = Field(default=None, description="the handle the caller pinned as the subject")
    excluded: list[str] = Field(default_factory=list, description="handles ruled out by that pin")
    excluded_entities: int = Field(default=0, description="entities dropped from identity by the pin")


class StartResponse(BaseModel):
    """what POST /api/cases/start returns. tier-1 only, always under budget."""
    case_id: str
    status: CaseStatus
    expires_at: str
    dispatched: list[str]
    surface: Surface
    poll: str
    filed: dict[str, Any] | None = Field(
        default=None, description="the docket target this case was filed on, when the caller named one"
    )


class IntelResponse(BaseModel):
    case_id: str
    status: CaseStatus
    progress: Progress
    dossier: Dossier
