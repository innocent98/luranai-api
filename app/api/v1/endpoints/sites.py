"""Site Builder tenant API (`/api/v1/sites`).

Reads are open to any staff role of the tenant; writes need a tenant admin and a plan that includes
the feature. Every query is scoped to the caller's tenant: another tenant's site answers 404 exactly
like a missing one. Errors use the module's flat `{code, message[, ...]}` body (SiteError).
"""

from typing import Literal
from uuid import UUID

import asyncio

import anyio
from loguru import logger
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant_admin, get_current_user, get_db
from app.core.config import settings
from app.db.models.site import SiteGenerationJob, SiteJobKind, SiteStatus
from app.schemas.site import (
    EditRequest,
    GenerateRequest,
    OpsRequest,
    PreviewTokenRequest,
    RedoRequest,
    RestoreRequest,
    SiteCreate,
    SitePatch,
    UndoRequest,
)
from app.schemas.user import UserResponse
from app.services.entitlements import get_entitlements_for_tenant_id
from app.site_builder import addresses, edits, jobs, ledger, preview, revalidate
from app.site_builder.hosts import subdomain_host
from app.site_builder.blueprints import BLUEPRINT_IDS
from app.site_builder import account_state, brands, qa, qa_findings
from app.site_builder.brief import check_brief, normalise_with_notices
from app.site_builder.bundle.samples import parse_confirmation
from app.site_builder.cleanup import flush_pending
from app.site_builder.errors import SiteError, site_not_found
from app.site_builder.service import DEFAULT_VERSION_PAGE, MAX_VERSION_PAGE, SiteService
from app.site_builder.usage import month_bounds
from app.utils.http_rate_limiter import (
    enforce_identifier_limit_nonblocking,
    site_edit_rate_limiter,
    site_ops_rate_limiter,
    site_preview_rate_limiter,
    site_publish_day_limiter,
    site_publish_rate_limiter,
    site_slug_check_rate_limiter,
)


def require_site_builder_enabled() -> None:
    """The kill switch: the whole tenant API answers 503 while `SITE_BUILDER_ENABLED` is off."""
    if not settings.SITE_BUILDER_ENABLED:
        raise SiteError(503, "site_builder_disabled", "The website builder is not available yet.")


router = APIRouter(dependencies=[Depends(require_site_builder_enabled)])


async def _take_slug_probe(user_id: object) -> None:
    """One slot of the 30-a-minute budget: an address answer says which addresses exist."""
    try:
        await enforce_identifier_limit_nonblocking(site_slug_check_rate_limiter, f"user:{user_id}")
    except HTTPException as exc:
        if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
            raise
        raise SiteError(
            429,
            "rate_limited",
            "Too many address checks. Try again in a minute.",
            headers={"Retry-After": str(site_slug_check_rate_limiter.window_seconds)},
            retry_after_seconds=site_slug_check_rate_limiter.window_seconds,
        ) from exc


def _entitlements(db: Session, user: UserResponse):
    entitlements = get_entitlements_for_tenant_id(db, user.tenant_id)
    if entitlements is None:
        raise site_not_found()
    return entitlements


@router.get("")
def list_sites(
    status_filter: Literal["draft", "published", "suspended"] | None = Query(None, alias="status"),
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_user),
):
    service = SiteService(db)
    sites = service.list_sites(user.tenant_id, SiteStatus(status_filter) if status_filter else None)
    numbers = service.version_numbers(
        {v for s in sites for v in (s.draft_version_id, s.published_version_id)}
    )
    return {"data": [service.site_dict(s, numbers) for s in sites]}


async def slug_check_rate_limit(user: UserResponse = Depends(get_current_user)) -> None:
    await _take_slug_probe(user.id)


