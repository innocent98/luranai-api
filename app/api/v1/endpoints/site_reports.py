"""The public "Report this site" form endpoint. No sign-in; capped; never reveals whether the site exists."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.db.models.site import ReportReason
from app.site_builder import reports
from app.site_builder.errors import SiteError
from app.utils.http_rate_limiter import (
    enforce_identifier_limit_nonblocking,
    site_report_ip_limiter,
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
async def report_site(
    body: ReportBody, request: Request, response: Response, db: Session = Depends(get_db)
):
    response.headers["Cache-Control"] = "no-store"
    ip = request.client.host if request.client else "unknown"
    await _limit(
        site_report_ip_limiter,
        f"ip:{reports.reporter_hash(ip)[:24]}",
        "Too many reports. Try again later.",
    )
    answer = {"data": {"status": "received", "message": "Thank you. Our team will look at this."}}
    if body.hp:  # a bot: look accepted, store nothing
        return answer
    site = reports.find_site(db, body.site)
    if site is not None:
        try:  # past the daily cap the report is dropped, with the same answer: no hint that the site exists
            await enforce_identifier_limit_nonblocking(site_report_site_limiter, f"site:{site.id}")
        except HTTPException as exc:
            if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
                raise
            return answer
    reports.file_report(db, target=body.site, reason=body.reason, details=body.details, ip=ip)
    db.commit()
    return answer
