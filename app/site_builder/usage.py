"""What a tenant has used: sites kept, generations and edits this month, and what they cost us.

The credits ledger is `site_generation_jobs`: a job counts against the month it was created in unless
it failed or was cancelled, so a tenant is never charged for our failure. Cost is recorded per job
(`cost_usd`) and summed here for the per-tenant cost metric.
"""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings

from app.db.models.site import (
    CHARGEABLE_JOB_STATUSES,
    SiteJobKind,
    SiteJobStatus,
    Site,
    SiteGenerationJob,
)

# entitlement key -> job kind
_JOB_KEYS = {
    "site_generations": SiteJobKind.GENERATE,
    "site_edits": SiteJobKind.EDIT,
    "site_ai_images": SiteJobKind.IMAGE,
}


def month_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    """[start of this UTC month, start of next month)."""
    now = now or datetime.now(UTC)
    start = now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    nxt = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    return start, nxt


def count_sites(db: Session, tenant_id: UUID) -> int:
    return int(
        db.execute(
            select(func.count()).select_from(Site).where(Site.tenant_id == tenant_id)
        ).scalar_one()
    )


def credits_spent(db: Session, tenant_id: UUID, now: datetime | None = None) -> int:
    """Credits used this month: each succeeded job costs ceil(cost_usd / SITE_CREDIT_USD). A failed or
    cancelled job costs none (its provider cost is still on the row for the cost report)."""
    start, end = month_bounds(now)
    credit_usd = Decimal(str(settings.SITE_CREDIT_USD))
    total = db.execute(
        select(
            func.coalesce(func.sum(func.ceil(SiteGenerationJob.cost_usd / credit_usd)), 0)
        ).where(
            SiteGenerationJob.tenant_id == tenant_id,
            SiteGenerationJob.status == SiteJobStatus.SUCCEEDED,
            SiteGenerationJob.kind != SiteJobKind.QA,
            SiteGenerationJob.created_at >= start,
            SiteGenerationJob.created_at < end,
        )
    ).scalar_one()
    return int(total)


def count_jobs(db: Session, tenant_id: UUID, kind: SiteJobKind, now: datetime | None = None) -> int:
    start, end = month_bounds(now)
    return int(
        db.execute(
            select(func.count())
            .select_from(SiteGenerationJob)
            .where(
                SiteGenerationJob.tenant_id == tenant_id,
                SiteGenerationJob.kind == kind,
                SiteGenerationJob.status.in_(CHARGEABLE_JOB_STATUSES),
                SiteGenerationJob.created_at >= start,
                SiteGenerationJob.created_at < end,
            )
        ).scalar_one()
    )


# Failures the tenant's own brief can cause (their input produced output we had to reject).
TENANT_CAUSED_FAILURES = ("claims_not_grounded", "invalid_output")
# A crash or a lost worker after the job started may have spent tokens we could not record, and a
# crafted brief could be what caused it: these count too (a platform incident is a handful a month,
# well under the cap).
RAN_THEN_DIED = ("internal_error", "worker_lost")
MODEL_FAILURES = ("model_error", "timed_out")


def count_failed_jobs(
    db: Session, tenant_id: UUID, kind: SiteJobKind, now: datetime | None = None
) -> int:
    """Failed jobs this month that either the tenant's input caused or that still spent tokens.

    Counting every failure that cost money closes the loophole of inducing a different failure code
    each time (timeouts, truncated output, model errors after a partial response); only failures that
    cost nothing (provider down, queue down, a lost worker) are left out, so a platform incident
    never locks a tenant out.
    """
    start, end = month_bounds(now)
    return int(
        db.execute(
            select(func.count())
            .select_from(SiteGenerationJob)
            .where(
                SiteGenerationJob.tenant_id == tenant_id,
                SiteGenerationJob.kind == kind,
                SiteGenerationJob.status == SiteJobStatus.FAILED,
                or_(
                    SiteGenerationJob.error_code.in_(TENANT_CAUSED_FAILURES),
                    SiteGenerationJob.error_code.in_(RAN_THEN_DIED)
                    & (SiteGenerationJob.attempts > 0),
                    # A provider timeout or error after the call started may have been billed even
                    # though no usage came back.
                    SiteGenerationJob.error_code.in_(MODEL_FAILURES)
                    & (SiteGenerationJob.attempts > 0),
                    SiteGenerationJob.cost_usd > 0,
                    SiteGenerationJob.input_tokens > 0,
                ),
                # A picture a build made but could not deliver (upload down, too late) is our failure,
                # not the tenant's: it must not count toward their failed-job cap.
                func.coalesce(SiteGenerationJob.request["auto"].as_string(), "").not_in(
                    ("build", "edit")
                ),
                SiteGenerationJob.created_at >= start,
                SiteGenerationJob.created_at < end,
            )
        ).scalar_one()
    )


