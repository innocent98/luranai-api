"""Site Builder commerce: a tenant's own Paystack keys, their delivery choices and discount codes, and
the orders placed on their sites.

Money goes straight to the tenant's Paystack account (their keys, their disputes); Luran never holds
funds. See docs/sop/site-payments.md.

* `site_payment_settings` holds the keys. The secret key is `EncryptedString` and is only ever
  decrypted inside `app.site_builder.payments` for the two Paystack calls (initialise, verify) and
  the webhook signature check. It is never returned by an API, logged or sent to a browser.
* `site_orders` is the order: a server-priced snapshot of the cart. `amount_minor` is an integer in
  the currency's minor unit (kobo for NGN); there is no float anywhere on the money path. The buyer's
  details are customer PII, so they are `EncryptedJSON`; `items` carries only catalogue facts.
* `site_shop_settings` holds the delivery zones and the pickup switch; `site_discount_codes` the
  owner's codes. `used_count` only moves when an order is paid (`orders.verify_order`).
* A paid order has a `stage` the owner moves forward. `site_order_emails` is the queue of emails about
  it (no address in it: the recipient is read when it is sent) and `site_order_links` the hashes of the
  private tracking links sent to the buyer (never a token).
* Buyer sign-in: `site_accounts` (one per site and address), `site_login_links` (the emailed links: a
  send queue and the ledger of the send limits) and `site_sessions`. A buyer's address is stored
  encrypted beside a keyed hash (`buyer_keys`); of a link or session token only the SHA-256 is kept.
* Every table carries `tenant_id` (ON DELETE CASCADE) like every Site Builder table.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    CHAR,
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SQLEnum,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    false as sa_false,
    func,
    text,
    true as sa_true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.encryption import EncryptedJSON, EncryptedString
from app.db.base import Base, UUIDMixin
from app.db.models.site import _str_enum

ITEMS_JSON = JSONB().with_variant(JSON(), "sqlite")


class PaymentMode(str, enum.Enum):
    TEST = "test"
    LIVE = "live"


class OrderStatus(str, enum.Enum):
    PENDING = "pending"  # created, not (yet) confirmed paid by a server-side verify
    PAID = "paid"  # verify said success AND amount and currency equal the stored total
    FAILED = (
        "failed"  # Paystack said failed or reversed (a later successful verify can still flip it)
    )
    EXPIRED = "expired"  # still pending after 24 hours (a late successful verify can still flip it)
    MISMATCH = "mismatch"  # Paystack took money but amount or currency differ from our total


# `status_note`s of a FAILED order that Paystack never started: the buyer got no payment link, so it can
# never be paid. Any other order that is not paid or mismatched still can be.
NEVER_STARTED_NOTES = ("init_failed", "key_rejected")


class DiscountKind(str, enum.Enum):
    PERCENT = "percent"  # `value` is 1 to 90
    FIXED = "fixed"  # `value` is an amount in minor units


class OrderStage(str, enum.Enum):
    """Where a paid order is, in order; `cancelled` ends it from any earlier stage."""

    RECEIVED = "received"  # set by the paid step
    PACKED = "packed"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class EmailKind(str, enum.Enum):
    PAID_BUYER = "paid_buyer"
    PAID_OWNER = "paid_owner"
    PACKED = "packed"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class EmailStatus(str, enum.Enum):
    QUEUED = "queued"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"


class SiteShopSettings(Base):
    """One row per tenant: how the tenant's sites get orders to buyers."""

    __tablename__ = "site_shop_settings"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    # [{id, name, fee_minor}]; `id` is made by the server and survives edits.
    delivery_zones: Mapped[list] = mapped_column(ITEMS_JSON, nullable=False, default=list)
    # what the zone fees are in: the catalogue currency when they were saved
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    pickup_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_false()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SiteDiscountCode(Base):
    """A code the owner hands out. Never deleted (orders point at it); it is switched off instead."""

    __tablename__ = "site_discount_codes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_site_discount_codes_tenant_code"),
        CheckConstraint("value > 0", name="ck_site_discount_codes_value_positive"),
        CheckConstraint("kind <> 'percent' OR value <= 90", name="ck_site_discount_codes_percent"),
        CheckConstraint("max_uses BETWEEN 1 AND 100000", name="ck_site_discount_codes_max_uses"),
        CheckConstraint("used_count >= 0", name="ck_site_discount_codes_used_count"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(24), nullable=False)  # stored upper-case
    kind: Mapped[DiscountKind] = mapped_column(
        _str_enum(DiscountKind, "ck_site_discount_codes_kind"), nullable=False
    )
    value: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # the catalogue currency when the code was made; it only matters to a fixed amount
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False)
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=sa_true()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SitePaymentSettings(Base):
    """One row per tenant: the keys the tenant's sites take payments with."""

    __tablename__ = "site_payment_settings"
    __table_args__ = (
        CheckConstraint("provider = 'paystack'", name="ck_site_payment_settings_provider"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    provider: Mapped[str] = mapped_column(
        String(20), nullable=False, default="paystack", server_default="paystack"
    )
    public_key: Mapped[str] = mapped_column(String(200), nullable=False)
    secret_key: Mapped[str] = mapped_column(EncryptedString, nullable=False)
    mode: Mapped[PaymentMode] = mapped_column(
        _str_enum(PaymentMode, "ck_site_payment_settings_mode")
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SiteOrder(Base, UUIDMixin):
    """One checkout. Priced on the server from the catalogue; `status` only moves on a verify."""

    __tablename__ = "site_orders"
    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_site_orders_amount_positive"),
        CheckConstraint("discount_minor >= 0", name="ck_site_orders_discount_not_negative"),
        CheckConstraint("delivery_fee_minor >= 0", name="ck_site_orders_delivery_not_negative"),
        # the orders still holding a use of a code
        Index("ix_site_orders_code_holds", "discount_code_id", "status", "created_at"),
        Index("ix_site_orders_inbox", "tenant_id", "site_id", "status", "created_at"),
        Index("ix_site_orders_status_created", "status", "created_at"),
        Index("ix_site_orders_visitor", "site_id", "visitor_hash", "created_at"),
        Index("ix_site_orders_due", "status", "next_check_at"),
        Index("ix_site_orders_idem", "site_id", "idempotency_hash"),
        Index("ix_site_orders_buyer_email", "site_id", "buyer_email_hash", "created_at"),
        Index("ix_site_orders_unhashed", "id", postgresql_where=text("buyer_email_hash IS NULL")),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True, nullable=False
    )
    site_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # The Paystack reference. Unguessable (128 random bits): the buyer's return page is keyed by it.
    reference: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[OrderStatus] = mapped_column(
        _str_enum(OrderStatus, "ck_site_orders_status"),
        nullable=False,
        default=OrderStatus.PENDING,
        server_default=OrderStatus.PENDING.value,
    )
    # test or live, copied from the tenant's settings when the order was made (so a test order stays
    # recognisable after the owner swaps keys).
    mode: Mapped[PaymentMode] = mapped_column(_str_enum(PaymentMode, "ck_site_orders_mode"))
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    # What the buyer is charged: items - discount_minor + delivery_fee_minor.
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discount_code_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey(
            "site_discount_codes.id", ondelete="SET NULL", name="fk_site_orders_discount_code"
        ),
        nullable=True,
    )
    # The code and the delivery choice as they were when the order was made.
    discount_code: Mapped[str | None] = mapped_column(String(24), nullable=True)
    discount_minor: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    # The zone id or "pickup" the buyer chose (never shown): an idempotent retry is compared with it.
    delivery_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    delivery_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    delivery_fee_minor: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    buyer: Mapped[dict] = mapped_column(EncryptedJSON, nullable=False)
    # `buyer_keys.order_hash` of the buyer's address: how a signed-in buyer's orders are found. Null =
    # not hashed yet (the fill job does it), "" = the order has no address.
    buyer_email_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # [{offering_id, name, qty, unit_amount_minor, line_amount_minor}] as priced when the order was made.
    # A line bought by a combination of options also has `variant_id`, and its name carries the values.
    items: Mapped[list] = mapped_column(ITEMS_JSON, nullable=False)
    # Why a non-paid terminal state was reached: amount_mismatch, currency_mismatch, init_failed, ...
    status_note: Mapped[str | None] = mapped_column(String(40), nullable=True)
    verify_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Keyed hash of the buyer's address (never the address): caps how many unpaid orders one visitor can
    # leave open, so one abuser cannot fill a shop-wide quota and lock real buyers out.
    visitor_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # sha256 of the buyer's `Idempotency-Key` header (never the key): the same key from the same visitor
    # on the same site within 24 h gets this order's `authorization_url` back instead of a second order.
    idempotency_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    authorization_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When the poller may look again (1, 2, 5, 15, 30 min, then hourly; null = never looked, due now).
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The last look ended in an error (Paystack down, bad answer): an outage must never expire an order.
    check_failed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_false()
    )
    # Fingerprint of the secret key the order was started with (never the key): if the tenant swaps
    # keys, the order cannot be checked with the new ones and is flagged `key_changed`, not expired.
    key_fingerprint: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Null until paid. A paid order with no stage (marked paid by a container older than this column)
    # reads as `received`.
    stage: Mapped[OrderStage | None] = mapped_column(
        SQLEnum(
            OrderStage,
            name="ck_site_orders_stage",
            native_enum=False,
            create_constraint=True,
            length=10,
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=True,
    )
    stage_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Set by the paid step when a line asked for more than was in stock by then: the money was taken,
    # so the owner is told and refunds what cannot be sent.
    oversold: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_false()
    )


