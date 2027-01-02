"""Stock of item options. Checkout only checks it (`orders.price_cart`); the one place it goes down
is here, called by `orders.verify_order` in the transaction that moves an order to `paid`. Nothing
holds stock for an unpaid order, and cancelling a paid one puts nothing back: the owner edits it.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.offering import OfferingVariant


def take(db: Session, tenant_id: UUID, items: list[dict[str, Any]]) -> bool:
    """Take a paid order's quantities off its combinations. True when any line asked for more than
    was left (the count stops at zero), or for a combination the item no longer has: the owner has to
    look at that order.

    The caller holds the order's row lock and commits. The combinations are locked in id order, so
    two payments for the last one queue here and the second sees what the first left. Nothing is flushed: the caller may have unwritten columns on the
    order, and writing its row twice in one transaction would re-check its key to `sites`.
    """
    wanted: dict[UUID, int] = {}
    for line in items:
        variant_id = line.get("variant_id")
        if variant_id:
            wanted[UUID(variant_id)] = wanted.get(UUID(variant_id), 0) + line["qty"]
    if not wanted:
        return False
    with db.no_autoflush:
        rows = (
            db.execute(
                select(OfferingVariant)
                .where(OfferingVariant.tenant_id == tenant_id, OfferingVariant.id.in_(list(wanted)))
                .order_by(OfferingVariant.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            .scalars()
            .all()
        )
        short = len(rows) < len(wanted)  # removed since the buyer checked out
        for row in rows:
            if row.stock is None:
                continue
            short = short or wanted[row.id] > row.stock
            row.stock = max(0, row.stock - wanted[row.id])
    return short
