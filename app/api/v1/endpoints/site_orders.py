"""Site orders (tenant API): `/api/v1/site-orders`, the owner's view of what was bought on their sites.

Every route is tenant-admin only: an order carries the buyer's name, phone, email and address. Reads
are not behind the Site Builder kill switch or the plan gate (an owner must always be able to see and
export what customers paid for), and every query is scoped to the caller's tenant: another tenant's
order answers 404 like a missing one.
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant_admin, get_db
from app.db.models.site_commerce import OrderStatus
from app.schemas.user import UserResponse
from app.site_builder import orders
from app.site_builder.service import SiteService

router = APIRouter()

StatusFilter = Literal["pending", "paid", "failed", "expired", "mismatch"]


def _scope(db: Session, user: UserResponse, site_id: UUID | None) -> UUID | None:
    """404 for a site that is not the caller's (the filter must not probe other tenants' sites)."""
    if site_id is not None:
        SiteService(db).get(user.tenant_id, site_id)
    return site_id


@router.get("")
def list_orders(
    site_id: UUID | None = Query(default=None),
    status_filter: StatusFilter | None = Query(default=None, alias="status"),
    limit: int = Query(default=orders.DEFAULT_PAGE, ge=1, le=orders.MAX_PAGE),
    cursor: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    _scope(db, user, site_id)
    rows, nxt = orders.OrderService(db).list(
        user.tenant_id,
        site_id=site_id,
        status=OrderStatus(status_filter) if status_filter else None,
        limit=limit,
        cursor=cursor,
    )
    return {"data": [orders.order_dict(r) for r in rows], "next_cursor": nxt}


# Static paths come before `/{order_id}`: a UUID path parameter would answer 422 for them.
@router.get("/export.csv")
def export_orders(
    site_id: UUID | None = Query(default=None),
    status_filter: StatusFilter | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    _scope(db, user, site_id)
    service = orders.OrderService(db)
    stream = orders.export_csv(
        service, user.tenant_id, site_id, OrderStatus(status_filter) if status_filter else None
    )
    return StreamingResponse(
        stream,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="orders.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/{order_id}")
def get_order(
    order_id: UUID,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    return {"data": orders.order_dict(orders.OrderService(db).get(user.tenant_id, order_id))}
