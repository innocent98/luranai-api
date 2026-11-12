"""Write path for consented Explore events.

Nothing is stored unless the kill switch is on AND the customer's Personalise switch is on, and
every subject is re-checked server-side (R9): the client never decides what is visible, which
variant it was in, or when the event happened (R7).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.customer_engagement import CustomerBusinessFollow, TenantChannelPost
from app.db.models.customer_user import CustomerUser
from app.db.models.explore import ExploreEvent
from app.db.models.tenant import Tenant, TenantStatus
from app.schemas.explore_feed import ExploreEventsRequest
from app.services.channel_post_visibility import visible_posts_select
from app.services.explore_ranking import ranking_variant_for

log = logging.getLogger(__name__)

# Must repeat the partial unique index predicate so ON CONFLICT can infer that index.
_IMPRESSION_INDEX_COLUMNS = [
    "customer_user_id",
    "subject_type",
    "subject_id",
    "surface",
    "occurred_hour",
]


class ExploreEventsService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def record(
        self, customer_id: UUID, payload: ExploreEventsRequest, *, now: datetime | None = None
    ) -> int:
        """Store the visible events of a batch; returns how many rows were offered to the insert."""
        if not settings.EXPLORE_EVENTS_ENABLED:
            return 0
        consented = self.db.scalar(
            select(CustomerUser.explore_personalisation_enabled).where(
                CustomerUser.id == customer_id
            )
        )
        if not consented:
            return 0

        now = (now or datetime.now(UTC)).astimezone(UTC)
        hour = now.replace(minute=0, second=0, microsecond=0)

        post_ids = {e.subject_id for e in payload.events if e.subject_type == "post"}
        business_ids = {e.subject_id for e in payload.events if e.subject_type == "business"}
        post_tenants = self._visible_posts(customer_id, post_ids)
        visible_businesses = self._visible_businesses(customer_id, business_ids)

        variant = ranking_variant_for(customer_id)
        rows: list[dict] = []
        seen: set[tuple] = set()
        for e in payload.events:
            # One request may not store the same event twice (caps tap/hide/share spam).
            key = (e.type, e.subject_type, e.subject_id, e.surface, e.method)
            if key in seen:
                continue
            seen.add(key)
            tenant_id = post_id = None
            if e.subject_type == "post":
                if e.subject_id not in post_tenants:
                    continue
                tenant_id, post_id = post_tenants[e.subject_id], e.subject_id
            elif e.subject_type == "business":
                if e.subject_id not in visible_businesses:
                    continue
                tenant_id = e.subject_id
            rows.append(
                {
                    "customer_user_id": customer_id,
                    "tenant_id": tenant_id,
                    "post_id": post_id,
                    "subject_id": e.subject_id,
                    "event_type": e.type,
                    "subject_type": e.subject_type,
                    "surface": e.surface,
                    "position": e.position,
                    "method": e.method,
                    "ranking_variant": variant,
                    "occurred_hour": hour,
                    "created_at": now,
                }
            )

        dropped = len(payload.events) - len(rows)
        if dropped:
            log.info("explore events dropped (unknown or invisible subject): %d", dropped)
        if not rows:
            return 0

        dialect = self.db.get_bind().dialect.name
        dialect_insert = postgresql.insert if dialect == "postgresql" else sqlite.insert
        stmt = (
            dialect_insert(ExploreEvent)
            .values(rows)
            .on_conflict_do_nothing(
                index_elements=_IMPRESSION_INDEX_COLUMNS,
                index_where=ExploreEvent.event_type == "impression",
            )
        )
        try:
            self.db.execute(stmt)
            self.db.commit()
        except IntegrityError:
            # The subject was deleted between the visibility check and the insert.
            self.db.rollback()
            log.info("explore events insert hit an FK violation; batch dropped")
            return 0
        return len(rows)

    def _visible_posts(self, customer_id: UUID, ids: set[UUID | None]) -> dict[UUID, UUID]:
        wanted = {i for i in ids if i is not None}
        if not wanted:
            return {}
        stmt = visible_posts_select(
            customer_id, TenantChannelPost.id, TenantChannelPost.tenant_id
        ).where(TenantChannelPost.id.in_(wanted))
        return dict(self.db.execute(stmt).tuples().all())

    def _visible_businesses(self, customer_id: UUID, ids: set[UUID | None]) -> set[UUID]:
        wanted = {i for i in ids if i is not None}
        if not wanted:
            return set()
        stmt = (
            select(Tenant.id)
            .outerjoin(
                CustomerBusinessFollow,
                (CustomerBusinessFollow.tenant_id == Tenant.id)
                & (CustomerBusinessFollow.customer_user_id == customer_id),
            )
            .where(
                Tenant.id.in_(wanted),
                Tenant.status == TenantStatus.ACTIVE,
                ((Tenant.is_publicly_listed.is_(True)) & Tenant.public_slug.is_not(None))
                | (CustomerBusinessFollow.id.is_not(None)),
            )
        )
        return set(self.db.scalars(stmt))