def count_declined_jobs(
    db: Session, tenant_id: UUID, kind: SiteJobKind, now: datetime | None = None
) -> int:
    """Jobs this month that were answered without changing the site (unsupported, clarify, no
    change). They are free, so a cap stops them being a way to spend model tokens at will."""
    start, end = month_bounds(now)
    return int(
        db.execute(
            select(func.count())
            .select_from(SiteGenerationJob)
            .where(
                SiteGenerationJob.tenant_id == tenant_id,
                SiteGenerationJob.kind == kind,
                SiteGenerationJob.status == SiteJobStatus.CANCELED,
                SiteGenerationJob.created_at >= start,
                SiteGenerationJob.created_at < end,
            )
        ).scalar_one()
    )


def active_generation(db: Session, tenant_id: UUID, site_id: UUID) -> SiteGenerationJob | None:
    """A generation of this site that is still queued or running."""
    return (
        db.execute(
            select(SiteGenerationJob)
            .where(
                SiteGenerationJob.tenant_id == tenant_id,
                SiteGenerationJob.site_id == site_id,
                SiteGenerationJob.kind == SiteJobKind.GENERATE,
                SiteGenerationJob.status.in_([SiteJobStatus.QUEUED, SiteJobStatus.RUNNING]),
            )
            .order_by(SiteGenerationJob.created_at.desc())
        )
        .scalars()
        .first()
    )


def usage_for(db: Session, tenant_id: UUID, key: str) -> int | None:
    """Current consumption for the entitlement keys the builder owns (see entitlements.FEATURES)."""
    if key == "sites":
        return count_sites(db, tenant_id)
    if key == "site_credits":
        return credits_spent(db, tenant_id)
    kind = _JOB_KEYS.get(key)
    return count_jobs(db, tenant_id, kind) if kind is not None else None


def tenant_cost(
    db: Session, tenant_id: UUID, now: datetime | None = None
) -> dict[str, int | float | str]:
    """This month's spend on one tenant: dollars, jobs (all statuses) and tokens."""
    start, end = month_bounds(now)
    row = db.execute(
        select(
            func.coalesce(func.sum(SiteGenerationJob.cost_usd), 0),
            func.count(SiteGenerationJob.id),
            func.coalesce(func.sum(SiteGenerationJob.input_tokens), 0),
            func.coalesce(func.sum(SiteGenerationJob.output_tokens), 0),
            func.coalesce(func.sum(SiteGenerationJob.reasoning_tokens), 0),
        ).where(
            SiteGenerationJob.tenant_id == tenant_id,
            SiteGenerationJob.created_at >= start,
            SiteGenerationJob.created_at < end,
        )
    ).one()
    return {
        "month": start.strftime("%Y-%m"),
        "cost_usd": float(Decimal(row[0]).quantize(Decimal("0.000001"))),
        "jobs": int(row[1]),
        "input_tokens": int(row[2]),
        "output_tokens": int(row[3]),
        "reasoning_tokens": int(row[4]),
    }


def cost_by_tenant(
    db: Session, now: datetime | None = None, limit: int = 100
) -> list[dict[str, int | float | str]]:
    """Platform view: spend per tenant this month, biggest first (jobs that failed still cost us)."""
    start, end = month_bounds(now)
    rows = db.execute(
        select(
            SiteGenerationJob.tenant_id,
            func.coalesce(func.sum(SiteGenerationJob.cost_usd), 0).label("usd"),
            func.count(SiteGenerationJob.id),
            func.sum(case((SiteGenerationJob.status == SiteJobStatus.FAILED, 1), else_=0)),
        )
        .where(SiteGenerationJob.created_at >= start, SiteGenerationJob.created_at < end)
        .group_by(SiteGenerationJob.tenant_id)
        .order_by(func.sum(SiteGenerationJob.cost_usd).desc())
        .limit(limit)
    ).all()
    return [
        {
            "tenant_id": str(r[0]),
            "cost_usd": float(Decimal(r[1]).quantize(Decimal("0.000001"))),
            "jobs": int(r[2]),
            "failed_jobs": int(r[3] or 0),
        }
        for r in rows
    ]