def _limit_named_address(user_id: object, slug: str | None) -> None:
    """Create and rename answer "not available" too, so a request that names an address shares the
    probe's budget. Called from the sync endpoint (a worker thread): hop back to the event loop."""
    if slug is not None:
        anyio.from_thread.run(_take_slug_probe, user_id)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_site(
    body: SiteCreate,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    _limit_named_address(user.id, body.slug)
    entitlements = _entitlements(db, user)
    service = SiteService(db)
    site = service.create(
        user.tenant_id,
        user.id,
        entitlements,
        name=body.name,
        slug=body.slug,
        blueprint=body.blueprint,
    )
    db.commit()
    return {"data": service.site_dict(site)}


# Static paths come before `/{site_id}`: a UUID path parameter would answer 422 for them.
@router.get("/usage")
def site_usage(db: Session = Depends(get_db), user: UserResponse = Depends(get_current_user)):
    """What the plan allows and how much is used, in the builder's own terms."""
    entitlements = _entitlements(db, user)
    _, resets = month_bounds()

    def entry(key: str) -> dict:
        return {
            "enabled": entitlements.enabled(key),
            "limit": entitlements.limit(key),
            "used": entitlements.usage(key),
        }

    return {
        "data": {
            "tier": entitlements.tier,
            "sites": entry("sites"),
            "generations": entry("site_generations"),
            "edits": entry("site_edits"),
            "can_publish": entitlements.enabled("site_publish"),
            "can_use_custom_domain": entitlements.enabled("custom_domain"),
            "can_export": entitlements.enabled("site_export"),
            "resets_at": resets.isoformat(),
        }
    }


@router.get("/slug-check")
def slug_check(
    slug: str = Query(..., max_length=60),
    site_id: UUID | None = Query(
        None, description="The site being renamed: its own old address counts as free"
    ),
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_user),
    _: None = Depends(slug_check_rate_limit),
):
    """Is this address free? "unavailable" never says whether it is in use, held back or reserved."""
    return {"data": SiteService(db).slug_check(user.tenant_id, slug, site_id)}


@router.get("/{site_id}")
def get_site(
    site_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_user),
):
    service = SiteService(db)
    return {"data": service.site_dict(service.get(user.tenant_id, site_id))}


@router.patch("/{site_id}")
def patch_site(
    site_id: UUID,
    body: SitePatch,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    _limit_named_address(user.id, body.slug)
    service = SiteService(db)
    before = service.get(user.tenant_id, site_id)
    old_host = subdomain_host(before.slug)
    forwarding = tuple(addresses.alias_hosts(db, before))  # one may be released by the cap below
    site = service.update(
        user.tenant_id, site_id, name=body.name, slug=body.slug, changed_by=user.id
    )
    new_host = subdomain_host(site.slug)
    db.commit()
    if new_host != old_host:
        # An address change: the renderer drops both hosts' cached answers (the old one now redirects).
        revalidate.site_changed(
            db, site.id, hosts=tuple(h for h in (old_host, new_host, *forwarding) if h)
        )
    return {"data": {**service.site_dict(site), "address": service.address_info(site)}}


@router.get("/{site_id}/address")
def get_address(
    site_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_user),
):
    """The live address, the old addresses that still redirect to it and the change limits."""
    service = SiteService(db)
    return {"data": service.address_info(service.get(user.tenant_id, site_id))}


