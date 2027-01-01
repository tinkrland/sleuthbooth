"""runtime configuration. every external dependency is optional, and every
fallback is named out loud so the dossier can report what it actually ran on.
"""

from __future__ import annotations

import os

# ---- store -------------------------------------------------------------------
REDIS_URL = os.environ.get("SLEUTH_REDIS_URL", "")
CASE_TTL = int(os.environ.get("SLEUTH_CASE_TTL", "86400"))  # 24h, opsec default
DATABASE_URL = os.environ.get("SLEUTH_DATABASE_URL", "")  # postgres + pgvector

# ---- queue -------------------------------------------------------------------
BROKER_URL = os.environ.get("SLEUTH_BROKER_URL", REDIS_URL)
CELERY_ALWAYS_EAGER = os.environ.get("SLEUTH_CELERY_EAGER", "").lower() in ("1", "true")

# ---- worker budgets ----------------------------------------------------------
MAIGRET_TOP_SITES = int(os.environ.get("SLEUTH_MAIGRET_TOP_SITES", "500"))
MAIGRET_TIMEOUT = int(os.environ.get("SLEUTH_MAIGRET_TIMEOUT", "30"))
HOLEHE_TIMEOUT = int(os.environ.get("SLEUTH_HOLEHE_TIMEOUT", "120"))
WORKER_DEADLINE = int(os.environ.get("SLEUTH_WORKER_DEADLINE", "180"))
TIER1_BUDGET_MS = int(os.environ.get("SLEUTH_TIER1_BUDGET_MS", "800"))

# ---- models ------------------------------------------------------------------
LLM_BASE = os.environ.get("SLEUTH_LLM_BASE", "https://api.tokenfactory.nebius.com/v1")
VISION_MODEL = os.environ.get("SLEUTH_VISION_MODEL", "nvidia/Nemotron-3.5-Super-VL")
LIVE_MODEL = os.environ.get("SLEUTH_LIVE_MODEL", "zai-org/GLM-5.3-Flash")

# ---- spotify (public playlists only) -----------------------------------------
SPOTIFY_CLIENT_ID = os.environ.get("SPOTIFY_CLIENT_ID", "")
SPOTIFY_CLIENT_SECRET = os.environ.get("SPOTIFY_CLIENT_SECRET", "")

# ---- correlation -------------------------------------------------------------
CO_WATCH_WINDOW_HOURS = float(os.environ.get("SLEUTH_CO_WATCH_WINDOW", "6"))
LATE_NIGHT_HOURS = (1, 4)


def redis_available() -> bool:
    if not REDIS_URL:
        return False
    try:
        import redis  # noqa: F401
    except ImportError:
        return False
    return True


def postgres_available() -> bool:
    if not DATABASE_URL:
        return False
    try:
        import psycopg  # noqa: F401
    except ImportError:
        return False
    return True


def broker_available() -> bool:
    return bool(BROKER_URL) and not CELERY_ALWAYS_EAGER


def report_mode() -> dict:
    """what this process is actually running on. goes into every dossier."""
    return {
        "case_store": "redis" if redis_available() else "memory",
        "entity_graph": "postgres+pgvector" if postgres_available() else "sqlite",
        "queue": "celery" if broker_available() else "inline-threads",
        "case_ttl_s": CASE_TTL,
    }
