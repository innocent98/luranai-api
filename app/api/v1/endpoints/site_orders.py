"""Site orders (tenant API): `/api/v1/site-orders`, the owner's view of what was bought on their sites.

Every route is tenant-admin only: an order carries the buyer's name, phone, email and address. Reads
are not behind the Site Builder kill switch or the plan gate (an owner must always be able to see and
export what customers paid for), and every query is scoped to the caller's tenant: another tenant's
order answers 404 like a missing one. The one write, `POST /{order_id}/stage`, is scoped the same way.
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from loguru import logger
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant_admin, get_db
from app.api.v1.endpoints.site_payments import _audit, _NoEchoRoute
from app.db.models.site_commerce import OrderStage, OrderStatus
from app.schemas.site_commerce import OrderStagePut
from app.schemas.user import UserResponse
from app.site_builder import orders
from app.site_builder.service import SiteService


class _StageRoute(_NoEchoRoute):
    message = "Send stage as one of packed, shipped, delivered or cancelled."


router = APIRouter()
# Only the stage route gets the fixed 422 body; the reads keep FastAPI's own.
stage_router = APIRouter(route_class=_StageRoute)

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


@stage_router.post("/{order_id}/stage")
def set_order_stage(
    order_id: UUID,
    body: OrderStagePut,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    """Move a paid order on, which emails the buyer. No plan gate and no builder kill switch: money was
    taken, so the order must be fulfillable."""
    order, left = orders.set_stage(db, user.tenant_id, order_id, OrderStage(body.stage))
    if left is not None:
        try:
            _audit(
                db,
                user,
                "site_order_stage_changed",
                f"Moved an order to {body.stage}",
                target_type="site_order",
                target_id=order_id,
                stage=body.stage,
                previous=left.value,
            )
        except Exception:  # noqa: BLE001 - the move is committed; a lost note is not a failure
            db.rollback()
            logger.error("could not record the stage change of order {}", order_id)
    return {"data": orders.order_dict(order)}


router.include_router(stage_router)