@router.delete("/{site_id}/address/aliases/{slug}")
def release_old_address(
    site_id: UUID,
    slug: str,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    """Stop forwarding an old address: it is free for anybody to take from now on."""
    service = SiteService(db)
    site = service.get(user.tenant_id, site_id, for_update=True)
    addresses.release(db, site, slug)
    db.commit()
    host = subdomain_host(slug.strip().lower())
    revalidate.site_changed(db, site.id, hosts=(host,) if host else ())
    return {"data": service.address_info(site)}


@router.delete("/{site_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_site(
    site_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    service = SiteService(db)
    doomed = service.get(user.tenant_id, site_id)
    from app.site_builder.hosts import site_hosts

    hosts = (*site_hosts(db, doomed)[0], *addresses.alias_hosts(db, doomed))
    service.delete(user.tenant_id, site_id)
    db.commit()
    revalidate.site_changed(db, site_id, hosts=hosts, include_site_hosts=False)
    # Images are destroyed only after the delete is durable; a failure stays queued and is retried.
    try:
        flush_pending(db)
    except Exception:  # noqa: BLE001 - the delete already succeeded; never fail the response
        logger.exception("site asset clean-up failed; ids stay queued")
        db.rollback()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{site_id}/versions")
def list_versions(
    site_id: UUID,
    limit: int = Query(DEFAULT_VERSION_PAGE, ge=1, le=MAX_VERSION_PAGE),
    before: int | None = Query(None, ge=1, description="Return versions older than this number"),
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_user),
):
    service = SiteService(db)
    site = service.get(user.tenant_id, site_id)
    versions, next_before = service.list_versions(
        user.tenant_id, site_id, limit=limit, before=before
    )
    return {
        "data": [service.version_dict(v, site) for v in versions],
        "meta": {"next_before": next_before},
    }


@router.get("/{site_id}/versions/{version_id}")
def get_version(
    site_id: UUID,
    version_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_user),
):
    service = SiteService(db)
    site = service.get(user.tenant_id, site_id)
    version = service.get_version(user.tenant_id, site_id, version_id)
    return {"data": service.version_dict(version, site, with_spec=True)}


