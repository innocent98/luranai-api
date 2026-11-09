"""Currency helpers for dual-currency billing. Money is integer minor units (kobo/cents)."""

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from app.db.models.subscription_plan import SubscriptionPlan
    from app.db.models.tenant import Tenant

Currency = Literal["NGN", "USD"]
SUPPORTED_CURRENCIES: tuple[str, ...] = ("NGN", "USD")

_SYMBOLS = {"NGN": "₦", "USD": "$"}


def normalize_currency(value: object) -> Currency | None:
    """Return "NGN"/"USD" for a case/whitespace-insensitive match, else None."""
    if not isinstance(value, str):
        return None
    code = value.strip().upper()
    if code == "NGN":
        return "NGN"
    if code == "USD":
        return "USD"
    return None


def format_money(minor: int, currency: Currency) -> str:
    """Format minor units, dropping a zero fraction ("$15", "₦15,000.50")."""
    sign = "-" if minor < 0 else ""
    major, frac = divmod(abs(minor), 100)
    text = f"{major:,}" if frac == 0 else f"{major:,}.{frac:02d}"
    return f"{sign}{_SYMBOLS[currency]}{text}"


def plan_price_minor(plan: "SubscriptionPlan", currency: Currency, billing_cycle: str) -> int:
    """Plan price in the currency's minor units for a billing cycle."""
    if billing_cycle not in ("monthly", "annual"):
        raise ValueError(f"Unknown billing cycle: {billing_cycle!r}")
    if currency == "USD":
        return (
            plan.monthly_price_usd_cents
            if billing_cycle == "monthly"
            else plan.annual_price_usd_cents
        )
    return plan.monthly_price_kobo if billing_cycle == "monthly" else plan.annual_price_kobo


def tenant_currency(tenant: "Tenant") -> Currency:
    """The tenant's billing currency; NULL or unknown means NGN."""
    return normalize_currency(getattr(tenant, "billing_currency", None)) or "NGN"
