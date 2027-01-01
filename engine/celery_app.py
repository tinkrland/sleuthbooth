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


@app.task(name="sleuth.run_stage")
def run_stage(case_id: str, params: dict, names: list[str]) -> list[str]:
    """one stage: every worker in it in parallel, the stage returns when they are all in."""
    chord(group(worker_task.s(name, case_id, params) for name in names))(synthesize_stage.s())


@app.task(name="sleuth.synthesize_stage")
def synthesize_stage(results=None) -> list:
    """chord callback. does nothing but close the stage so the next one can start."""
    return results or []


@app.task(name="sleuth.run_stages")
def run_stages(case_id: str, params: dict, stages: list[list[str]]) -> None:
    """the pipeline: stage 1, then stage 2..n in parallel, then synthesis.

    a chain of chords, because stage 2 reads what stage 1 wrote to the case store. the
    inline thread-pool path in queue.py does exactly the same thing in the same order.
    """
    from celery import chain

    steps = [run_stage.s(case_id, params, stage) for stage in stages]
    chain(*steps)(synthesize_task.si(case_id))
