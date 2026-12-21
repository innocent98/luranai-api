"""The engine as the chat API's `JobRunner`, and the worker function that runs a queued chat job.

`EngineJobRunner.submit(job, sink)` only queues: it puts the job (`ChatJob.to_dict`) on the Site Builder's
dedicated arq queue and returns, as the runner contract in `chat/runner.py` asks. The Site Builder worker
(`app/workers/site_builder.py: run_site_chat_job`) rebuilds it with `ChatJob.from_dict`, opens a session,
gets a sink from `app.site_builder.chat.sink.sink_for(job)` and calls `runner.run_chat_job`.

A job is never run twice: arq's job id is `site-chat-<job id>`, and `run_chat_job` only acts on a `queued`
ledger row (a redelivery after a crash finds it `running`, and the reaper makes it a free failed job).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from loguru import logger
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import SessionLocal
from app.site_builder.chat.runner import ChatJob, JobSink
from app.site_builder.engine import runner
from app.site_builder.engine.calls import Run

JOB_FUNCTION = "run_site_chat_job"
ENQUEUE_TIMEOUT_S = 10


async def _enqueue(job: ChatJob) -> None:
    from arq import create_pool
    from arq.connections import RedisSettings

    redis = await create_pool(
        RedisSettings.from_dsn(settings.REDIS_URL),
        default_queue_name=settings.SITE_BUILDER_QUEUE_NAME,
    )
    try:
        await redis.enqueue_job(
            JOB_FUNCTION,
            job.to_dict(),
            _queue_name=settings.SITE_BUILDER_QUEUE_NAME,
            _job_id=f"site-chat-{job.job_id}",  # arq refuses a second job with the same id
        )
    finally:
        await redis.close()


def enqueue(job: ChatJob) -> None:
    """Queue from sync code, whether or not an event loop is running in this thread."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(lambda: asyncio.run(asyncio.wait_for(_enqueue(job), ENQUEUE_TIMEOUT_S))).result(
            timeout=ENQUEUE_TIMEOUT_S + 5
        )


class EngineJobRunner:
    """The real `JobRunner`. `submit` raises when the queue is unreachable: S4 treats that as
    `engine_unavailable` and answers the customer, no job is left half-queued."""

    is_stub = False

    def __init__(self, enqueue_job: Callable[[ChatJob], None] = enqueue) -> None:
        self._enqueue = enqueue_job

    def submit(
        self, job: ChatJob, sink: JobSink
    ) -> None:  # noqa: ARG002 - the worker makes its own
        self._enqueue(job)
        logger.info("site chat job {} queued ({})", job.job_id, job.kind)


def sink_for(job: ChatJob) -> JobSink:
    from app.site_builder.chat.sink import sink_for as make_sink  # lands with the chat API

    return make_sink(job)


def run_queued_job(
    data: dict[str, Any],
    *,
    session_factory: Callable[[], Session] = SessionLocal,
    make_sink: Callable[[ChatJob], JobSink] = sink_for,
    run: Run | None = None,
) -> str:
    """What the worker runs for one queued chat job; returns the job's final status."""
    job = ChatJob.from_dict(data)
    db = session_factory()
    try:
        result = runner.run_chat_job(db, job, make_sink(job), run=run)
        return result.status
    finally:
        db.close()
