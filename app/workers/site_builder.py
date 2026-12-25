"""The Site Builder's own arq worker: `arq app.workers.site_builder.WorkerSettings`.

A DEDICATED queue (`SITE_BUILDER_QUEUE_NAME`) keeps minutes-long, model-bound generations away from
the main worker's latency-sensitive jobs (WhatsApp, e-mail, ingestion), and lets this worker scale
or stop on its own. The main worker never reads this queue.
"""

from __future__ import annotations

import asyncio
from uuid import UUID

from arq.connections import RedisSettings
from arq import Retry
from arq.cron import cron
from arq.worker import func
from loguru import logger

from app.core.config import settings
from app.db.session import SessionLocal
from app.site_builder import jobs, lapse, revalidate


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


async def run_site_chat_job(ctx: dict, job: dict) -> str:
    """Run one chat-built generate or edit job (the engine). Blocking work runs in a thread."""
    from app.site_builder.engine import jobs as engine_jobs

    status = await asyncio.to_thread(engine_jobs.run_queued_job, job)
    logger.info("site chat job {} finished: {}", job.get("job_id"), status)
    return status


async def reap_stalled_site_jobs(ctx: dict) -> int:
    reaped = await asyncio.to_thread(_reap_sync)
    if reaped:
        logger.warning("reaped {} stalled site generation jobs", reaped)
    return reaped


def _bound_tags_sync(tenant_ids: list[str], status_tenant_ids: list[str]) -> list[str]:
    db = SessionLocal()
    try:
        return [
            *revalidate.tags_for_tenants(db, tenant_ids),
            *revalidate.tags_for_tenants(db, status_tenant_ids, whole_site=True),
        ]
    finally:
        db.close()


async def deliver_site_revalidation(
    ctx: dict,
    tags: list[str],
    tenant_ids: list[str],
    status_tenant_ids: list[str] | None = None,
) -> str:
    """Tell the renderer to drop cached copies. Retries with backoff for about 5 minutes."""
    all_tags = revalidate.clean_tags(
        [*tags, *await asyncio.to_thread(_bound_tags_sync, tenant_ids, status_tenant_ids or [])]
    )
    if not all_tags or not revalidate.enabled():
        return "skipped"
    delivered, status = True, None
    for part in revalidate.chunks(all_tags):  # the contract takes at most 50 tags per request
        delivered, status = await revalidate.post_tags(part)
        if not delivered:
            break
    if delivered:
        return "delivered"
    attempt = int(ctx.get("job_try", 1))
    if attempt <= len(revalidate.BACKOFF):
        raise Retry(defer=revalidate.BACKOFF[attempt - 1])
    logger.error(
        "renderer purge FAILED after {} attempts (status {}); the renderer's 60 s cache will "
        "self-heal: {} tags",
        attempt,
        status,
        len(all_tags),
    )
    return "failed"


def _sweep_sync() -> dict[str, int]:
    db = SessionLocal()
    try:
        return lapse.sweep(db)
    finally:
        db.close()


async def sweep_site_plan_lapses(ctx: dict) -> dict[str, int]:
    return await asyncio.to_thread(_sweep_sync)


def _domain_sweep_sync() -> dict[str, int]:
    from app.site_builder import domains

    db = SessionLocal()
    try:
        return domains.sweep(db)
    finally:
        db.close()


async def sweep_site_domains(ctx: dict) -> dict[str, int]:
    """Move custom-domain claims along (proof, routing, certificate) and re-read the proof of live
    domains. Bounded per run; a DNS outage changes nothing."""
    return await asyncio.to_thread(_domain_sweep_sync)


def _purge_entries_sync() -> int:
    from app.site_builder.collections import CollectionService

    db = SessionLocal()
    try:
        return CollectionService(db).purge_expired()
    finally:
        db.close()


async def purge_expired_site_entries(ctx: dict) -> int:
    """Daily retention: delete form entries older than their form's retention period."""
    return await asyncio.to_thread(_purge_entries_sync)


def _poll_orders_sync() -> dict[str, int]:
    from app.site_builder import orders

    db = SessionLocal()
    try:
        return orders.poll_pending(db)
    finally:
        db.close()


async def poll_site_orders(ctx: dict) -> dict[str, int]:
    """Every 2 minutes: ask Paystack (with each tenant's own key) about unpaid checkouts of the last
    24 hours, then give older ones a last look and expire what is still unpaid. Bounded per run; an
    outage changes nothing."""
    return await asyncio.to_thread(_poll_orders_sync)


def _purge_pictures_sync() -> int:
    from app.site_builder.chat.attachments import purge_orphans

    db = SessionLocal()
    try:
        removed = purge_orphans(db)
        db.commit()
        return removed
    finally:
        db.close()


async def purge_unsent_chat_pictures(ctx: dict) -> int:
    """Daily: delete pictures attached in the chat but never sent with a message."""
    return await asyncio.to_thread(_purge_pictures_sync)


class WorkerSettings:
    functions = [
        run_site_generation,
        run_site_chat_job,
        func(
            deliver_site_revalidation,
            max_tries=len(revalidate.BACKOFF) + 1,
            timeout=30,
            name=revalidate.JOB_FUNCTION,
        ),
    ]
    cron_jobs = [
        cron(reap_stalled_site_jobs, minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55}),
        cron(sweep_site_plan_lapses, minute={3, 13, 23, 33, 43, 53}),
        cron(sweep_site_domains, minute={1, 11, 21, 31, 41, 51}),
        cron(purge_expired_site_entries, hour={2}, minute={17}),
        cron(purge_unsent_chat_pictures, hour={3}, minute={27}),
        cron(poll_site_orders, minute=set(range(0, 60, 2)), run_at_startup=False),
    ]
    queue_name = settings.SITE_BUILDER_QUEUE_NAME
    redis_settings = RedisSettings.from_dsn(settings.REDIS_URL)
    max_jobs = settings.SITE_BUILDER_WORKER_CONCURRENCY
    job_timeout = settings.SITE_BUILDER_JOB_TIMEOUT_S
    max_tries = 1  # never re-run a model call automatically: a crash is reaped and made free
    keep_result = 3600