class SiteOrderEmail(Base):
    """One email about one order, sent by the cron in `app.workers.site_order_emails`. It holds no
    address, name or token: everything personal is read from the order when it is sent."""

    __tablename__ = "site_order_emails"
    __table_args__ = (
        UniqueConstraint("order_id", "kind", name="uq_site_order_emails_order_kind"),
        Index("ix_site_order_emails_due", "status", "next_attempt_at"),
        Index("ix_site_order_emails_site_claimed", "site_id", "claimed_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    # No foreign key to `sites` on purpose: it would lock the site row from inside the paid step, the
    # other way round from a site delete (site, then orders), and could deadlock with it.
    site_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("site_orders.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[EmailKind] = mapped_column(
        _str_enum(EmailKind, "ck_site_order_emails_kind"), nullable=False
    )
    status: Mapped[EmailStatus] = mapped_column(
        _str_enum(EmailStatus, "ck_site_order_emails_status"),
        nullable=False,
        default=EmailStatus.QUEUED,
        server_default=EmailStatus.QUEUED.value,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # When a run last took it to send: the daily limit per site counts these.
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SiteOrderLink(Base):
    """A private tracking link: the SHA-256 of its token, never the token."""

    __tablename__ = "site_order_links"

    token_sha256: Mapped[str] = mapped_column(CHAR(64), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("site_orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SiteAccount(Base):
    """A buyer's account on ONE site, made when an emailed link is confirmed (never when one is asked
    for). Name, phone and addresses are only what the signed-in buyer saved: never filled from orders.
    """

    __tablename__ = "site_accounts"
    __table_args__ = (
        UniqueConstraint("site_id", "email_hash", name="uq_site_accounts_site_email"),
        Index("ix_site_accounts_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    # No foreign key to `sites` on any sign-in table, as for the order emails: inserting would lock the
    # site row from inside a transaction that also locks other rows. A site delete removes these itself.
    site_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    email: Mapped[str] = mapped_column(EncryptedString, nullable=False)
    email_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    name: Mapped[str | None] = mapped_column(EncryptedString, nullable=True)
    phone: Mapped[str | None] = mapped_column(EncryptedString, nullable=True)
    addresses: Mapped[list | None] = mapped_column(EncryptedJSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_sign_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SiteLoginLink(Base):
    """One request for a sign-in link. It is the send queue (`app.workers.site_sign_in_emails`) and,
    for 7 days, the ledger the send limits count. The address is dropped once the link is used or
    expired."""

    __tablename__ = "site_login_links"
    __table_args__ = (
        UniqueConstraint("token_sha256", name="uq_site_login_links_token"),
        Index("ix_site_login_links_mailbox", "mailbox_hash", "created_at"),
        Index("ix_site_login_links_site", "site_id", "created_at"),
        Index("ix_site_login_links_ip", "ip_hash", "created_at"),
        Index("ix_site_login_links_status", "status", "created_at"),
        Index("ix_site_login_links_created", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    site_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    email: Mapped[str | None] = mapped_column(EncryptedString, nullable=True)
    email_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)  # this address on this site
    mailbox_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)  # this address anywhere
    ip_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    # Did the address have an account or a paid order on the site when it asked? Only the site and
    # platform caps look at it.
    known: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_false()
    )
    # A limit turned the request away: nothing is sent and no address is kept. The row still counts
    # toward the asking visitor's own limits (so 429 says nothing about the address), never toward
    # the mailbox, site or platform caps.
    refused: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_false()
    )
    # Set by the sender just before the email goes out.
    token_sha256: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    status: Mapped[EmailStatus] = mapped_column(
        _str_enum(EmailStatus, "ck_site_login_links_status"),
        nullable=False,
        default=EmailStatus.QUEUED,
        server_default=EmailStatus.QUEUED.value,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SiteSession(Base):
    """A signed-in browser: the SHA-256 of its token, never the token."""

    __tablename__ = "site_sessions"
    __table_args__ = (
        Index("ix_site_sessions_account", "account_id"),
        Index("ix_site_sessions_site", "site_id"),
    )

    token_sha256: Mapped[str] = mapped_column(CHAR(64), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    site_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("site_accounts.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
