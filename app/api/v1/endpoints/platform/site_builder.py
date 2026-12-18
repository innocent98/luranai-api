"""Platform-admin view of the Site Builder: what it costs us, per tenant, this month."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_platform_admin, get_db
from app.schemas.platform_admin import PlatformAdminResponse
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
