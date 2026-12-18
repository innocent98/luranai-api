"""Generation jobs: enqueue on the dedicated queue, run in the worker, report on the ledger row.

The tenant-facing lifecycle is the ledger row's `status` (`queued -> running -> succeeded | failed`).
`run_generation` is the whole job body and is safe to call twice: it only acts on a `queued` job, so
an arq redelivery after a worker crash cannot spend tokens again (a crashed run is failed by
`reap_stalled_jobs` instead, which makes it free for the tenant). A job never raises into the
queue: every outcome, including an unexpected exception, ends on the ledger row.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from uuid import UUID

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import (
    Site,
    SiteGenerationJob,
    SiteJobKind,
    SiteJobStatus,
    VersionAuthor,
    VersionSource,
)
from app.site_builder import generator as gen
from app.site_builder import ledger
from app.site_builder.brief import normalise_brief
from app.site_builder.errors import SiteError
from app.site_builder.llm import TASK_GENERATE, choose, get_client
from app.site_builder.service import SiteService

JOB_FUNCTION = "run_site_generation"
INTERNAL_ERROR = "internal_error"
WORKER_LOST = "worker_lost"
SITE_GONE = "site_deleted"

# What the tenant is told for each failure code: no provider names, no stack traces.
PUBLIC_MESSAGES = {
    gen.INVALID_OUTPUT: "We could not turn your details into a valid website. Please try again.",
    gen.CLAIMS_NOT_GROUNDED: (
        "The draft included details your business information does not support, so we did not "
        "keep it. Add the missing details (prices, offers, contact) or remove them from your "
        "description, then try again."
    ),
    gen.MODEL_ERROR: "The website writer had a problem. Please try again in a few minutes.",
    gen.PROVIDER_UNAVAILABLE: "Website generation is temporarily unavailable. Please try again later.",
    gen.TIMED_OUT: "Generation took too long and was stopped. Please try again.",
    WORKER_LOST: "Generation was interrupted. Please try again.",
    SITE_GONE: "The site was deleted while it was being generated.",
    INTERNAL_ERROR: "Something went wrong on our side. Please try again.",
}


async def enqueue_generation(job_id: UUID) -> None:
    """Put the job on the dedicated Site Builder queue (never the default worker's queue)."""
    from arq import create_pool
    from arq.connections import RedisSettings

    redis = await create_pool(
        RedisSettings.from_dsn(settings.REDIS_URL),
        default_queue_name=settings.SITE_BUILDER_QUEUE_NAME,
    )
    try:
        await redis.enqueue_job(
            JOB_FUNCTION,
            str(job_id),
            _queue_name=settings.SITE_BUILDER_QUEUE_NAME,
            _job_id=f"site-gen-{job_id}",  # arq refuses a second job with the same id
        )
    finally:
        await redis.close()


def request_payload(brief: dict, blueprint: str) -> dict:
    """What a job remembers about its request (the worker reads the brief back from here)."""
    return {"brief": brief, "blueprint": blueprint}


def _finish_failed(
    db: Session,
    job: SiteGenerationJob,
    outcome: gen.GenerationOutcome | None,
    code: str,
    message: str,
) -> None:
    meter = outcome.meter if outcome else None
    usage = meter.usage if meter else None
    ledger.record_failure(
        db,
        job,
        code=code,
        message=message,
        provider=outcome.provider if outcome else None,
        model=outcome.model if outcome else None,
        input_tokens=usage.input_tokens if usage else 0,
        output_tokens=usage.output_tokens if usage else 0,
        reasoning_tokens=usage.reasoning_tokens if usage else 0,
        cost_usd=meter.usd if meter else 0,
        latency_ms=int(outcome.seconds * 1000) if outcome else None,
    )


def run_generation(db: Session, job_id: UUID) -> str:
    """Run one queued generation job to a terminal state. Returns the final status value."""
    job = db.get(SiteGenerationJob, job_id)
    if job is None or job.kind != SiteJobKind.GENERATE:
        return "missing"
    if job.status != SiteJobStatus.QUEUED:
        return job.status.value  # redelivered or already handled: never spend twice
    request = job.request or {}
    ledger.mark_running(db, job)
    db.commit()

    outcome: gen.GenerationOutcome | None = None
    try:
        site = db.get(Site, job.site_id) if job.site_id else None
        if site is None or site.tenant_id != job.tenant_id:
            _finish_failed(db, job, None, SITE_GONE, PUBLIC_MESSAGES[SITE_GONE])
            db.commit()
            return job.status.value

        choice = choose(TASK_GENERATE)
        client = get_client(choice.provider)
        brief = normalise_brief(request.get("brief") or {})
        started = time.monotonic()
        outcome = gen.generate_site(
            brief,
            client=client,
            blueprint_id=request.get("blueprint") or "auto",
            deadline_s=settings.SITE_BUILDER_JOB_TIMEOUT_S * 0.8,
        )
        logger.info("site generation job={} metrics={}", job.id, outcome.metrics())
        if not outcome.ok or outcome.spec is None:
            code = outcome.code or INTERNAL_ERROR
            _finish_failed(db, job, outcome, code, PUBLIC_MESSAGES.get(code, outcome.message or ""))
            db.commit()
            return job.status.value

        try:
            version = SiteService(db).create_version(
                job.tenant_id,
                site.id,
                outcome.spec,
                author_type=VersionAuthor.AI,
                source=VersionSource.GENERATE,
                author_user_id=job.requested_by_user_id,
                note="Generated from your business details",
                summary=f"Generated with the {outcome.blueprint.replace('_', ' ')} blueprint",
            )
        except SiteError as exc:
            # Our own output failed the store's checks (e.g. the site was deleted meanwhile).
            db.rollback()
            job = db.get(SiteGenerationJob, job_id)
            code = SITE_GONE if exc.status_code == 404 else gen.INVALID_OUTPUT
            _finish_failed(db, job, outcome, code, PUBLIC_MESSAGES[code])
            db.commit()
            return job.status.value

        site.blueprint = outcome.blueprint
        usage = outcome.meter.usage
        ledger.record_success(
            db,
            job,
            provider=outcome.provider,
            model=outcome.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            reasoning_tokens=usage.reasoning_tokens,
            cost_usd=outcome.meter.usd,
            latency_ms=int((time.monotonic() - started) * 1000),
            result_version_id=version.id,
        )
        db.commit()
        return job.status.value
    except Exception:  # noqa: BLE001 - the ledger row must always reach a terminal state
        logger.exception("site generation job {} crashed", job_id)
        db.rollback()
        job = db.get(SiteGenerationJob, job_id)
        if job is not None and job.status == SiteJobStatus.RUNNING:
            _finish_failed(db, job, outcome, INTERNAL_ERROR, PUBLIC_MESSAGES[INTERNAL_ERROR])
            db.commit()
        return "failed"


def reap_stalled_jobs(db: Session, now: datetime | None = None) -> int:
    """Fail jobs left `running` by a killed worker (and queued ones nobody picked up in a day).

    Failing them makes them free for the tenant. Returns how many were reaped.
    """
    now = now or datetime.now(UTC)
    running_cutoff = now - timedelta(seconds=settings.SITE_BUILDER_STALLED_JOB_S)
    queued_cutoff = now - timedelta(hours=24)
    stuck = (
        db.execute(
            select(SiteGenerationJob).where(
                SiteGenerationJob.status.in_([SiteJobStatus.RUNNING, SiteJobStatus.QUEUED]),
            )
        )
        .scalars()
        .all()
    )
    count = 0
    for job in stuck:
        if job.status == SiteJobStatus.RUNNING:
            started = job.started_at or job.created_at
            if started is None or _aware(started) > running_cutoff:
                continue
        elif job.created_at is None or _aware(job.created_at) > queued_cutoff:
            continue
        ledger.record_failure(
            db, job, code=WORKER_LOST, message=PUBLIC_MESSAGES[WORKER_LOST], latency_ms=None
        )
        count += 1
    if count:
        db.commit()
    return count


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def job_dict(job: SiteGenerationJob, version_no: int | None = None) -> dict:
    """The tenant's view of a job: status, outcome and timing. No tokens, cost or provider."""
    active = job.status in (SiteJobStatus.QUEUED, SiteJobStatus.RUNNING)
    request = job.request or {}
    return {
        "id": str(job.id),
        "kind": job.kind.value,
        "status": job.status.value,
        "site_id": str(job.site_id) if job.site_id else None,
        "blueprint": request.get("blueprint"),
        "result_version_id": str(job.result_version_id) if job.result_version_id else None,
        "result_version_no": version_no,
        "error": (
            {"code": job.error_code, "message": job.error_message}
            if job.status == SiteJobStatus.FAILED
            else None
        ),
        "duration_ms": job.latency_ms,
        "poll_after_ms": 2000 if active else None,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }
