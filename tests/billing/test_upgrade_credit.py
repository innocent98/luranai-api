from datetime import UTC, datetime, timedelta

from app.services.billing.upgrade_credit import (
    MIN_FIRST_CHARGE_CENTS,
    first_charge_minor,
    unused_credit_minor,
)

START = datetime(2026, 11, 1, tzinfo=UTC)
END = START + timedelta(days=30)


def test_half_period_remaining_is_half_price():
    assert unused_credit_minor(4000, START, END, START + timedelta(days=15)) == 2000


def test_after_period_end_is_zero():
    assert unused_credit_minor(4000, START, END, END + timedelta(seconds=1)) == 0


def test_before_period_start_is_full_price():
    assert unused_credit_minor(4000, START, END, START - timedelta(days=3)) == 4000


def test_floor_division_never_rounds_up():
    # 1 second used of 30 days: 4000 * (T-1) // T == 3999
    assert unused_credit_minor(4000, START, END, START + timedelta(seconds=1)) == 3999


def test_degenerate_period_is_zero():
    assert unused_credit_minor(4000, START, START, START) == 0
    assert unused_credit_minor(0, START, END, START) == 0


def test_first_charge_has_a_floor():
    assert first_charge_minor(7000, 6950) == 100
    assert first_charge_minor(7000, 7000) == MIN_FIRST_CHARGE_CENTS
    assert first_charge_minor(4000, 750) == 3250
    assert first_charge_minor(4000, 0) == 4000
