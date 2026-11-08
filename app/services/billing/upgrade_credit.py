"""Upgrade credit for a mid-period tier change. Integer minor units only (no float math)."""

from datetime import datetime

MIN_FIRST_CHARGE_CENTS = 100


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
