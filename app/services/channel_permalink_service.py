"""Public permalink lookup: a channel post is shareable only while it is live and listed."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.customer_engagement import ChannelPostStatus, TenantChannelPost
from app.db.models.tenant import Tenant, TenantStatus
from app.schemas.channel_engagement import PublicChannelPost
from app.services.channel_reaction_service import ChannelReactionService


class ChannelPermalinkService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, post_id: UUID) -> PublicChannelPost | None:
        """None for every miss (unknown, not published, no timestamp, tenant unlisted or inactive)."""
        row = self.db.execute(
            select(TenantChannelPost, Tenant)
            .join(Tenant, Tenant.id == TenantChannelPost.tenant_id)
            .where(
                TenantChannelPost.id == post_id,
                TenantChannelPost.status == ChannelPostStatus.PUBLISHED,
                TenantChannelPost.published_at.is_not(None),
                Tenant.is_publicly_listed.is_(True),
                Tenant.status == TenantStatus.ACTIVE,
            )
        ).first()
        if row is None:
            return None
        post, tenant = row
        counts = ChannelReactionService(self.db).engagement_for(None, [post_id])[post_id].counts
        return PublicChannelPost(
            id=post.id,
            title=post.title,
            excerpt=post.excerpt,
            cover_image_url=post.cover_image_url,
            business_name=tenant.display_name,
            business_slug=tenant.public_slug,
            business_logo_url=tenant.widget_logo_url,
            published_at=post.published_at,
            counts=counts,
        )
