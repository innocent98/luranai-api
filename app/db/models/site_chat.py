"""Chat-first Site Builder tables: threads, messages and the project brief (stream S4).

A project is the existing `sites` row; these hang off it. Tenant scoping is uniform with the other Site
Builder tables: every row carries `tenant_id` (ON DELETE CASCADE) and every query filters on it.

* `site_threads`: a conversation about one site. A site may have many; the AI's memory of the business
  (`site_briefs`) is per SITE, shared by all of them.
* `site_messages`: one user or assistant message. The text is customer content, so it is encrypted like
  chat messages elsewhere (`EncryptedString`). `version_id` is the version the message produced (an
  assistant message) or was made against (a user message); `job_id` links it to the job that ran;
  `error_code` marks an assistant message that reports a failed job.
* `site_chat_attachments`: a picture the owner attached to a chat message (a UI screenshot to rebuild,
  or their own photo to place). Private: the cleaned bytes live in this row (`data`, deferred), served only
  through the authenticated API, never on a public URL. `message_id` is NULL until the message is sent.
* `site_briefs`: the short AI-maintained summary the engine sends instead of replaying the transcript
  (stream S3 writes it, at most about 1,500 tokens).

Column types stay SQLite-valid (the suite builds every model on SQLite); Postgres-only DDL lives in
migration `sb27_site_chat`.
"""

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
)
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.core.encryption import EncryptedString
from app.db.base import Base, UUIDMixin
from app.db.models.site import OPTIONAL_JSON, _str_enum


def _now() -> datetime:
    # Python-side (not the database's now()): two rows written in one transaction must still order.
    return datetime.now(UTC)


class ChatRole(str, enum.Enum):
    USER = "user"
    ASSISTANT = "assistant"


class SiteThread(Base, UUIDMixin):
    __tablename__ = "site_threads"
    __table_args__ = (Index("ix_site_threads_site_created", "site_id", "created_at"),)

    site_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(80), nullable=False, default="New chat")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False
    )


class SiteMessage(Base, UUIDMixin):
    __tablename__ = "site_messages"
    __table_args__ = (
        Index("ix_site_messages_thread_created", "thread_id", "created_at"),
        Index("ix_site_messages_job", "job_id"),
    )

    thread_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("site_threads.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role: Mapped[ChatRole] = mapped_column(_str_enum(ChatRole, "ck_site_messages_role"))
    text: Mapped[str] = mapped_column(EncryptedString, nullable=False)
    # The section the customer had clicked in the preview: {"page": "/", "id": "hero"}.
    selected: Mapped[dict | None] = mapped_column(OPTIONAL_JSON, nullable=True)
    version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("site_versions.id", ondelete="SET NULL"), nullable=True
    )
    # SET NULL: the ledger row can outlive nothing the chat needs, and the history must survive it.
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("site_generation_jobs.id", ondelete="SET NULL"), nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False
    )


class SiteChatAttachment(Base, UUIDMixin):
    __tablename__ = "site_chat_attachments"
    __table_args__ = (
        Index("ix_site_chat_attachments_tenant", "tenant_id", "created_at"),
        Index("ix_site_chat_attachments_message", "message_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Set when the message is sent (a first prompt has no project yet when the picture is uploaded).
    site_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), nullable=True
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("site_messages.id", ondelete="SET NULL"), nullable=True
    )
    content_type: Mapped[str] = mapped_column(String(20), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    # The cleaned copy (re-encoded, metadata removed, longest edge capped). Deferred: lists never load it.
    data: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False
    )


class SiteBrief(Base):
    __tablename__ = "site_briefs"

    site_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), primary_key=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    text: Mapped[str] = mapped_column(EncryptedString, nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now, nullable=False
    )


__all__ = ["ChatRole", "SiteBrief", "SiteChatAttachment", "SiteMessage", "SiteThread"]
