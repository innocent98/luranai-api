"""Currency-lock helpers for dual-currency billing (spec §16 soft lock)."""

from datetime import datetime
from typing import TYPE_CHECKING

from app.services.billing.money import Currency
from app.utils.datetime import ensure_utc_aware

if TYPE_CHECKING:
    from app.db.models.tenant import Tenant

_NO_PAID_TIERS = {"trial", "enterprise"}
_NO_PAID_STATUSES = {"trialing", "trial_expired"}
_OPEN_ENDED_STATUSES = {"active", "past_due", "expiring"}


def has_active_paid_subscription(tenant: "Tenant", now: datetime) -> bool:
    """True while the tenant holds a paid (non-trial, non-enterprise) subscription period."""
    if tenant.subscription_tier in _NO_PAID_TIERS:
        return False
    if tenant.subscription_status in _NO_PAID_STATUSES:
        return False
    ends_at = ensure_utc_aware(tenant.subscription_ends_at)
    if ends_at is not None:
        return ends_at > (ensure_utc_aware(now) or now)
    return tenant.subscription_status in _OPEN_ENDED_STATUSES


def normalize_country(value: object) -> str | None:
    """Two upper-case ASCII letters (ISO-2 shape) or None; never raises."""
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    # ASCII check before upper-casing: "ß".upper() is "SS", which would pass as ISO-2.
    if len(stripped) == 2 and stripped.isascii() and stripped.isalpha():
        return stripped.upper()
    return None


def currency_for_country(country: str | None) -> Currency:
    """Location-only currency rule (spec §16): Nigeria pays NGN, everywhere else USD."""
    return "NGN" if normalize_country(country) == "NG" else "USD"


def confirm_billing_currency(tenant: "Tenant", currency: Currency, now: datetime) -> None:
    """A successful charge is the authority on the tenant's currency (spec §16 soft lock).

    Called on every paid charge, so a lapsed tenant who re-subscribes from abroad moves to USD.
    ``billing_currency_locked_at`` records when a payment last confirmed the currency.
    """
    tenant.billing_currency = currency
    tenant.billing_currency_locked_at = now
