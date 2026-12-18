"""Payment transaction database models."""

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.core.encryption import EncryptedString
from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.tenant import Tenant

PAYSTACK_DATA_ALLOWED_KEYS = frozenset(
    {
        "id",  # Paystack's transaction id: what support quotes to Paystack in a dispute
        "gateway_response",  # the issuer/gateway outcome text ("Successful", "Declined"): support
        "reference",
        "amount",
        "currency",
        "status",
        "plan_code",
        "paid_at",
        "channel",
        "transaction_date",
    }
)


def strip_paystack_data(data: dict) -> dict:
    """Strip Paystack response to only allowed fields."""
    return {k: v for k, v in data.items() if k in PAYSTACK_DATA_ALLOWED_KEYS}


# Internal bookkeeping the billing code keeps on a row (never provider data, never PII). The
# column is a closed whitelist: ``validate_billing_meta`` rejects any other key, so a provider
# payload can never be parked there by mistake. One line per key: who writes it, who reads it.
BILLING_META_KEYS = frozenset(
    {
        # Enterprise checkout (billing/enterprise.py): the offer this pending row pays for.
        "offer_id",
        "provider_plan_id",
        # USD mid-period upgrade credit (billing/upgrade_credit.py): the amount and the
        # subscription it was computed from, re-checked when the customer pays.
        "upgrade_credit_minor",
        "credit_period_start",
        "credit_old_subscription_id",
        "credit_created_at",
        # Late old-plan Flutterwave renewal (billing/flutterwave_webhooks.py): a record of a
        # payment that must never count as the tenant's latest one.
        "out_of_order",
    }
)


def validate_billing_meta(meta: dict | None) -> dict | None:
    """Return ``meta`` if every key is whitelisted, else raise ``ValueError`` (names keys only)."""
    if meta is None:
        return None
    if not isinstance(meta, dict):
        raise ValueError("billing_meta must be a dict")
    unknown = sorted(str(k) for k in meta if k not in BILLING_META_KEYS)
    if unknown:
        raise ValueError(f"billing_meta rejects unknown keys: {', '.join(unknown)}")
    return meta


class PaymentTransaction(Base):
    """Payment transaction records."""

    __tablename__ = "payment_transactions"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        index=True,
    )

    __table_args__ = (
        Index(
            "ux_payment_transactions_provider_txn",
            "provider",
            "provider_transaction_id",
            unique=True,
        ),
    )

    # Tenant relationship
    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Transaction details
    reference: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
        index=True,
        comment="Paystack transaction reference",
    )
    amount: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        comment="Amount in kobo (₦1 = 100 kobo)",
    )
    currency: Mapped[str] = mapped_column(
        String(3),
        default="NGN",
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(50),
        default="pending",
        nullable=False,
        index=True,
        comment="Transaction status: pending, success, failed, abandoned",
    )

    # Payment provider (dual-currency billing)
    provider: Mapped[str] = mapped_column(
        String(20),
        default="paystack",
        server_default="paystack",
        nullable=False,
        comment="paystack or flutterwave",
    )
    provider_transaction_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        comment="Provider-side transaction id (idempotency key with provider)",
    )

    # Subscription details
    tier: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        comment="Subscription tier: lite, professional, enterprise",
    )
    billing_cycle: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        comment="Billing cycle: monthly, annual",
    )

    # Customer details
    customer_email: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )
    customer_code: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        comment="Paystack customer code",
    )

    # Payment details
    channel: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        comment="Payment channel: card, bank, ussd, etc.",
    )
    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="When payment was completed",
    )

    # Subscription tracking
    subscription_code: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        index=True,
        comment="Paystack subscription code (for recurring)",
    )
    authorization_code: Mapped[str | None] = mapped_column(
        EncryptedString,
        nullable=True,
        comment="Paystack authorization code (for recurring) — encrypted at rest",
    )

    # Provider payload and billing bookkeeping
    paystack_data: Mapped[dict | None] = mapped_column(
        JSON(none_as_null=True),
        nullable=True,
        comment=(
            "DEPRECATED. Holds only a mirror of billing_meta (non-PII flags) for rollback "
            "compatibility; never a provider payload. Old payloads are cleared by "
            "scripts/migrate_paystack_data.py; the column is dropped in a later release."
        ),
    )
    paystack_data_encrypted: Mapped[str | None] = mapped_column(
        EncryptedString,
        nullable=True,
        comment="Stripped (PAYSTACK_DATA_ALLOWED_KEYS) provider payload, encrypted at rest",
    )
    billing_meta: Mapped[dict | None] = mapped_column(
        JSON(none_as_null=True),
        nullable=True,
        comment="Internal billing bookkeeping, keys limited to BILLING_META_KEYS (no PII)",
    )
    card_fingerprint_hash: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
        comment="Keyed HMAC-SHA256 of the card signature, for same-card fraud checks",
    )

    # Error tracking
    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="Error message if transaction failed",
    )

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(datetime.now().astimezone().tzinfo),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(datetime.now().astimezone().tzinfo),
        onupdate=lambda: datetime.now(datetime.now().astimezone().tzinfo),
        nullable=False,
    )

    # Relationships
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="payment_transactions")

    @validates("billing_meta")
    def _validate_billing_meta(self, _key: str, value: dict | None) -> dict | None:
        checked = validate_billing_meta(value)
        # Expand/contract (removed by pay02 together with the column): the same non-PII flags are
        # mirrored into the legacy ``paystack_data`` so an older api/worker container, or a
        # rolled-back release, still finds them. Only whitelisted keys ever get here.
        self.paystack_data = dict(checked) if checked else None
        return checked


# Add to Tenant model's relationships
# This should be added to app/db/models/tenant.py:
# payment_transactions: Mapped[list["PaymentTransaction"]] = relationship(
#     "PaymentTransaction", back_populates="tenant", cascade="all, delete-orphan"
# )
