"""The owner's view of the buyers who have an account on their sites: a list and a CSV export.

Accounts only (a guest who paid is in the orders). Saved addresses are not shown: an order carries the
address it was sent to. Every query is scoped to one tenant.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from app.db.models.site_commerce import OrderStatus, SiteAccount, SiteOrder
from app.site_builder.collections import _csv_cell, _decode_cursor, _encode_cursor
from app.site_builder.orders import MAX_EXPORT_ROWS, _aware

EXPORT_PAGE = 500
CSV_HEADER = [
    "email",
    "name",
    "phone",
    "created_at",
    "last_sign_in_at",
    "paid_orders",
    "last_order_at",
    "site_id",
]


def _scoped(tenant_id: UUID, site_id: UUID | None):
    stmt = select(SiteAccount).where(SiteAccount.tenant_id == tenant_id)
    return stmt if site_id is None else stmt.where(SiteAccount.site_id == site_id)


def _iso(value: datetime | None) -> str | None:
    return _aware(value).isoformat() if value else None


def _dicts(db: Session, tenant_id: UUID, rows: list[SiteAccount]) -> list[dict]:
    """The rows as the API shows them, with each account's paid orders on its own site (one query)."""
    paid: dict[tuple[UUID, str], tuple[int, datetime]] = {}
    if rows:
        found = db.execute(
            select(
                SiteOrder.site_id,
                SiteOrder.buyer_email_hash,
                func.count(),
                func.max(SiteOrder.created_at),
            )
            .where(
                SiteOrder.tenant_id == tenant_id,
                SiteOrder.status == OrderStatus.PAID,
                tuple_(SiteOrder.site_id, SiteOrder.buyer_email_hash).in_(
                    [(r.site_id, r.email_hash) for r in rows]
                ),
            )
            .group_by(SiteOrder.site_id, SiteOrder.buyer_email_hash)
        ).all()
        paid = {(site, hashed): (count, last) for site, hashed, count, last in found}
    out = []
    for row in rows:
        count, last = paid.get((row.site_id, row.email_hash), (0, None))
        out.append(
            {
                "id": str(row.id),
                "site_id": str(row.site_id),
                "email": row.email,
                "name": row.name,
                "phone": row.phone,
                "created_at": _iso(row.created_at),
                "last_sign_in_at": _iso(row.last_sign_in_at),
                "paid_orders": count,
                "last_order_at": _iso(last),
            }
        )
    return out


def list_customers(
    db: Session, tenant_id: UUID, *, site_id: UUID | None, limit: int, cursor: str | None
) -> tuple[list[dict], str | None]:
    """Newest account first."""
    stmt = _scoped(tenant_id, site_id)
    if cursor:
        created, ident = _decode_cursor(cursor)
        stmt = stmt.where(
            (SiteAccount.created_at < created)
            | ((SiteAccount.created_at == created) & (SiteAccount.id < ident))
        )
    rows = list(
        db.execute(
            stmt.order_by(SiteAccount.created_at.desc(), SiteAccount.id.desc()).limit(limit + 1)
        ).scalars()
    )
    nxt = None
    if len(rows) > limit:
        rows = rows[:limit]
        nxt = _encode_cursor(rows[-1].created_at, rows[-1].id)
    return _dicts(db, tenant_id, rows), nxt


def _pages(db: Session, tenant_id: UUID, site_id: UUID | None) -> Iterator[list[SiteAccount]]:
    """Oldest first, in pages (never all in memory), capped."""
    last: tuple[datetime, UUID] | None = None
    sent = 0
    while sent < MAX_EXPORT_ROWS:
        stmt = _scoped(tenant_id, site_id)
        if last:
            stmt = stmt.where(
                (SiteAccount.created_at > last[0])
                | ((SiteAccount.created_at == last[0]) & (SiteAccount.id > last[1]))
            )
        rows = list(
            db.execute(
                stmt.order_by(SiteAccount.created_at, SiteAccount.id).limit(
                    min(EXPORT_PAGE, MAX_EXPORT_ROWS - sent)
                )
            ).scalars()
        )
        if not rows:
            return
        sent += len(rows)
        last = (_aware(rows[-1].created_at), rows[-1].id)
        yield rows


def export_csv(db: Session, tenant_id: UUID, site_id: UUID | None) -> Iterator[str]:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_HEADER)
    yield buffer.getvalue()
    for rows in _pages(db, tenant_id, site_id):
        buffer.seek(0)
        buffer.truncate()
        for customer in _dicts(db, tenant_id, rows):
            writer.writerow([_csv_cell(customer[column]) for column in CSV_HEADER])
        yield buffer.getvalue()
