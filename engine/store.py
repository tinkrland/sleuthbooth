"""case store. redis with a hard 24h ttl when available, in-process memory otherwise.

the ttl is not a cache setting, it is the privacy model: a dossier is evidence about a
real person, and it should evaporate whether or not anyone remembers to delete it.
"""

from __future__ import annotations

import json
import threading
import time

from . import config
from .schemas import Dossier


class CaseStore:
    def __init__(self, ttl_s: int | None = None):
        self.ttl = min(ttl_s or config.CASE_TTL, config.CASE_TTL)
        self._lock = threading.RLock()
        self._mem: dict[str, tuple[float, str]] = {}
        self._redis = None
        if config.redis_available():
            try:
                import redis

                self._redis = redis.Redis.from_url(config.REDIS_URL, decode_responses=True)
                self._redis.ping()
            except Exception:
                self._redis = None
        if self._redis is None:
            try:  # in-process redis so the ttl path is exercised even without a server
                import fakeredis

                self._redis = fakeredis.FakeRedis(decode_responses=True)
                self._fake = True
            except Exception:
                self._fake = False

    @property
    def backend(self) -> str:
        if self._redis is None:
            return "memory"
        return "fakeredis" if getattr(self, "_fake", False) else "redis"

    # ---- keys ---------------------------------------------------------------
    @staticmethod
    def _key(case_id: str) -> str:
        return f"sleuth:case:{case_id}"

    # ---- writes -------------------------------------------------------------
    def save(self, dossier: Dossier, ttl_s: int | None = None) -> None:
        ttl = min(ttl_s or self.ttl, config.CASE_TTL)
        blob = dossier.model_dump_json()
        if self._redis is not None:
            self._redis.setex(self._key(dossier.case_id), ttl, blob)
            return
        with self._lock:
            self._mem[dossier.case_id] = (time.time() + ttl, blob)

    def load(self, case_id: str) -> Dossier | None:
        if self._redis is not None:
            blob = self._redis.get(self._key(case_id))
            return Dossier.model_validate_json(blob) if blob else None
        with self._lock:
            entry = self._mem.get(case_id)
            if not entry:
                return None
            expires, blob = entry
            if time.time() > expires:
                self._mem.pop(case_id, None)
                return None
            return Dossier.model_validate_json(blob)

    def mutate(self, case_id: str, fn) -> Dossier | None:
        """read-modify-write under a lock. fn(dossier) -> dossier."""
        with self._lock:
            dossier = self.load(case_id)
            if dossier is None:
                return None
            dossier = fn(dossier) or dossier
            self.save(dossier)
            return dossier

    def ttl_remaining(self, case_id: str) -> int | None:
        if self._redis is not None:
            value = self._redis.ttl(self._key(case_id))
            return None if value is None or value < 0 else int(value)
        with self._lock:
            entry = self._mem.get(case_id)
            return None if not entry else max(0, int(entry[0] - time.time()))

    def purge(self, case_id: str) -> None:
        if self._redis is not None:
            self._redis.delete(self._key(case_id))
            return
        with self._lock:
            self._mem.pop(case_id, None)

    def dump(self, case_id: str) -> str:
        dossier = self.load(case_id)
        return dossier.model_dump_json(indent=2) if dossier else json.dumps({"error": "case not found"})


_STORE: CaseStore | None = None


def store() -> CaseStore:
    global _STORE
    if _STORE is None:
        _STORE = CaseStore()
    return _STORE
