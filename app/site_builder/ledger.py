"""The credits ledger: reserve a generation/edit job, then record what it cost.

A job row is created (`queued`) the moment the request is accepted. It counts against the tenant's
monthly allowance while it is queued, running or succeeded, and stops counting if it fails or is
cancelled. The same `Idempotency-Key` always returns the same job, so a retried POST never charges
twice. On Postgres the limit check and the insert run under a per-tenant advisory lock, so two
concurrent requests cannot both squeeze under the last slot.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models.site import SiteJobKind, SiteJobStatus, SiteGenerationJob
from app.services.entitlements import Entitlements
from app.site_builder.errors import SiteError
from app.core.config import settings
from app.site_builder.usage import (
    active_generation,
    count_declined_jobs,
    count_failed_jobs,
    count_jobs,
    month_bounds,
)

_FEATURE_FOR_KIND = {
    SiteJobKind.GENERATE: "site_generations",
    SiteJobKind.EDIT: "site_edits",
    SiteJobKind.IMAGE: "site_ai_images",
}
_LIMIT_CODE = {
    SiteJobKind.GENERATE: "generation_limit_reached",
    SiteJobKind.EDIT: "edit_limit_reached",
    SiteJobKind.IMAGE: "ai_image_limit_reached",
}
_LIMIT_TEXT = {
    SiteJobKind.GENERATE: "You have used all of this month's website generations on your plan.",
    SiteJobKind.EDIT: "You have used all of this month's AI website edits on your plan.",
    SiteJobKind.IMAGE: "You have used all of this month's generated pictures on your plan.",
}


def lock_tenant(db: Session, tenant_id: UUID, scope: str) -> None:
    """Serialise one tenant's writes for `scope` until the transaction ends (Postgres only)."""
    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        return
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"site_builder:{scope}:{tenant_id}"},
    )


def _existing(db: Session, tenant_id: UUID, key: str) -> SiteGenerationJob | None:
    return db.execute(
        select(SiteGenerationJob).where(
            SiteGenerationJob.tenant_id == tenant_id, SiteGenerationJob.idempotency_key == key
        )
    ).scalar_one_or_none()


def find_by_key(db: Session, tenant_id: UUID, key: str) -> SiteGenerationJob | None:
    """The tenant's job for this Idempotency-Key, if there is one."""
    return _existing(db, tenant_id, key)


def _check_edit_caps(db: Session, tenant_id: UUID) -> None:
    """AI edits that spent tokens without changing the site are free, so they are capped."""
    _, resets = month_bounds()
    failed_cap = settings.SITE_BUILDER_MONTHLY_FAILED_EDITS_CAP
    if failed_cap and count_failed_jobs(db, tenant_id, SiteJobKind.EDIT) >= failed_cap:
        raise SiteError(
            429,
            "too_many_failed_edits",
            "Several of your recent edit requests could not be applied. Try simpler requests, or "
            "make the change by hand; you can try again next month.",
            resets_at=resets.isoformat(),
        )
    declined_cap = settings.SITE_BUILDER_MONTHLY_DECLINED_EDITS_CAP
    if declined_cap and count_declined_jobs(db, tenant_id, SiteJobKind.EDIT) >= declined_cap:
        raise SiteError(
            429,
            "too_many_declined_edits",
            "You have asked for many changes that could not be made. Make them by hand in the "
            "editor, or try again next month.",
            resets_at=resets.isoformat(),
        )


def _check_edit_inflight(db: Session, tenant_id: UUID) -> None:
    """Few AI edits at once per tenant and for the whole API: each holds a worker thread while the
    model answers. Runs under the tenant lock, so two requests cannot both take the last slot; the
    global count is read without a lock (it is a safety valve, an off-by-a-few is fine)."""
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.SITE_BUILDER_EDIT_INFLIGHT_WINDOW_S)
    live = (
        SiteGenerationJob.kind == SiteJobKind.EDIT,
        SiteGenerationJob.status.in_([SiteJobStatus.QUEUED, SiteJobStatus.RUNNING]),
        SiteGenerationJob.created_at >= cutoff,
    )
    per_tenant = db.scalar(
        select(func.count())
        .select_from(SiteGenerationJob)
        .where(SiteGenerationJob.tenant_id == tenant_id, *live)
    )
    if per_tenant >= settings.SITE_BUILDER_EDIT_MAX_INFLIGHT_PER_TENANT:
        raise SiteError(
            429,
            "edit_busy",
            "An edit is already being made. Wait for it to finish, then try again.",
            headers={"Retry-After": "5"},
            retry_after_seconds=5,
        )
    everywhere = db.scalar(select(func.count()).select_from(SiteGenerationJob).where(*live))
    if everywhere >= settings.SITE_BUILDER_EDIT_MAX_INFLIGHT_GLOBAL:
        raise SiteError(
            429,
            "editor_busy",
            "The editor is busy right now. Try again in a few seconds.",
            headers={"Retry-After": "10"},
            retry_after_seconds=10,
        )


