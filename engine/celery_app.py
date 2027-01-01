"""celery wiring. only imported when a broker is configured, so the engine still runs
on a laptop with no redis at all.

    celery -A engine.celery_app worker -c 4 -l info
"""

from __future__ import annotations

from celery import Celery, chord, group

from . import config

app = Celery("sleuth", broker=config.BROKER_URL, backend=config.BROKER_URL)
app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=config.WORKER_DEADLINE,
    task_time_limit=config.WORKER_DEADLINE + 30,
    task_track_started=True,
)


@app.task(name="sleuth.worker")
def worker_task(name: str, case_id: str, params: dict) -> dict:
    from .queue import run_worker

    return run_worker(name, case_id, params)


@app.task(name="sleuth.synthesize")
def synthesize_task(results, case_id: str) -> None:
    from .analysis.synthesize import synthesize

    synthesize(case_id)


@app.task(name="sleuth.run_case")
def run_case(case_id: str, params: dict, names: list[str]) -> None:
    """the chord: every collector in parallel, synthesis on completion."""
    chord(group(worker_task.s(name, case_id, params) for name in names))(synthesize_task.s(case_id))
