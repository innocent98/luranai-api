"""Enterprise offers: an admin-created, per-tenant custom card plan priced by member count."""

from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDMixin


class EnterpriseOffer(Base, UUIDMixin, TimestampMixin):
    """One Enterprise price for one tenant: ``members`` x the per-member rate, in the tenant's
    currency, backed by a custom provider plan created when the offer was made.

    ``status``: ``open`` (payable until the TTL passes), ``paid`` (settled, never again) or
    ``void`` (replaced by a newer offer). Expiry is judged lazily from ``created_at``; there is no
    ``expired`` status. A tenant has at most one open offer (partial unique index).
    """

    __tablename__ = "enterprise_offers"
    __table_args__ = (
        Index("ix_enterprise_offers_tenant_status", "tenant_id", "status"),
        Index(
            "ux_enterprise_offers_one_open",
            "tenant_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    members: Mapped[int] = mapped_column(Integer, nullable=False)
    billing_cycle: Mapped[str] = mapped_column(String(20), nullable=False)
    # Minor units of `currency` for ONE period of `billing_cycle`. BigInteger although the offer
    # is capped at 2_000_000_000, because payment_transactions.amount is a 32-bit Integer.
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_plan_id: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="open", server_default="open"
    )  # open | paid | void
    created_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    paid_reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