def reserve_job(
    db: Session,
    entitlements: Entitlements,
    kind: SiteJobKind,
    *,
    site_id: UUID | None,
    user_id: UUID | None,
    idempotency_key: str | None = None,
    request: dict | None = None,
) -> tuple[SiteGenerationJob, bool]:
    """Create a queued job if the plan allows it. Returns `(job, created)`; `created` is False when
    the idempotency key already belongs to a job (the caller then must not enqueue again)."""
    tenant_id = entitlements.tenant_id
    feature = _FEATURE_FOR_KIND[kind]

    if idempotency_key:
        prior = _existing(db, tenant_id, idempotency_key)
        if prior is not None:
            if prior.kind != kind or prior.site_id != site_id:
                raise SiteError(
                    409,
                    "idempotency_key_reused",
                    "That Idempotency-Key was already used for a different request.",
                )
            return prior, False

    entitlements.require(feature)  # lapsed account, or a plan with a 0 allowance
    lock_tenant(db, tenant_id, "jobs")
    if kind == SiteJobKind.GENERATE and site_id is not None:
        # One generation per site at a time. Checked under the tenant lock so two simultaneous
        # requests cannot both pass; an idempotent replay returned above and never reaches here.
        running = active_generation(db, tenant_id, site_id)
        if running is not None:
            raise SiteError(
                409,
                "generation_in_progress",
                "This site is already being generated. Wait for it to finish.",
                job_id=str(running.id),
            )
    if kind == SiteJobKind.EDIT:
        _check_edit_inflight(db, tenant_id)
        _check_edit_caps(db, tenant_id)
    else:
        cap = settings.SITE_BUILDER_MONTHLY_FAILED_JOBS_CAP
        if cap and count_failed_jobs(db, tenant_id, kind) >= cap:
            _, resets = month_bounds()
            raise SiteError(
                429,
                "too_many_failed_generations",
                "Several of your recent attempts could not be turned into a site. Check your "
                "business details, or contact support; you can try again next month.",
                resets_at=resets.isoformat(),
            )
    limit = entitlements.limit(feature)
    used = count_jobs(db, tenant_id, kind)
    if limit is not None and used >= limit:
        _, resets = month_bounds()
        raise SiteError(
            403,
            _LIMIT_CODE[kind],
            _LIMIT_TEXT[kind],
            limit=limit,
            used=used,
            resets_at=resets.isoformat(),
        )

    job = SiteGenerationJob(
        tenant_id=tenant_id,
        site_id=site_id,
        kind=kind,
        status=SiteJobStatus.QUEUED,
        idempotency_key=idempotency_key,
        requested_by_user_id=user_id,
        request=request,
    )
    try:
        with db.begin_nested():
            db.add(job)
            db.flush()
    except IntegrityError:
        # A concurrent request with the same key won the race: hand back its job.
        prior = _existing(db, tenant_id, idempotency_key) if idempotency_key else None
        if prior is None:
            raise
        return prior, False
    return job, True


def mark_running(db: Session, job: SiteGenerationJob) -> None:
    job.status = SiteJobStatus.RUNNING
    job.started_at = datetime.now(UTC)
    job.attempts = (job.attempts or 0) + 1
    db.flush()


def record_success(
    db: Session,
    job: SiteGenerationJob,
    *,
    provider: str | None,
    model: str | None,
    input_tokens: int,
    output_tokens: int,
    reasoning_tokens: int,
    cost_usd: Decimal | float,
    latency_ms: int,
    result_version_id: UUID | None,
) -> None:
    job.status = SiteJobStatus.SUCCEEDED
    job.provider, job.model = provider, model
    job.input_tokens, job.output_tokens = input_tokens, output_tokens
    job.reasoning_tokens = reasoning_tokens
    job.cost_usd = Decimal(str(cost_usd))
    job.latency_ms = latency_ms
    job.result_version_id = result_version_id
    job.finished_at = datetime.now(UTC)
    job.error_code = job.error_message = None
    db.flush()


def record_declined(
    db: Session,
    job: SiteGenerationJob,
    *,
    code: str,
    provider: str | None,
    model: str | None,
    input_tokens: int,
    output_tokens: int,
    reasoning_tokens: int,
    cost_usd: Decimal | float,
    latency_ms: int,
) -> None:
    """The model answered but the site did not change (unsupported, clarify, no change): free for
    the tenant (it stops counting), cost recorded, counted separately from failures."""
    job.status = SiteJobStatus.CANCELED
    job.provider, job.model = provider, model
    job.input_tokens, job.output_tokens = input_tokens, output_tokens
    job.reasoning_tokens = reasoning_tokens
    job.cost_usd = Decimal(str(cost_usd))
    job.latency_ms = latency_ms
    job.error_code = code[:60]
    job.finished_at = datetime.now(UTC)
    db.flush()


def record_failure(
    db: Session,
    job: SiteGenerationJob,
    *,
    code: str,
    message: str,
    provider: str | None = None,
    model: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
    reasoning_tokens: int = 0,
    cost_usd: Decimal | float = 0,
    latency_ms: int | None = None,
) -> None:
    """A failed job is free for the tenant (it stops counting) but its token cost is still recorded."""
    job.status = SiteJobStatus.FAILED
    job.provider, job.model = provider, model
    job.input_tokens, job.output_tokens = input_tokens, output_tokens
    job.reasoning_tokens = reasoning_tokens
    job.cost_usd = Decimal(str(cost_usd))
    job.latency_ms = latency_ms
    job.error_code = code[:60]
    job.error_message = message[:500]
    job.finished_at = datetime.now(UTC)
    db.flush()
