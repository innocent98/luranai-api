"""The public "Report this site" form endpoint. No sign-in; capped; never reveals whether the site exists."""

from __future__ import annotations

import asyncio

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.db.models.site import ReportReason
from app.services.enhanced_audit_service import EnhancedAuditService
from app.site_builder import reports
from app.site_builder.errors import SiteError
from app.utils.http_rate_limiter import (
    enforce_identifier_limit_nonblocking,
    site_report_capped_notice_limiter,
    site_report_ip_limiter,
    site_report_overflow_seen_limiter,
    site_report_site_limiter,
)

router = APIRouter()


class ReportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    site: str = Field(
        ..., min_length=2, max_length=300, description="The page address or the site's address name"
    )
    reason: ReportReason
    details: str | None = Field(default=None, max_length=reports.MAX_DETAILS)
    hp: str | None = Field(
        default=None, max_length=200, description="Honeypot: real visitors leave it empty"
    )


async def _limit(limiter, ident: str, message: str) -> None:
    try:
        await enforce_identifier_limit_nonblocking(limiter, ident)
    except HTTPException as exc:
        if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
            raise
        raise SiteError(
            429,
            "rate_limited",
            message,
            headers={"Retry-After": str(limiter.window_seconds)},
            retry_after_seconds=limiter.window_seconds,
        ) from exc


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def report_site(
    body: ReportBody, request: Request, response: Response, db: Session = Depends(get_db)
):
    # A plain `def`: it runs in the threadpool, so the (synchronous) database work does not block
    # the event loop of an unauthenticated route. The Redis limiters are async and run on the loop.
    response.headers["Cache-Control"] = "no-store"
    ip = request.client.host if request.client else "unknown"
    visitor = reports.reporter_hash(ip)  # keyed on the IPv4 address or the IPv6 /64
    anyio.from_thread.run(
        _limit, site_report_ip_limiter, f"ip:{visitor[:24]}", "Too many reports. Try again later."
    )
    answer = {"data": {"status": "received", "message": "Thank you. Our team will look at this."}}
    if body.hp:  # a bot: look accepted, store nothing
        return answer
    site = reports.find_site(db, body.site)
    if site is None:
        return answer  # same answer: the form never says whether an address exists
    if reports.already_reported(db, site, visitor):
        return answer  # a repeat is neither stored nor counted against the site's allowance
    # The site's daily allowance is charged only for a report that will be stored, one per distinct
    # visitor (repeats are filtered above). Past it the report is not stored but counted on the
    # site's newest open report (`overflow_count`) and staff are told once a day, so a flood can
    # neither hide a site's real reports nor go unseen. The answer stays the same.
    try:
        anyio.from_thread.run(
            enforce_identifier_limit_nonblocking, site_report_site_limiter, f"site:{site.id}"
        )
    except HTTPException as exc:
        if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
            raise
        if _first_overflow_from(site, visitor):  # a visitor repeating a dropped report adds nothing
            reports.note_overflow(db, site)
            db.commit()
        _tell_staff(db, site)
        return answer
    reports.add_report(db, site, reason=body.reason, details=body.details, ip_hash=visitor)
    db.commit()
    return answer


def _first_overflow_from(site, visitor: str) -> bool:
    """True the first time today that this visitor's report about this site is dropped over the cap."""
    try:
        anyio.from_thread.run(
            enforce_identifier_limit_nonblocking,
            site_report_overflow_seen_limiter,
            f"site:{site.id}:{visitor[:24]}",
        )
        return True
    except HTTPException as exc:
        if exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
            return False
        raise


def _tell_staff(db: Session, site) -> None:
    """One audit-log entry a day per site (visible to staff): its report allowance was used up."""
    try:
        if not anyio.from_thread.run(_notice_due, str(site.id)):
            return
        EnhancedAuditService(db).log_action(
            action_type="site_reports_capped",
            performed_by_type="system",
            performed_by_id=None,
            performed_by_name="Site Builder",
            target_type="site",
            target_id=site.id,
            description=f"Report allowance reached for site {site.slug}: more reports are being dropped",
            severity="high",
            metadata={"slug": site.slug, "daily_limit": site_report_site_limiter.max_calls},
            tenant_id=site.tenant_id,
        )
    except Exception:  # noqa: BLE001 - never turn the form's clean answer into a 500
        logger.exception("could not record the report-cap notice")


async def _notice_due(identifier: str) -> bool:
    loop = asyncio.get_running_loop()
    if getattr(site_report_capped_notice_limiter, "_bound_loop", loop) is not loop:
        site_report_capped_notice_limiter._redis = None  # its client belonged to a dead event loop
    site_report_capped_notice_limiter._bound_loop = loop
    try:
        return await site_report_capped_notice_limiter.try_acquire(identifier)
    except Exception:  # noqa: BLE001
        return False
