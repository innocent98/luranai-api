"""Explore feed events (impressions, taps, and similar signals) used for ranking and analytics."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, SmallInteger, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDMixin


class ExploreEvent(Base, UUIDMixin):
    """One Explore interaction by a customer.

    ``tenant_id`` and ``post_id`` are NULL for page-level events. ``occurred_hour`` is the event
    time truncated to the hour; with the partial unique index it makes an impression idempotent
    per (customer, subject, surface, hour) while taps stay unrestricted.
    """

    __tablename__ = "explore_events"
    __table_args__ = (
        Index("ix_explore_events_customer_created", "customer_user_id", text("created_at DESC")),
        Index("ix_explore_events_tenant_created", "tenant_id", "created_at"),
        Index(
            "ix_explore_events_post_type",
            "post_id",
            "event_type",
            postgresql_where=text("post_id IS NOT NULL"),
            sqlite_where=text("post_id IS NOT NULL"),
        ),
        Index("ix_explore_events_created_at", "created_at"),
        Index(
            "uq_explore_events_impression_hour",
            "customer_user_id",
            "subject_type",
            "subject_id",
            "surface",
            "occurred_hour",
            unique=True,
            postgresql_where=text("event_type = 'impression'"),
            sqlite_where=text("event_type = 'impression'"),
        ),
    )

    customer_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customer_users.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True
    )
    post_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tenant_channel_posts.id", ondelete="CASCADE"), nullable=True
    )
    subject_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    subject_type: Mapped[str] = mapped_column(String(16), nullable=False)
    surface: Mapped[str] = mapped_column(String(24), nullable=False)
    position: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    method: Mapped[str | None] = mapped_column(String(8), nullable=True)
    ranking_variant: Mapped[str] = mapped_column(String(16), nullable=False)
    occurred_hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
