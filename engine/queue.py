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

# the pipeline is staged because stage 2 consumes stage 1's output: email recon cannot
# reverse-look-up addresses the pivot has not found yet. stages run in order, workers
# inside a stage run in parallel.
STAGES: list[list[str]] = [
    ["pivot"],
    ["email_recon", "letterboxd", "spotify", "streams", "social_diff", "vision"],
    # stage 3 correlates what stages 1 and 2 already brought back, so it can only run
    # once their signals are in the dossier. it makes no network calls of its own.
    ["forensics"],
    # stage 4 resolves the whole dossier into people, so it runs last of all.
    ["resolve"],
]
WORKERS = [worker for stage in STAGES for worker in stage]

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


def _run_stage(names: list[str], case_id: str, params: dict) -> None:
    futures = [_POOL.submit(run_worker, name, case_id, params) for name in names]
    for future in futures:
        try:
            future.result(timeout=config.WORKER_DEADLINE)
        except Exception:
            pass


def dispatch(case_id: str, params: dict, workers: list[str] | None = None) -> list[str]:
    """run the stages in order, then synthesize. returns the workers dispatched."""
    if workers:
        stages = [workers]
    else:
        stages = STAGES
    names = [name for stage in stages for name in stage]

    if config.broker_available():
        try:
            from .celery_app import run_stages

            run_stages.delay(case_id, params, stages)
            return names
        except Exception:
            pass  # fall through to inline

    def drive() -> None:
        for stage in stages:
            _run_stage(stage, case_id, params)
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
