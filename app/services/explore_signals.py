"""Loads the per-customer and per-window signals the Explore ranking reads.

Every query is bound to one customer or to the 7-day popularity window; none is unbounded.
"""

from __future__ import annotations

import time
from collections import defaultdict
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, union
from sqlalchemy.orm import Session

from app.db.models.conversation import ConversationSession
from app.db.models.customer_engagement import (
    ChannelPostStatus,
    CustomerBusinessFollow,
    TenantChannelPost,
)
from app.db.models.customer_user import CustomerUser
from app.db.models.explore import ChannelPostReaction
from app.db.models.review import SessionRating
from app.db.models.tenant import Tenant
from app.schemas.channel_engagement import POSITIVE_REACTIONS
from app.services import explore_ranking_weights as w
from app.services.explore_ranking import CustomerPlace, CustomerSignals, as_aware


def load_customer_signals(db: Session, customer_id: UUID, *, now: datetime) -> CustomerSignals:
    """Build the signals for one customer: place, follows, chats, ratings, affinity categories."""
    now = as_aware(now)

    # Narrow columns only: full_name and email are EncryptedString and are not needed here.
    row = db.execute(
        select(
            CustomerUser.location_country_code,
            CustomerUser.location_region_slug,
            CustomerUser.location_city_slug,
            CustomerUser.explore_location_choice,
            CustomerUser.explore_personalisation_enabled,
        ).where(CustomerUser.id == customer_id)
    ).one_or_none()

    place: CustomerPlace | None = None
    personalised = True
    if row is not None:
        personalised = bool(row.explore_personalisation_enabled)
        if row.location_country_code and row.explore_location_choice != "anywhere":
            place = CustomerPlace(
                country_code=row.location_country_code,
                region_slug=row.location_region_slug,
                city_slug=row.location_city_slug,
            )

    followed = frozenset(
        db.execute(
            select(CustomerBusinessFollow.tenant_id).where(
                CustomerBusinessFollow.customer_user_id == customer_id
            )
        )
        .scalars()
        .all()
    )

    affinity_since = now - timedelta(days=w.AFFINITY_CHAT_WINDOW_DAYS)
    recent_since = now - timedelta(days=w.CHATTED_WINDOW_DAYS)
    chat_rows = db.execute(
        select(
            ConversationSession.tenant_id,
            func.max(ConversationSession.last_message_at),
        )
        .where(
            ConversationSession.customer_user_id == customer_id,
            ConversationSession.last_message_at >= affinity_since,
        )
        .group_by(ConversationSession.tenant_id)
    ).all()
    chatted_affinity = frozenset(tid for tid, _ in chat_rows)
    chatted_recent = frozenset(tid for tid, last in chat_rows if as_aware(last) >= recent_since)

    rating_since = now - timedelta(days=w.EXPERIENCE_WINDOW_DAYS)
    experience_mean = {
        tid: float(mean)
        for tid, mean in db.execute(
            select(ConversationSession.tenant_id, func.avg(SessionRating.score))
            .join(ConversationSession, ConversationSession.id == SessionRating.session_id)
            .where(
                ConversationSession.customer_user_id == customer_id,
                # Semi-join on the customer's own sessions so the plan can start from them
                # (ix_conversation_sessions_customer_user_id) instead of scanning the ratings.
                SessionRating.session_id.in_(
                    select(ConversationSession.id).where(
                        ConversationSession.customer_user_id == customer_id
                    )
                ),
                SessionRating.created_at >= rating_since,
            )
            .group_by(ConversationSession.tenant_id)
        ).all()
        if mean is not None
    }

    # Reaction affinity (R10, R13) only when personalised. The reaction rows are indexed by
    # (customer_user_id, updated_at) and bounded by the 90-day window.
    reacted_positive: frozenset[UUID] = frozenset()
    if personalised:
        reaction_since = now - timedelta(days=w.AFFINITY_REACTION_WINDOW_DAYS)
        reacted_positive = frozenset(
            db.execute(
                select(ChannelPostReaction.tenant_id)
                .where(
                    ChannelPostReaction.customer_user_id == customer_id,
                    ChannelPostReaction.reaction_type.in_(POSITIVE_REACTIONS),
                    ChannelPostReaction.updated_at >= reaction_since,
                )
                .distinct()
            )
            .scalars()
            .all()
        )

    affinity_ids = followed | chatted_affinity | reacted_positive
    affinity_category: dict[UUID, str | None] = {}
    if affinity_ids:
        affinity_category = {
            row.id: row.category
            for row in db.execute(
                select(Tenant.id, Tenant.category).where(Tenant.id.in_(affinity_ids))
            )
        }

    return CustomerSignals(
        customer_id=customer_id,
        place=place,
        personalised=personalised,
        followed=followed,
        chatted_recent=chatted_recent,
        chatted_affinity=chatted_affinity,
        experience_mean=experience_mean,
        reacted_positive=reacted_positive,
        affinity_category=affinity_category,
    )


# Process-local cache of the popularity map (R28), keyed on a monotonic clock. It is only used
# when the caller passes cache=True (production clock); tests that inject `now` bypass it.
POPULARITY_CACHE_TTL_SECONDS = 60.0
_POPULARITY_CACHE: tuple[float, dict[UUID, int]] | None = None


