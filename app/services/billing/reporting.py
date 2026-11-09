"""Shared helpers for platform revenue reporting, one currency at a time.

Naira and dollars are never summed together: every report is for exactly one currency.
"""

from sqlalchemy import ColumnElement, and_, distinct, func, select
from sqlalchemy.orm import Session

from app.db.models.payment import PaymentTransaction
from app.db.models.tenant import Tenant
from app.services.billing.money import SUPPORTED_CURRENCIES, Currency, normalize_currency


def tenant_in_currency(currency: Currency) -> ColumnElement[bool]:
    """SQL twin of `tenant_currency(tenant) == currency`: NULL or unknown billing means NGN."""
    is_usd = func.upper(func.trim(Tenant.billing_currency)) == "USD"
    if currency == "USD":
        return is_usd
    return Tenant.billing_currency.is_(None) | ~is_usd


def tenant_row_currency(raw: object) -> Currency:
    """Currency of a grouped `Tenant.billing_currency` value (NULL or unknown means NGN)."""
    return normalize_currency(raw) or "NGN"


def payment_in_currency(currency: Currency) -> ColumnElement[bool]:
    """SQL twin of `normalize_currency(payment.currency) == currency` (trim + upper-case).

    Matches the normalisation of `available_currencies`, so a stored "usd" or " USD" row that is
    listed as available also shows up in the totals.
    """
    return func.upper(func.trim(PaymentTransaction.currency)) == currency


def success_payments_in(currency: Currency) -> ColumnElement[bool]:
    """Only settled payments in this currency count toward revenue."""
    return and_(PaymentTransaction.status == "success", payment_in_currency(currency))


def available_currencies(db: Session) -> list[str]:
    """Currencies with at least one success payment, always in the order NGN, USD."""
    rows = db.execute(
        select(distinct(PaymentTransaction.currency)).where(PaymentTransaction.status == "success")
    ).scalars()
    found = {normalize_currency(code) for code in rows}
    return [code for code in SUPPORTED_CURRENCIES if code in found]
