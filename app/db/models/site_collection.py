"""Site Builder collections: a form (or order sheet) on a site, and the entries visitors send to it.

Design: docs/superpowers/specs/2026-12-18-site-builder-design.md (section 4, D10/D11) and the renderer
contract luran-sites `docs/public-api.md` section 4.

* `site_collections` is the DEFINITION (the form's fields, success text, retention). It carries no
  visitor data and is what `bound.collections` serves to the renderer.
* `site_entries` is the visitor data, and all of it is customer PII, so the whole payload is
  `EncryptedJSON` and the owner's note is `EncryptedString` (the existing Fernet helpers). Only
  metadata that is not PII stays in the clear: status, source, timestamps and a keyed hash of the
  visitor's address (never the address itself).
* Both tables carry `tenant_id` (ON DELETE CASCADE) like every Site Builder table, so tenant scoping
  and the account purge are uniform.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.encryption import EncryptedJSON, EncryptedString
from app.db.base import Base, TimestampMixin, UUIDMixin
from app.db.models.site import _str_enum

FIELDS_JSON = JSONB().with_variant(JSON(), "sqlite")


class CollectionKind(str, enum.Enum):
    FORM = "form"  # an enquiry, quote or booking request
    ORDER = "order"  # an order sheet (also the shape WhatsApp orders are recorded in)


class CollectionStatus(str, enum.Enum):
    ACTIVE = "active"  # accepts entries
    ARCHIVED = "archived"  # no longer on the site; old entries stay readable until retention


class EntryStatus(str, enum.Enum):
    NEW = "new"
    READ = "read"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    SPAM = "spam"
    ARCHIVED = "archived"


class EntrySource(str, enum.Enum):
    FORM = "form"  # submitted through the public site
    WHATSAPP = "whatsapp"  # an order the owner recorded from a WhatsApp chat
    MANUAL = "manual"  # any other entry the owner typed in


class SiteCollection(Base, UUIDMixin, TimestampMixin):
    """One form on one site. `key` is the stable name the renderer posts to (unique per site)."""

    __tablename__ = "site_collections"
    __table_args__ = (
        UniqueConstraint("site_id", "key", name="uq_site_collections_site_key"),
        CheckConstraint(
            "retention_days >= 7 AND retention_days <= 3650", name="ck_site_coll_retention"
        ),
        Index("ix_site_collections_tenant_site", "tenant_id", "site_id"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), index=True, nullable=False
    )
    key: Mapped[str] = mapped_column(String(40), nullable=False)
    kind: Mapped[CollectionKind] = mapped_column(
        _str_enum(CollectionKind, "ck_site_collections_kind"),
        nullable=False,
        default=CollectionKind.FORM,
        server_default=CollectionKind.FORM.value,
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    submit_label: Mapped[str] = mapped_column(String(40), nullable=False, default="Send")
    success_message: Mapped[str] = mapped_column(
        String(240), nullable=False, default="Thanks, we got your message."
    )
    # The ordered field definitions (validated by `app.site_builder.collections.validate_fields`).
    fields: Mapped[list] = mapped_column(FIELDS_JSON, nullable=False)
    status: Mapped[CollectionStatus] = mapped_column(
        _str_enum(CollectionStatus, "ck_site_collections_status"),
        nullable=False,
        default=CollectionStatus.ACTIVE,
        server_default=CollectionStatus.ACTIVE.value,
    )
    # Entries older than this are deleted by the retention job (NDPA: keep personal data no longer
    # than needed). The owner can shorten it, never switch it off.
    retention_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=365, server_default="365"
    )


class SiteEntry(Base, UUIDMixin):
    """One submission. The payload is every field the visitor sent, encrypted as one JSON blob."""

    __tablename__ = "site_entries"
    __table_args__ = (
        Index("ix_site_entries_inbox", "tenant_id", "site_id", "status", "created_at"),
        Index("ix_site_entries_collection_created", "collection_id", "created_at"),
        Index("ix_site_entries_expires", "expires_at"),
        # One entry per (collection, idempotency key): a retried request lands on the same row.
        Index(
            "uq_site_entries_idempotency",
            "collection_id",
            "idempotency_hash",
            unique=True,
            postgresql_where=text("idempotency_hash IS NOT NULL"),
            sqlite_where=text("idempotency_hash IS NOT NULL"),
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), index=True, nullable=False
    )
    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("site_collections.id", ondelete="CASCADE"), nullable=False
    )
    payload: Mapped[dict] = mapped_column(EncryptedJSON, nullable=False)
    note: Mapped[str | None] = mapped_column(EncryptedString, nullable=True)
    status: Mapped[EntryStatus] = mapped_column(
        _str_enum(EntryStatus, "ck_site_entries_status"),
        nullable=False,
        default=EntryStatus.NEW,
        server_default=EntryStatus.NEW.value,
    )
    source: Mapped[EntrySource] = mapped_column(
        _str_enum(EntrySource, "ck_site_entries_source"),
        nullable=False,
        default=EntrySource.FORM,
        server_default=EntrySource.FORM.value,
    )
    page: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Keyed hash (HMAC) of the visitor's address: lets abuse be counted, cannot be reversed.
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    idempotency_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    spam_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    is_test: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    status_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
