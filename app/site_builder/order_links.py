"""The private tracking link of an order (`https://<secure host>/_luran/order?t=<token>`).

Only the SHA-256 of a token is stored, so a later email cannot repeat an earlier link: **every send
makes a new token and every unexpired one works**. The token is only ever in the buyer's email and,
once, in the body of the lookup request: never in a path, a log line or an error.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site_commerce import SiteOrder, SiteOrderLink

TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")  # `secrets.token_urlsafe(32)`


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def mint(db: Session, order: SiteOrder, *, now: datetime | None = None) -> str:
    """A new token for `order`. The caller commits BEFORE sending it anywhere."""
    now = now or datetime.now(UTC)
    token = secrets.token_urlsafe(32)
    db.add(
        SiteOrderLink(
            token_sha256=_digest(token),
            tenant_id=order.tenant_id,
            order_id=order.id,
            created_at=now,
            expires_at=now + timedelta(days=settings.SITE_ORDER_LINK_DAYS),
        )
    )
    return token


def find(db: Session, site_id: UUID, token: Any) -> SiteOrder | None:
    """The order of `site_id` this token opens, or None: a malformed, unknown or expired token and
    another site's token are all the same None."""
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        return None
    return db.execute(
        select(SiteOrder)
        .join(SiteOrderLink, SiteOrderLink.order_id == SiteOrder.id)
        .where(
            SiteOrderLink.token_sha256 == _digest(token),
            SiteOrderLink.expires_at > datetime.now(UTC),
            SiteOrder.site_id == site_id,
        )
    ).scalar_one_or_none()
