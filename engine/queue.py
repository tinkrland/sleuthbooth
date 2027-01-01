"""fan-out. celery chord when a broker exists, a thread pool otherwise.

both paths run the same worker functions and write the same store keys, so
GET /api/cases/{id}/intel behaves identically either way. that is the whole point
of decoupling: the queue is an implementation detail of latency, not of contract.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import config
from .schemas import SourceAuditEntry
from .store import store

WORKERS = ["footprint", "letterboxd", "spotify", "social_diff", "vision"]

_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="sleuth")
_ACTIVE: dict[str, list] = {}
_ACTIVE_LOCK = threading.Lock()


def _mark(case_id: str, worker: str, state: str) -> None:
    def apply(dossier):
        dossier.progress.workers[worker] = state
        dossier.progress.done = sum(1 for v in dossier.progress.workers.values() if v in ("done", "error"))
        dossier.progress.total = len(dossier.progress.workers)
        return dossier

    store().mutate(case_id, apply)


def run_worker(worker: str, case_id: str, params: dict) -> dict:
    """execute one collector and fold its output into the dossier. never raises."""
    from .tasks import execute

    _mark(case_id, worker, "running")
    started = time.time()
    try:
        result = execute(worker, case_id, params)
        state = "error" if result.get("error") else "done"
    except Exception as exc:  # a broken collector must not take the case down
        result = {"error": f"{type(exc).__name__}: {exc}"}
        state = "error"

    elapsed = int((time.time() - started) * 1000)

    def apply(dossier):
        dossier.timings_ms[f"worker:{worker}"] = elapsed
        if result.get("error"):
            dossier.source_audit.append(
                SourceAuditEntry(source=worker, status="error", detail=str(result["error"])[:300])
            )
        return dossier

    store().mutate(case_id, apply)
    _mark(case_id, worker, state)
    return result


def _synthesize(case_id: str) -> None:
    from .analysis.synthesize import synthesize

    synthesize(case_id)


def dispatch(case_id: str, params: dict, workers: list[str] | None = None) -> list[str]:
    """fan out every worker, then synthesize. returns the workers dispatched."""
    names = workers or WORKERS
    if config.broker_available():
        try:
            from .celery_app import run_case

            run_case.delay(case_id, params, names)
            return names
        except Exception:
            pass  # fall through to inline

    def drive() -> None:
        futures = [_POOL.submit(run_worker, name, case_id, params) for name in names]
        for future in futures:
            try:
                future.result(timeout=config.WORKER_DEADLINE)
            except Exception:
                pass
        _synthesize(case_id)

    thread = threading.Thread(target=drive, name=f"chord-{case_id}", daemon=True)
    with _ACTIVE_LOCK:
        _ACTIVE[case_id] = [thread]
    thread.start()
    return names


def wait(case_id: str, timeout: float = 240) -> None:
    """test helper: block until the inline chord for this case finishes."""
    with _ACTIVE_LOCK:
        threads = _ACTIVE.get(case_id, [])
    for thread in threads:
        thread.join(timeout)
