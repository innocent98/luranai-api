"""Upgrade credit for a mid-period tier change. Integer minor units only (no float math).

The credit is computed when checkout starts, so it is only honoured at settlement while the
tenant's subscription is still the one the credit was computed from (see ``credit_is_valid``).
The helpers are shared by the redirect-verify path and the Flutterwave webhook.
"""

from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.payment import PaymentTransaction
from app.utils.datetime import ensure_utc_aware

if TYPE_CHECKING:
    from app.db.models.tenant import Tenant

MIN_FIRST_CHARGE_CENTS = 100
CREDIT_VALIDITY = timedelta(hours=1)
CREDIT_INVALID_ERROR = "Upgrade credit no longer valid; contact support"
CREDIT_SUPERSEDED_ERROR = "Superseded by a settled checkout"

_CREDIT_KEY = "upgrade_credit_minor"


def unused_credit_minor(
    old_price_minor: int, period_start: datetime, period_end: datetime, now: datetime
) -> int:
    """Unused part of the old period's price: ``price * remaining // total`` seconds.

    Clamped to ``[0, old_price_minor]``: past the end is 0, before the start is the full price.
    A zero-length or negative period yields 0.
    """
    total = int((period_end - period_start).total_seconds())
    if total <= 0 or old_price_minor <= 0:
        return 0
    remaining = int((period_end - now).total_seconds())
    remaining = max(0, min(remaining, total))
    return max(0, min(old_price_minor * remaining // total, old_price_minor))


def first_charge_minor(new_price_minor: int, credit_minor: int) -> int:
    """First charge after credit, never below the provider's minimum charge."""
    return max(new_price_minor - credit_minor, MIN_FIRST_CHARGE_CENTS)


def _credit_amount(transaction: PaymentTransaction) -> int | None:
    """The credit on a pending row: ``None`` when there is none (absent, null or zero)."""
    data = transaction.paystack_data
    if not isinstance(data, dict):
        return None
    value = data.get(_CREDIT_KEY)
    if value is None or (isinstance(value, int) and not isinstance(value, bool) and value == 0):
        return None
    return value  # type: ignore[no-any-return]  # malformed values are rejected by the caller


def has_credit(transaction: PaymentTransaction) -> bool:
    """True when the row carries (or claims to carry) an upgrade credit."""
    return _credit_amount(transaction) is not None


def credit_metadata(credit_minor: int, tenant: "Tenant", now: datetime) -> dict:
    """The ``paystack_data`` payload that pins a credit to the subscription it came from."""
    start = ensure_utc_aware(tenant.subscription_starts_at)
    return {
        _CREDIT_KEY: credit_minor,
        "credit_period_start": start.isoformat() if start is not None else None,
        "credit_old_subscription_id": tenant.provider_subscription_id,
        "credit_created_at": (ensure_utc_aware(now) or now).isoformat(),
    }


def _parse_utc(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return ensure_utc_aware(datetime.fromisoformat(value))
    except ValueError:
        return None


def credit_is_valid(transaction: PaymentTransaction, tenant: "Tenant | None", at: datetime) -> bool:
    """Whether the row's upgrade credit may still be honoured at time ``at``. Pure: no I/O.

    ``at`` is the moment the customer paid (the provider's ``paid_at``; the caller falls back
    to the current time when the provider gave none), not the moment we verify: a slow
    redirect or a retry must not void a credit that was valid when the charge was made.

    A row without a credit is always valid. With a credit, every condition must hold:
    the tenant's current period start and provider subscription id are the ones recorded at
    checkout, the tenant is still ``active`` on Flutterwave, and the checkout was at most
    ``CREDIT_VALIDITY`` old at ``at``. A malformed credit or guard field fails closed.
    """
    credit = _credit_amount(transaction)
    if credit is None:
        return True
    if not isinstance(credit, int) or isinstance(credit, bool) or credit < 0:
        return False
    if tenant is None:
        return False
    data = transaction.paystack_data or {}
    recorded_start = _parse_utc(data.get("credit_period_start"))
    created_at = _parse_utc(data.get("credit_created_at"))
    if recorded_start is None or created_at is None:
        return False
    if ensure_utc_aware(tenant.subscription_starts_at) != recorded_start:
        return False
    if tenant.provider_subscription_id != data.get("credit_old_subscription_id"):
        return False
    if tenant.subscription_status != "active" or tenant.billing_provider != "flutterwave":
        return False
    return (ensure_utc_aware(at) or at) - created_at <= CREDIT_VALIDITY


def void_other_credited_pending(db: Session, tenant_id: UUID, settled_transaction_id: UUID) -> int:
    """Fail every other pending credited Flutterwave checkout of the tenant. Does not commit.

    Called right after a settlement, in the same commit: a settled checkout moves the period,
    so any other credit computed from the old period is stale. Rows locked by a concurrent
    verify are skipped (that verify re-checks ``credit_is_valid`` once it holds the tenant
    lock and will reject itself), which also avoids a lock-order deadlock. Returns the count.
    """
    rows = db.scalars(
        select(PaymentTransaction)
        .where(
            PaymentTransaction.tenant_id == tenant_id,
            PaymentTransaction.id != settled_transaction_id,
            PaymentTransaction.status == "pending",
            PaymentTransaction.provider == "flutterwave",
        )
        .with_for_update(skip_locked=True)
    ).all()
    voided = 0
    for row in rows:
        if has_credit(row):
            row.status = "failed"
            row.error_message = CREDIT_SUPERSEDED_ERROR
            voided += 1
    return voided
