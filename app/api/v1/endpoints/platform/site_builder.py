"""Platform-admin view of the Site Builder: what it costs us, per tenant, this month."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_platform_admin, get_current_super_admin, get_db
from app.schemas.platform_admin import PlatformAdminResponse
from app.db.models.site import ReportStatus
from app.site_builder import reports, takedown
from app.site_builder.usage import cost_by_tenant, month_bounds
from app.utils.http_rate_limiter import platform_admin_rate_limit

router = APIRouter()


@router.get("/costs", dependencies=[Depends(platform_admin_rate_limit)])
def site_builder_costs(
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    admin: PlatformAdminResponse = Depends(get_current_platform_admin),
):
    """Model spend per tenant for the current UTC month, biggest first. Failed jobs still cost us."""
    start, end = month_bounds()
    rows = cost_by_tenant(db, limit=limit)
    return {
        "data": rows,
        "meta": {
            "month": start.strftime("%Y-%m"),
            "total_usd": round(sum(r["cost_usd"] for r in rows), 6),
            "window": [start.isoformat(), end.isoformat()],
        },
    }


class TakedownRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., min_length=3, max_length=240)


def _takedown_answer(site) -> dict:
    return {
        "data": {
            "id": str(site.id),
            "tenant_id": str(site.tenant_id),
            "slug": site.slug,
            "status": site.status.value,
            "suspended_at": site.suspended_at.isoformat() if site.suspended_at else None,
            "suspended_reason": site.suspended_reason,
        }
    }


@router.post("/sites/{site_id}/suspend", dependencies=[Depends(platform_admin_rate_limit)])
def suspend_site(
    site_id: UUID,
    body: TakedownRequest,
    db: Session = Depends(get_db),
    admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """Take a site down now (abuse, a legal request). The renderer stops serving it and its cache is
    purged right after the commit; the owner cannot publish, rename or delete it. Audited."""
    site = takedown.suspend(
        db, site_id, reason=body.reason, admin_id=admin.id, admin_email=admin.email
    )
    return _takedown_answer(site)


@router.post("/sites/{site_id}/unsuspend", dependencies=[Depends(platform_admin_rate_limit)])
def unsuspend_site(
    site_id: UUID,
    body: TakedownRequest,
    db: Session = Depends(get_db),
    admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """Lift a suspension: a site that was published is live again. Audited."""
    site = takedown.unsuspend(
        db, site_id, reason=body.reason, admin_id=admin.id, admin_email=admin.email
    )
    return _takedown_answer(site)


@router.get("/reports", dependencies=[Depends(platform_admin_rate_limit)])
def list_site_reports(
    status: ReportStatus | None = Query(ReportStatus.OPEN),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=100000),
    db: Session = Depends(get_db),
    admin: PlatformAdminResponse = Depends(get_current_platform_admin),
):
    """Abuse reports, newest first (default: the open ones). Pass `status=` for dismissed or actioned."""
    rows, total = reports.list_reports(db, status=status, limit=limit, offset=offset)
    return {"data": rows, "meta": {"total": total, "limit": limit, "offset": offset}}


class ResolveReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: ReportStatus = Field(..., description="dismissed or actioned")
    note: str | None = Field(default=None, max_length=500)


@router.post("/reports/{report_id}/resolve", dependencies=[Depends(platform_admin_rate_limit)])
def resolve_site_report(
    report_id: UUID,
    body: ResolveReport,
    db: Session = Depends(get_db),
    admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """Close a report as `dismissed` (nothing wrong) or `actioned` (the site was dealt with: suspend it
    with `POST /sites/{id}/suspend` first, or say in the note what was done instead)."""
    view = reports.resolve(
        db,
        report_id,
        action=body.action,
        note=body.note,
        admin_id=admin.id,
        admin_email=admin.email,
    )
    db.commit()
    return {"data": view}
