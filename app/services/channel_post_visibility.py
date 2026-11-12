"""The one rule for which channel posts a customer may see.

Shared by the Explore posts column and (later) the post-detail gate so the two can never
disagree: a published post, of an active tenant, that is either publicly listed or followed
by this customer.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.db.models.customer_engagement import (
    ChannelPostStatus,
    CustomerBusinessFollow,
    TenantChannelPost,
)
from app.db.models.tenant import Tenant, TenantStatus


def visible_posts_select(customer_id: UUID, *columns) -> Select:
    """SELECT `columns` over the posts this customer may see.

    `CustomerBusinessFollow.id` is joined for this customer only, so callers can select
    `CustomerBusinessFollow.id.is_not(None)` as an is_following flag.
    """
    return (
        select(*columns)
        .select_from(TenantChannelPost)
        .join(Tenant, Tenant.id == TenantChannelPost.tenant_id)
        .outerjoin(
            CustomerBusinessFollow,
            (CustomerBusinessFollow.tenant_id == TenantChannelPost.tenant_id)
            & (CustomerBusinessFollow.customer_user_id == customer_id),
        )
        .where(
            TenantChannelPost.status == ChannelPostStatus.PUBLISHED,
            TenantChannelPost.published_at.is_not(None),
            Tenant.status == TenantStatus.ACTIVE,
            (Tenant.is_publicly_listed.is_(True)) | (CustomerBusinessFollow.id.is_not(None)),
        )
    )


def is_post_visible(db: Session, customer_id: UUID, post_id: UUID) -> bool:
    stmt = visible_posts_select(customer_id, TenantChannelPost.id).where(
        TenantChannelPost.id == post_id
    )
    return db.execute(stmt.limit(1)).first() is not None
