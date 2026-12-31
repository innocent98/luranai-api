"""Emails about a site order: what is queued, and when.

The queue is our own table (`site_order_emails`), written in the same transaction as the change it
reports, with no address in it. `app.workers.site_order_emails` sends what is queued. Nothing here
reaches the network or Redis: it is called from inside the locked paid step.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.db.models.site_commerce import EmailKind, SiteOrder, SiteOrderEmail


def queue(db: Session, order: SiteOrder, *kinds: EmailKind) -> None:
    """Add one row per kind. The caller holds the order's row lock and commits them with its change,
    and calls this only on a transition, so a kind is queued at most once per order."""
    now = datetime.now(UTC)
    for kind in kinds:
        db.add(
            SiteOrderEmail(
                tenant_id=order.tenant_id,
                site_id=order.site_id,
                order_id=order.id,
                kind=kind,
                next_attempt_at=now,
                created_at=now,
            )
        )