@router.post("/{site_id}/restore", status_code=status.HTTP_201_CREATED)
def restore_version(
    site_id: UUID,
    body: RestoreRequest,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    """Write a new draft version that copies an older one. History is never rewritten."""
    service = SiteService(db)
    version = service.restore(user.tenant_id, site_id, body.version_id, user.id)
    db.commit()
    site = service.get(user.tenant_id, site_id)
    return {
        "data": {"version": service.version_dict(version, site), "site": service.site_dict(site)}
    }


async def publish_rate_limit(user: UserResponse = Depends(get_current_tenant_admin)) -> None:
    try:
        await enforce_identifier_limit_nonblocking(site_publish_rate_limiter, f"user:{user.id}")
    except HTTPException as exc:
        if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
            raise
        raise SiteError(
            429,
            "rate_limited",
            "Too many publish requests. Try again in a minute.",
            headers={"Retry-After": str(site_publish_rate_limiter.window_seconds)},
            retry_after_seconds=site_publish_rate_limiter.window_seconds,
        ) from exc


async def publish_day_limit(
    request: Request, user: UserResponse = Depends(get_current_tenant_admin)
):
    """Per tenant per day: a site cannot be flipped live and back to dodge review. Only a publish
    that goes through counts: an attempt refused (brand check, QA, 409, 403) gives its slot back, so
    a failing publish cannot use up the day's allowance."""
    identifier = f"tenant:{user.tenant_id}"
    member: str | None = None
    loop = asyncio.get_running_loop()
    if getattr(site_publish_day_limiter, "_bound_loop", loop) is not loop:
        site_publish_day_limiter._redis = None  # its client belonged to a dead event loop (tests)
    site_publish_day_limiter._bound_loop = loop
    try:
        member = await site_publish_day_limiter.try_acquire_member(identifier)
        full = member is None
    except Exception:  # noqa: BLE001 - Redis down: fail open, as every other limiter here does
        logger.warning("publish day limiter unavailable; letting the request through")
        full = False
    if full:
        raise SiteError(
            429,
            "publish_limit_reached",
            "This account has reached today's publish limit. Try again tomorrow.",
            headers={"Retry-After": str(site_publish_day_limiter.window_seconds)},
            retry_after_seconds=site_publish_day_limiter.window_seconds,
        )
    try:
        yield
    finally:
        if member and not getattr(request.state, "publish_went_through", False):
            try:  # give back exactly this request's own slot
                await site_publish_day_limiter.release_member(identifier, member)
            except (
                Exception
            ):  # noqa: BLE001 - a Redis hiccup must not turn a clean answer into a 500
                logger.warning("could not give back a publish slot for {}", identifier)


@router.post(
    "/{site_id}/publish", dependencies=[Depends(publish_rate_limit), Depends(publish_day_limit)]
)
def publish_site(
    site_id: UUID,
    request: Request,
    confirm_samples: str | None = Query(None),
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    entitlements = _entitlements(db, user)
    service = SiteService(db)
    account_state.require_active(db, user.tenant_id, user.id)
    current = service.get(user.tenant_id, site_id)
    # Sample content needs the owner's confirmation (409 with the list); asked before the slow quality check.
    confirmed_for = parse_confirmation(confirm_samples)
    service.require_sample_content_confirmed(user.tenant_id, site_id, confirmed_for)
    # The draft this request is about: `publish` refuses (409 `draft_changed`) if it moved before the
    # lock, whether or not a QA check ran, so an edit racing a publish is never published unseen.
    verified = current.draft_version_id
    verdict = None  # None = no check ran (gate off, or nothing new to publish): `quality_check.status` says so
    if verified and (
        verified != current.published_version_id or current.status != SiteStatus.PUBLISHED
    ):
        # The QA worker takes seconds: it runs before the row lock `publish` takes, and its verdict
        # is for this exact draft. The check also runs when the draft IS the old published version
        # but the site is offline (unpublished or lapsed): going live again is a publish too.
        # (Off by default; see site_builder/qa.py.)
        # The call can take up to 100 s. Read what it needs, then end the read transaction so this
        # request does not sit "idle in transaction" holding a pooled connection that whole time
        # (`publish` below re-reads the site under its own lock, and nothing here is used after).
        qa_site_id, qa_slug = current.id, current.slug
        db.commit()
        verdict = qa.require_pass(site_id=qa_site_id, slug=qa_slug, version_id=verified)
    site = service.publish(
        user.tenant_id,
        site_id,
        entitlements,
        expected_version_id=verified,
        confirm_samples=confirmed_for,
    )
    db.commit()
    request.state.publish_went_through = True
    revalidate.site_changed(db, site.id)
    # `quality_check` is a sibling of `data`, not a field of the site: warnings of THIS publish (an
    # unfilled picture spot, a small tap target) that did not block it.
    return {"data": service.site_dict(site), "quality_check": qa_findings.quality_check(verdict)}


@router.post("/{site_id}/unpublish")
def unpublish_site(
    site_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    service = SiteService(db)
    site = service.unpublish(user.tenant_id, site_id)
    db.commit()
    revalidate.site_changed(db, site.id)
    return {"data": service.site_dict(site)}


async def preview_rate_limit(user: UserResponse = Depends(get_current_tenant_admin)) -> None:
    try:
        await enforce_identifier_limit_nonblocking(site_preview_rate_limiter, f"user:{user.id}")
    except HTTPException as exc:
        if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
            raise
        raise SiteError(
            429,
            "rate_limited",
            "Too many preview requests. Try again in a minute.",
            headers={"Retry-After": str(site_preview_rate_limiter.window_seconds)},
            retry_after_seconds=site_preview_rate_limiter.window_seconds,
        ) from exc


@router.post("/{site_id}/preview-token", dependencies=[Depends(preview_rate_limit)])
def mint_preview_token(
    site_id: UUID,
    body: PreviewTokenRequest,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    """A short-lived signed link that shows one version of the caller's own site in the editor's
    iframe. The site and the version are looked up inside the caller's tenant, so another tenant's
    ids answer 404 exactly like missing ones."""
    entitlements = _entitlements(db, user)
    service = SiteService(db)
    site = service.get(user.tenant_id, site_id)
    version_id = body.version_id or site.draft_version_id or site.published_version_id
    if version_id is None:
        raise SiteError(409, "no_draft_version", "There is nothing to preview yet.")
    version = service.get_version(
        user.tenant_id, site_id, version_id
    )  # 404 unless it is this site's
    # A preview is a page on the site's own address: it meets the gates a publish meets (an active
    # account, a plan that includes publishing, an identity that is not a borrowed brand).
    account_state.require_active(db, user.tenant_id, user.id)
    entitlements.require("site_publish")
    service.require_clean_version_identity(user.tenant_id, site, version)
    service.require_scanned_version(version)  # a version stored under looser rules is not shown
    minted = preview.mint(site, version_id, body.path)
    return {"data": {**minted, "version_id": str(version_id)}}


# --- generation ---------------------------------------------------------------------------------

_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9_.:-]{8,80}$")
_JOB_PAGE = 10


def _job_view(service: SiteService, job: SiteGenerationJob) -> dict:
    numbers = service.version_numbers({job.result_version_id}) if job.result_version_id else {}
    return jobs.job_dict(job, numbers.get(job.result_version_id))


@router.post("/{site_id}/generate", status_code=status.HTTP_202_ACCEPTED)
def generate_site(
    site_id: UUID,
    body: GenerateRequest,
    response: Response,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    """Start generating the site's draft from a business brief. Poll `GET /{site_id}/jobs/{job_id}`.

    `Idempotency-Key` is required: a retry with the same key returns the same job (200) and never
    spends a second generation.
    """
    if not idempotency_key or not _IDEMPOTENCY_KEY.match(idempotency_key):
        raise SiteError(
            422,
            "idempotency_key_required",
            "Send an Idempotency-Key header (8 to 80 letters, digits or - _ . :) so a retry cannot "
            "use a second generation.",
        )
    if body.blueprint != "auto" and body.blueprint not in BLUEPRINT_IDS:
        raise SiteError(
            422,
            "unknown_blueprint",
            "That blueprint does not exist.",
            allowed=["auto", *BLUEPRINT_IDS],
        )
    entitlements = _entitlements(db, user)
    service = SiteService(db)
    service.get(user.tenant_id, site_id)  # 404 for a missing or foreign site
    faults = check_brief(body.brief)
    if faults:
        raise SiteError(
            422,
            "invalid_brief",
            "The business details are not valid.",
            errors=[f.as_dict() for f in faults[:25]],
        )
    brief_texts, brief_lead = brands.identity_texts_of_brief(body.brief)
    brand_hits = brands.check_fields(brief_texts, user.tenant_id, brief_lead)
    if brand_hits:  # the same check runs again at publish; failing early saves the model spend
        raise SiteError(
            422,
            "brand_not_allowed",
            brands.message_for(brand_hits),
            where=sorted({h.where for h in brand_hits})[:10],
        )
    brief, notices = normalise_with_notices(body.brief)
    payload = jobs.request_payload(brief, body.blueprint, notices)

    job, created = ledger.reserve_job(
        db,
        entitlements,
        SiteJobKind.GENERATE,
        site_id=site_id,
        user_id=user.id,
        idempotency_key=idempotency_key,
        request=payload,
    )
    if not created:
        if (job.request or {}).get("request_digest") != payload["request_digest"]:
            raise SiteError(
                409,
                "idempotency_key_reused",
                "That Idempotency-Key was already used for a different request.",
            )
        response.status_code = status.HTTP_200_OK
        return {"data": _job_view(service, job)}
    db.commit()  # the worker reads the job row: it must be visible before it is queued
    try:
        anyio.from_thread.run(jobs.enqueue_generation, job.id)
    except Exception:  # noqa: BLE001 - the queue is down; the job must not stay charged
        logger.exception("could not queue site generation job {}", job.id)
        job = db.get(SiteGenerationJob, job.id)
        ledger.record_failure(
            db, job, code="queue_unavailable", message="Generation is temporarily unavailable."
        )
        db.commit()
        raise SiteError(
            503, "queue_unavailable", "Generation is temporarily unavailable. Try again shortly."
        ) from None
    return {"data": _job_view(service, job)}


@router.get("/{site_id}/jobs")
def list_site_jobs(
    site_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_user),
):
    """The latest jobs of a site, newest first: how the editor resumes polling after a reload."""
    service = SiteService(db)
    service.get(user.tenant_id, site_id)
    rows = (
        db.execute(
            select(SiteGenerationJob)
            .where(
                SiteGenerationJob.tenant_id == user.tenant_id, SiteGenerationJob.site_id == site_id
            )
            .order_by(SiteGenerationJob.created_at.desc())
            .limit(_JOB_PAGE)
        )
        .scalars()
        .all()
    )
    return {"data": [_job_view(service, j) for j in rows]}


@router.get("/{site_id}/jobs/{job_id}")
def get_site_job(
    site_id: UUID,
    job_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_user),
):
    service = SiteService(db)
    service.get(user.tenant_id, site_id)
    job = db.execute(
        select(SiteGenerationJob).where(
            SiteGenerationJob.id == job_id,
            SiteGenerationJob.tenant_id == user.tenant_id,
            SiteGenerationJob.site_id == site_id,
        )
    ).scalar_one_or_none()
    if job is None:
        raise SiteError(404, "job_not_found", "Job not found")
    return {"data": _job_view(service, job)}


# --- editing ---------------------------------------------------------------------------------------


def _limited(limiter, noun: str):
    async def dependency(user: UserResponse = Depends(get_current_tenant_admin)) -> None:
        try:
            await enforce_identifier_limit_nonblocking(limiter, f"user:{user.id}")
        except HTTPException as exc:
            if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
                raise
            raise SiteError(
                429,
                "rate_limited",
                f"Too many {noun} requests. Try again in a minute.",
                headers={"Retry-After": str(limiter.window_seconds)},
                retry_after_seconds=limiter.window_seconds,
            ) from exc

    return dependency


edit_rate_limit = _limited(site_edit_rate_limiter, "edit")
ops_rate_limit = _limited(site_ops_rate_limiter, "edit")


@router.post("/{site_id}/edit", dependencies=[Depends(edit_rate_limit)])
def ai_edit_site(
    site_id: UUID,
    body: EditRequest,
    response: Response,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    """Change the draft from a plain-language request ("make the hero darker").

    Runs inside the request (a few seconds). An applied edit is stored as a new draft version and is
    the only outcome that uses one of the month's edits; unsupported, clarify, no-change and failed
    answers are free. `Idempotency-Key` is required: a retry returns the same answer.
    """
    if not idempotency_key or not _IDEMPOTENCY_KEY.match(idempotency_key):
        raise SiteError(
            422,
            "idempotency_key_required",
            "Send an Idempotency-Key header (8 to 80 letters, digits or - _ . :) so a retry cannot "
            "use a second edit.",
        )
    entitlements = _entitlements(db, user)
    result, created = edits.ai_edit(
        db,
        entitlements,
        tenant_id=user.tenant_id,
        user_id=user.id,
        site_id=site_id,
        base_version_id=body.base_version_id,
        instruction=body.instruction.strip(),
        selected_section_id=body.selected_section_id,
        viewing_page_slug=body.viewing_page_slug,
        recent=[r.model_dump() for r in body.recent],
        idempotency_key=idempotency_key,
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return {"data": result}


@router.post("/{site_id}/ops", dependencies=[Depends(ops_rate_limit)])
def apply_ops(
    site_id: UUID,
    body: OpsRequest,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    """Apply EditOps from the editor's own tools. Free (no AI, never counted against the allowance)."""
    entitlements = _entitlements(db, user)
    result = edits.apply_direct(
        db,
        entitlements,
        tenant_id=user.tenant_id,
        user_id=user.id,
        site_id=site_id,
        base_version_id=body.base_version_id,
        ops=body.ops,
        label=body.label,
        confirm_mass_delete=body.confirm_mass_delete,
    )
    return {"data": result}


@router.post("/{site_id}/undo", dependencies=[Depends(ops_rate_limit)])
def undo_edit(
    site_id: UUID,
    body: UndoRequest,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    entitlements = _entitlements(db, user)
    return {
        "data": edits.undo(
            db,
            entitlements,
            tenant_id=user.tenant_id,
            site_id=site_id,
            base_version_id=body.base_version_id,
        )
    }


@router.post("/{site_id}/redo", dependencies=[Depends(ops_rate_limit)])
def redo_edit(
    site_id: UUID,
    body: RedoRequest,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    entitlements = _entitlements(db, user)
    return {
        "data": edits.redo(
            db,
            entitlements,
            tenant_id=user.tenant_id,
            site_id=site_id,
            base_version_id=body.base_version_id,
            version_id=body.version_id,
        )
    }
