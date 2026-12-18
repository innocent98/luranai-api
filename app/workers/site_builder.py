"""The Site Builder's own arq worker: `arq app.workers.site_builder.WorkerSettings`.

A DEDICATED queue (`SITE_BUILDER_QUEUE_NAME`) keeps minutes-long, model-bound generations away from
the main worker's latency-sensitive jobs (WhatsApp, e-mail, ingestion), and lets this worker scale
or stop on its own. The main worker never reads this queue.
"""

from __future__ import annotations

import asyncio
from uuid import UUID

from arq.connections import RedisSettings
from arq.cron import cron
from loguru import logger

from app.core.config import settings
from app.db.session import SessionLocal
from app.site_builder import jobs


def _run_generation_sync(job_id: str) -> str:
    db = SessionLocal()
    try:
        return jobs.run_generation(db, UUID(job_id))
    finally:
        db.close()


def _reap_sync() -> int:
    db = SessionLocal()
    try:
        return jobs.reap_stalled_jobs(db)
    finally:
        db.close()


async def run_site_generation(ctx: dict, job_id: str) -> str:
    """Run one generation. The model and DB calls are blocking, so they run in a thread."""
    status = await asyncio.to_thread(_run_generation_sync, job_id)
    logger.info("site generation {} finished: {}", job_id, status)
    return status


async def reap_stalled_site_jobs(ctx: dict) -> int:
    reaped = await asyncio.to_thread(_reap_sync)
    if reaped:
        logger.warning("reaped {} stalled site generation jobs", reaped)
    return reaped


class WorkerSettings:
    functions = [run_site_generation]
    cron_jobs = [
        cron(reap_stalled_site_jobs, minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55})
    ]
    queue_name = settings.SITE_BUILDER_QUEUE_NAME
    redis_settings = RedisSettings.from_dsn(settings.REDIS_URL)
    max_jobs = settings.SITE_BUILDER_WORKER_CONCURRENCY
    job_timeout = settings.SITE_BUILDER_JOB_TIMEOUT_S
    max_tries = 1  # never re-run a model call automatically: a crash is reaped and made free
    keep_result = 3600
