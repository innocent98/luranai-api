"""Customer reactions to channel posts.

One row per (post, customer); a PUT upserts, a DELETE removes. Only upvote/celebrate/love are
counted, and a customer's own reaction (including a downvote) is shown to them alone. Nothing
here reads the Personalise switch (R10) and reaction types are never logged per customer.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.customer_engagement import TenantChannelPost
from app.db.models.explore import ChannelPostReaction
from app.db.models.tenant import Tenant, TenantStatus
from app.schemas.channel_engagement import (
    POSITIVE_REACTIONS,
    EngagementCounts,
    PostEngagement,
    ReactionType,
)
from app.services.channel_post_visibility import is_post_visible
from app.utils.explore_flags import interactions_enabled


class PostNotVisible(Exception):
    """The post does not exist or this customer may not see it (deliberately indistinguishable)."""


def build_share_url(post_id: UUID, *, tenant_listed_and_active: bool) -> str | None:
    """Public deep link for a post, or None. Never falls back to FRONTEND_URL (R17)."""
    base = settings.CUSTOMER_FRONTEND_URL
    if not interactions_enabled() or not base or not tenant_listed_and_active:
        return None
    return f"{base.rstrip('/')}/c/{post_id}"


class ChannelReactionService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def set_reaction(
        self, customer_id: UUID, post_id: UUID, reaction_type: ReactionType
    ) -> PostEngagement:
        if not is_post_visible(self.db, customer_id, post_id):
            raise PostNotVisible
        tenant_id = self.db.scalar(
            select(TenantChannelPost.tenant_id).where(TenantChannelPost.id == post_id)
        )
        if tenant_id is None:
            raise PostNotVisible
        dialect_insert = (
            postgresql.insert if self.db.get_bind().dialect.name == "postgresql" else sqlite.insert
        )
        stmt = dialect_insert(ChannelPostReaction).values(
            post_id=post_id,
            tenant_id=tenant_id,
            customer_user_id=customer_id,
            reaction_type=reaction_type,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["post_id", "customer_user_id"],
            set_={"reaction_type": stmt.excluded.reaction_type, "updated_at": func.now()},
        )
        try:
            self.db.execute(stmt)
            self.db.commit()
        except IntegrityError:
            # The post or customer was deleted between the visibility check and the insert.
            self.db.rollback()
            raise PostNotVisible from None
        return self.engagement_for(customer_id, [post_id])[post_id]

    def clear_reaction(self, customer_id: UUID, post_id: UUID) -> PostEngagement:
        # Remove the caller's own row first, with no visibility check: a reaction must stay
        # removable after the post turns invisible. Nothing leaks, the row exists only if the
        # caller created it.
        self.db.execute(
            delete(ChannelPostReaction).where(
                ChannelPostReaction.post_id == post_id,
                ChannelPostReaction.customer_user_id == customer_id,
            )
        )
        self.db.commit()
        if not is_post_visible(self.db, customer_id, post_id):
            raise PostNotVisible
        return self.engagement_for(customer_id, [post_id])[post_id]

    def engagement_for(
        self, customer_id: UUID | None, post_ids: Sequence[UUID]
    ) -> dict[UUID, PostEngagement]:
        """Engagement for many posts in three queries, whatever their number.

        Callers must pass only post ids that already passed the R4 visibility predicate.
        """
        ids = list(post_ids)
        if not ids:
            return {}
        counts: dict[UUID, dict[str, int]] = {}
        for post_id, rtype, n in self.db.execute(
            select(ChannelPostReaction.post_id, ChannelPostReaction.reaction_type, func.count())
            .where(
                ChannelPostReaction.post_id.in_(ids),
                ChannelPostReaction.reaction_type.in_(POSITIVE_REACTIONS),
            )
            .group_by(ChannelPostReaction.post_id, ChannelPostReaction.reaction_type)
        ):
            counts.setdefault(post_id, {})[rtype] = n

        mine: dict[UUID, str] = {}
        if customer_id is not None:
            mine = dict(
                self.db.execute(
                    select(ChannelPostReaction.post_id, ChannelPostReaction.reaction_type).where(
                        ChannelPostReaction.post_id.in_(ids),
                        ChannelPostReaction.customer_user_id == customer_id,
                    )
                )
                .tuples()
                .all()
            )

        listed_and_active = {
            post_id: bool(listed) and status == TenantStatus.ACTIVE
            for post_id, listed, status in self.db.execute(
                select(TenantChannelPost.id, Tenant.is_publicly_listed, Tenant.status)
                .join(Tenant, Tenant.id == TenantChannelPost.tenant_id)
                .where(TenantChannelPost.id.in_(ids))
            )
        }

        return {
            post_id: PostEngagement(
                counts=EngagementCounts(**counts.get(post_id, {})),
                my_reaction=mine.get(post_id),
                share_url=build_share_url(
                    post_id, tenant_listed_and_active=listed_and_active.get(post_id, False)
                ),
            )
            for post_id in ids
        }
