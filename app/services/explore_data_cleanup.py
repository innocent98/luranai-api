"""Customer-side Explore data cleanup.

`delete_customer_explore_data` is the single call any customer purge must make. The FK
`ON DELETE CASCADE` on `explore_events.customer_user_id` is the belt-and-braces. Nothing here is
gated by any flag: erasing data must work even when collection is switched off.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.db.models.explore import ExploreEvent


def delete_customer_explore_events(db: Session, customer_user_id: UUID) -> int:
    """Delete every Explore event of one customer (by customer id only); returns the row count."""
    result = db.execute(
        delete(ExploreEvent).where(ExploreEvent.customer_user_id == customer_user_id)
    )
    db.commit()
    return result.rowcount or 0


def delete_customer_explore_data(db: Session, customer_user_id: UUID) -> dict[str, int]:
    """Delete all of a customer's Explore data; returns counts per kind.

    This is the single call any customer purge must make. Currently events only.
    """
    return {"events": delete_customer_explore_events(db, customer_user_id)}
