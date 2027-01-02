"""Site customers (tenant API): `/api/v1/site-customers`, the buyers with an account on the owner's sites.

Tenant-admin only: these are names, emails and phone numbers. Like the order reads, neither the Site
Builder kill switch nor the plan gate applies (the owner's customers stay theirs), and another tenant's
site answers 404 like a missing one.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant_admin, get_db
from app.api.v1.endpoints.site_orders import _scope
from app.schemas.user import UserResponse
from app.site_builder import customers, orders

router = APIRouter()


@router.get("")
def list_customers(
    response: Response,
    site_id: UUID | None = Query(default=None),
    limit: int = Query(default=orders.DEFAULT_PAGE, ge=1, le=orders.MAX_PAGE),
    cursor: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    _scope(db, user, site_id)
    rows, nxt = customers.list_customers(
        db, user.tenant_id, site_id=site_id, limit=limit, cursor=cursor
    )
    response.headers["Cache-Control"] = "no-store"
    return {"data": rows, "next_cursor": nxt}


@router.get("/export.csv")
def export_customers(
    site_id: UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    _scope(db, user, site_id)
    return StreamingResponse(
        customers.export_csv(db, user.tenant_id, site_id),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="customers.csv"',
            "Cache-Control": "no-store",
        },
    )