def reset_popularity_cache() -> None:
    """Drop the cached popularity map and post-quality inputs (tests and admin tooling)."""
    global _POPULARITY_CACHE, _QUALITY_CACHE
    _POPULARITY_CACHE = None
    _QUALITY_CACHE = None


def load_popularity(db: Session, now: datetime, *, cache: bool = False) -> dict[UUID, int]:
    """Distinct authenticated customers per tenant over the popularity window.

    A person who followed and chatted the same tenant counts once. Anonymous visitor sessions
    (customer_user_id IS NULL) never count. With cache=True the result is reused for 60 seconds
    per process.
    """
    global _POPULARITY_CACHE
    if cache:
        cached = _POPULARITY_CACHE
        if cached is not None and time.monotonic() - cached[0] < POPULARITY_CACHE_TTL_SECONDS:
            return cached[1]
    result = _query_popularity(db, now)
    if cache:
        _POPULARITY_CACHE = (time.monotonic(), result)
    return result


def _query_popularity(db: Session, now: datetime) -> dict[UUID, int]:
    since = as_aware(now) - timedelta(days=w.POPULARITY_WINDOW_DAYS)
    follows = select(
        CustomerBusinessFollow.tenant_id.label("tenant_id"),
        CustomerBusinessFollow.customer_user_id.label("person"),
    ).where(CustomerBusinessFollow.created_at >= since)
    chats = select(
        ConversationSession.tenant_id.label("tenant_id"),
        ConversationSession.customer_user_id.label("person"),
    ).where(
        ConversationSession.created_at >= since,
        ConversationSession.customer_user_id.is_not(None),
    )
    reactions = select(
        ChannelPostReaction.tenant_id.label("tenant_id"),
        ChannelPostReaction.customer_user_id.label("person"),
    ).where(
        ChannelPostReaction.updated_at >= since,
        ChannelPostReaction.reaction_type.in_(POSITIVE_REACTIONS),
    )
    # UNION (not UNION ALL): one person counts once per tenant across all three arms.
    people = union(follows, chats, reactions).subquery("people")
    counts: dict[UUID, int] = defaultdict(int)
    for tenant_id, n in db.execute(
        select(people.c.tenant_id, func.count(people.c.person)).group_by(people.c.tenant_id)
    ).all():
        counts[tenant_id] = int(n)
    return dict(counts)


def load_downvoted_post_ids(db: Session, customer_id: UUID) -> frozenset[UUID]:
    """Posts this customer downvoted. Never gated by the Personalise switch (R10).

    Indexed by (customer_user_id, updated_at) and bounded by the customer. The feed excludes
    these in SQL (NOT EXISTS) rather than through this set; it is for callers that need the ids.
    """
    return frozenset(
        db.execute(
            select(ChannelPostReaction.post_id).where(
                ChannelPostReaction.customer_user_id == customer_id,
                ChannelPostReaction.reaction_type == "downvote",
            )
        )
        .scalars()
        .all()
    )


_QUALITY_CACHE: tuple[float, dict[UUID, tuple[int, int]]] | None = None


def load_post_quality_inputs(
    db: Session, *, published_since: datetime, cache: bool = False
) -> dict[UUID, tuple[int, int]]:
    """{post_id: (positive reactions, follower count of its tenant)} for recent published posts.

    Two grouped queries bounded by the post window (not by a growing IN list of candidate ids):
    positives are grouped per post over posts published since `published_since`, then follower
    counts are read only for the tenants that have any positives (quality is 0 without them).
    Customer-independent: the same numbers serve every customer. A superset of the visible
    candidates is fine, because lookups are by post id.
    """
    rows = db.execute(
        select(ChannelPostReaction.post_id, ChannelPostReaction.tenant_id, func.count())
        .join(TenantChannelPost, TenantChannelPost.id == ChannelPostReaction.post_id)
        .where(
            TenantChannelPost.status == ChannelPostStatus.PUBLISHED,
            TenantChannelPost.published_at >= published_since,
            ChannelPostReaction.reaction_type.in_(POSITIVE_REACTIONS),
        )
        .group_by(ChannelPostReaction.post_id, ChannelPostReaction.tenant_id)
    ).all()
    if not rows:
        return {}
    tenant_ids = sorted({tid for _, tid, _ in rows}, key=str)
    followers: dict[UUID, int] = {}
    for i in range(0, len(tenant_ids), _CHUNK):
        for tid, n in db.execute(
            select(CustomerBusinessFollow.tenant_id, func.count())
            .where(CustomerBusinessFollow.tenant_id.in_(tenant_ids[i : i + _CHUNK]))
            .group_by(CustomerBusinessFollow.tenant_id)
        ):
            followers[tid] = int(n)
    return {pid: (int(n), followers.get(tid, 0)) for pid, tid, n in rows}


_CHUNK = 5000

__all__ = [
    "load_customer_signals",
    "load_downvoted_post_ids",
    "load_popularity",
    "load_post_quality_inputs",
    "reset_popularity_cache",
]
