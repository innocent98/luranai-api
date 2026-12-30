"""Site job rows: how a stalled job is closed, and what a tenant is told about a job.

The tenant-facing lifecycle is the ledger row's `status` (`queued -> running -> succeeded | failed`).
The chat engine (`engine/runner.py`) runs the jobs; it shares the row lock, the deadline and the
failure bookkeeping below, and `reap_stalled_jobs` fails whatever a killed worker left behind.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import (
    SiteGenerationJob,
    SiteJobStatus,
)
from app.site_builder import ledger
from app.site_builder.cost import CostMeter

INTERNAL_ERROR = "internal_error"
WORKER_LOST = "worker_lost"
SITE_GONE = "site_deleted"

# What the tenant is told for each failure code: no provider names, no stack traces.
PUBLIC_MESSAGES = {
    WORKER_LOST: "Generation was interrupted. Please try again.",
    SITE_GONE: "The site was deleted while it was being generated.",
    INTERNAL_ERROR: "Something went wrong on our side. Please try again.",
}


def _finish_failed(
    db: Session,
    job: SiteGenerationJob,
    meter: CostMeter,
    code: str,
    message: str,
    *,
    provider: str | None = None,
    model: str | None = None,
    seconds: float | None = None,
) -> None:
    """Close a job as failed, recording whatever the model calls so far cost."""
    usage = meter.usage
    ledger.record_failure(
        db,
        job,
        code=code,
        message=message,
        provider=provider,
        model=model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        reasoning_tokens=usage.reasoning_tokens,
        cost_usd=meter.usd,
        latency_ms=int(seconds * 1000) if seconds is not None else None,
    )


def _add_spend_to_closed_job(db: Session, job_id: UUID, meter: CostMeter) -> None:
    """The job was closed under us (reaped or cancelled): keep its status, but record what we spent,
    so the failure counts toward the monthly cap and the cost report."""
    row = db.execute(
        select(SiteGenerationJob).where(SiteGenerationJob.id == job_id).with_for_update()
    ).scalar_one_or_none()
    if row is not None and meter.calls and not row.input_tokens and not row.cost_usd:
        usage = meter.usage
        row.input_tokens = usage.input_tokens
        row.output_tokens = usage.output_tokens
        row.reasoning_tokens = usage.reasoning_tokens
        row.cost_usd = Decimal(str(meter.usd))
    db.commit()


def _generation_deadline() -> float:
    """Seconds after which no new model call may start: the last one then ends before arq's job
    timeout (a thread cannot be cancelled, so the budget has to be kept, not enforced)."""
    call = settings.SITE_BUILDER_CALL_TIMEOUT_S
    return max(settings.SITE_BUILDER_JOB_TIMEOUT_S - call - 30, float(call))


def _lock_running(db: Session, job_id: UUID) -> SiteGenerationJob | None:
    """The job row, locked, only if it is still `running`.

    Every terminal write goes through here, so a run that outlives the reaper (or a cancel) cannot
    overwrite the state that took its place, and the reaper cannot interleave with a finishing run:
    both take the same row lock.
    """
    job = db.execute(
        select(SiteGenerationJob)
        .where(SiteGenerationJob.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    return job if job is not None and job.status == SiteJobStatus.RUNNING else None


def reap_stalled_jobs(db: Session, now: datetime | None = None) -> int:
    """Fail jobs left `running` by a killed worker (and queued ones nobody picked up in a day).

    Failing them makes them free for the tenant. Returns how many were reaped.
    """
    now = now or datetime.now(UTC)
    running_cutoff = now - timedelta(seconds=settings.SITE_BUILDER_STALLED_JOB_S)
    queued_cutoff = now - timedelta(hours=24)
    stuck = (
        db.execute(
            select(SiteGenerationJob)
            .where(
                SiteGenerationJob.status.in_([SiteJobStatus.RUNNING, SiteJobStatus.QUEUED]),
            )
            .with_for_update(skip_locked=True)  # a run finishing right now holds its row: leave it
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
        "notices": request.get("notices") or [],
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
