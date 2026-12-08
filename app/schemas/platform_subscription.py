"""Schemas for platform admin subscription management."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.services.billing.money import Currency, normalize_currency

# 3-500 chars after trimming: a whitespace-only note is not a reason.
_Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


# Request Schemas
class TenantSubscriptionOverrideRequest(BaseModel):
    """Request to manually override a tenant's subscription by platform admin."""

    tier: Literal["free", "trial", "lite", "growth", "professional", "enterprise"] = Field(
        ..., description="New subscription tier to assign"
    )
    billing_cycle: Literal["monthly", "annual"] | None = Field(
        None, description="Billing cycle (null for trial tier)"
    )
    reason: str = Field(
        ...,
        min_length=10,
        max_length=500,
        description="Reason for manual override (required for audit trail)",
    )
    apply_tier_capabilities: bool = Field(
        default=True,
        description="Reset capabilities to tier defaults (false preserves manual overrides)",
    )


class TrialExtensionRequest(BaseModel):
    """Request to extend a trial period."""

    days: int = Field(..., ge=1, le=90, description="Number of days to extend trial period (1-90)")
    reason: str = Field(
        ...,
        min_length=10,
        max_length=500,
        description="Reason for trial extension (required for audit trail)",
    )


class BillingCurrencyOverrideRequest(BaseModel):
    """Platform admin sets a tenant's billing currency (a lock, spec §13)."""

    currency: Currency = Field(..., description="NGN or USD")
    reason: _Note = Field(..., description="Why the currency is being changed (audit trail)")

    @field_validator("currency", mode="before")
    @classmethod
    def _normalize_currency(cls, value: object) -> object:
        return normalize_currency(value) or value


class EnterpriseOfferRequest(BaseModel):
    """Platform admin creates an Enterprise offer for a tenant.

    The amount is computed on the server from `members`, `billing_cycle` and the tenant's own
    billing currency; the request carries no amount or currency.
    """

    members: int = Field(..., ge=1, description="Team members (seats)")
    billing_cycle: Literal["monthly", "annual"] = Field(..., description="monthly or annual")
    reason: _Note = Field(..., description="Why this offer is made (audit trail)")


class EnterpriseOfferResponse(BaseModel):
    """An Enterprise offer. `amount` is integer minor units of `currency` for one period."""

    offer_id: UUID
    currency: Currency
    members: int
    billing_cycle: Literal["monthly", "annual"]
    amount: int
    amount_display: str
    provider: str
    status: Literal["open", "paid", "void"]


class BillingFlagResolveRequest(BaseModel):
    """Platform admin closes a billing review flag."""

    resolution: _Note = Field(..., description="What was checked and decided")


# Response Schemas
class SubscriptionHistoryResponse(BaseModel):
    """Subscription history entry for audit trail."""

    id: UUID
    tenant_id: UUID
    action: str
    previous_tier: str | None = None
    new_tier: str | None = None
    previous_status: str | None = None
    new_status: str | None = None
    changed_by_type: str
    changed_by_name: str | None = None
    reason: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class TenantSubscriptionDetailResponse(BaseModel):
    """Complete subscription details for a tenant (platform admin view)."""

    # Tenant info
    tenant_id: UUID
    tenant_name: str

    # Current subscription
    subscription_tier: str
    subscription_status: str
    billing_cycle: str | None = None
    trial_ends_at: datetime | None = None
    subscription_starts_at: datetime | None = None

    # Override tracking
    has_overrides: bool
    override_fields: list[str] = Field(default_factory=list)

    # Billing currency (never null: a legacy tenant is NGN)
    billing_currency: Currency = "NGN"
    billing_provider: str | None = None
    billing_currency_locked: bool = False  # = has_active_paid_subscription

    # History and stats
    recent_changes: list[SubscriptionHistoryResponse] = Field(default_factory=list)
    total_payments: int = 0
    total_revenue_naira: float = 0.0  # NGN payments only, major units
    revenue_by_currency: dict[str, int] = Field(
        default_factory=dict,
        description="Minor units of success payments per currency, e.g. {'NGN': 4500000}",
    )


class PricingPlanResponse(BaseModel):
    """Public pricing information for a subscription tier."""

    tier: str
    display_name: str
    description: str
    monthly_price_kobo: int
    annual_price_kobo: int
    monthly_price_naira: float
    annual_price_naira: float
    annual_savings_naira: float
    annual_discount_percentage: float
    currency: str = "NGN"
    monthly_price: int = 0
    annual_price: int = 0
    monthly_price_display: str = ""
    annual_price_display: str = ""
    annual_savings: int = 0
    checkout_available: bool = True
    capabilities: dict
    features: list[str]
    is_popular: bool = False


class PaymentTransactionResponse(BaseModel):
    """Payment transaction details (platform admin view)."""

    id: UUID
    tenant_id: UUID
    tenant_name: str
    reference: str
    amount: int
    currency: str
    provider: str
    status: str
    tier: str
    billing_cycle: str
    customer_email: str | None = None
    paid_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class BillingCurrencyOverrideResponse(BaseModel):
    """Outcome of a billing-currency override."""

    tenant_id: UUID
    billing_currency: Currency
    billing_currency_locked_at: datetime | None = None
    cancelled_subscription: bool = Field(
        ..., description="False when no provider subscription was cancelled (stop it manually)"
    )
    subscription_ends_at: datetime | None = Field(
        None, description="End of the paid period the override scheduled; null when none"
    )


class BillingFlagResponse(BaseModel):
    """A billing review flag (platform admin view). Never carries the payer e-mail."""

    id: UUID
    tenant_id: UUID
    tenant_name: str
    reason: str
    card_country: str | None = None
    status: str
    payment_reference: str | None = None
    created_at: datetime
    reviewed_by: UUID | None = None
    reviewed_at: datetime | None = None
    resolution: str | None = None


class SubscriptionOverrideResponse(BaseModel):
    """Response after successful subscription override."""

    success: bool
    message: str
    tenant_id: UUID
    previous_tier: str
    new_tier: str
    capabilities_applied: bool


class TrialExtensionResponse(BaseModel):
    """Response after successful trial extension."""

    success: bool
    message: str
    tenant_id: UUID
    previous_trial_end: datetime
    new_trial_end: datetime
    days_extended: int


class TrialReminderNotificationResponse(BaseModel):
    """Single trial reminder email event."""

    id: UUID
    tenant_id: UUID
    tenant_name: str
    notification_type: str
    days_remaining: int | None = None
    recipient_email: str
    status: str
    subject: str
    sent_at: datetime | None = None
    created_at: datetime


class TrialReminderHistoryResponse(BaseModel):
    """Paginated trial reminder history response."""

    items: list[TrialReminderNotificationResponse] = Field(default_factory=list)
    total: int
    limit: int
    offset: int
