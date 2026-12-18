"""credit_is_valid / credit_metadata: pure guard against a stale upgrade credit (no I/O)."""

from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services.billing.upgrade_credit import (
    CREDIT_VALIDITY,
    credit_is_valid,
    credit_metadata,
)

NOW = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
START = NOW - timedelta(days=15)


def _tenant(**over):
    base = {
        "subscription_starts_at": START,
        "provider_subscription_id": "4242",
        "subscription_status": "active",
        "billing_provider": "flutterwave",
    }
    base.update(over)
    return SimpleNamespace(**base)


def _tx(tenant=None, now=NOW, credit=750, **meta_over):
    if credit is None:
        return SimpleNamespace(billing_meta=None, paystack_data=None)
    data = credit_metadata(credit, tenant or _tenant(), now)
    data.update(meta_over)
    return SimpleNamespace(billing_meta=data, paystack_data=None)


def test_validity_window_is_one_hour():
    assert CREDIT_VALIDITY == timedelta(hours=1)


def test_metadata_has_the_four_guard_fields_and_iso_strings():
    data = credit_metadata(750, _tenant(), NOW)
    assert data == {
        "upgrade_credit_minor": 750,
        "credit_period_start": START.isoformat(),
        "credit_old_subscription_id": "4242",
        "credit_created_at": NOW.isoformat(),
    }


def test_metadata_old_subscription_id_may_be_null():
    data = credit_metadata(750, _tenant(provider_subscription_id=None), NOW)
    assert data["credit_old_subscription_id"] is None


@pytest.mark.parametrize("data", [None, {}, {"other": 1}, {"upgrade_credit_minor": 0}])
def test_row_without_a_credit_is_always_valid(data):
    tx = SimpleNamespace(billing_meta=data, paystack_data=None)
    # Even a tenant that has moved on: nothing to guard.
    assert credit_is_valid(tx, _tenant(subscription_status="canceled"), NOW) is True


def test_unchanged_tenant_within_the_hour_is_valid():
    assert credit_is_valid(_tx(), _tenant(), NOW + timedelta(minutes=59)) is True


def test_exactly_one_hour_is_still_valid_and_one_second_more_is_not():
    assert credit_is_valid(_tx(), _tenant(), NOW + CREDIT_VALIDITY) is True
    assert credit_is_valid(_tx(), _tenant(), NOW + CREDIT_VALIDITY + timedelta(seconds=1)) is False


def test_period_start_moved_is_invalid():
    assert credit_is_valid(_tx(), _tenant(subscription_starts_at=NOW), NOW) is False


def test_old_subscription_id_changed_is_invalid():
    assert credit_is_valid(_tx(), _tenant(provider_subscription_id="9999"), NOW) is False
    assert credit_is_valid(_tx(), _tenant(provider_subscription_id=None), NOW) is False


def test_null_old_subscription_id_matches_only_null():
    tx = _tx(tenant=_tenant(provider_subscription_id=None))
    assert credit_is_valid(tx, _tenant(provider_subscription_id=None), NOW) is True
    assert credit_is_valid(tx, _tenant(provider_subscription_id="1"), NOW) is False


@pytest.mark.parametrize("status", ["past_due", "canceled", "expired", "trialing", "trial_expired"])
def test_tenant_no_longer_active_is_invalid(status):
    assert credit_is_valid(_tx(), _tenant(subscription_status=status), NOW) is False


def test_tenant_no_longer_on_flutterwave_is_invalid():
    assert credit_is_valid(_tx(), _tenant(billing_provider="paystack"), NOW) is False


def test_missing_tenant_is_invalid():
    assert credit_is_valid(_tx(), None, NOW) is False


def test_naive_and_aware_datetimes_compare_as_utc():
    naive_start = START.replace(tzinfo=None)
    naive_now = NOW.replace(tzinfo=None)
    # Row written from a naive tenant timestamp, tenant later read aware (and vice versa).
    tx_naive = _tx(tenant=_tenant(subscription_starts_at=naive_start), now=naive_now)
    assert credit_is_valid(tx_naive, _tenant(subscription_starts_at=START), NOW) is True
    tx_aware = _tx()
    assert credit_is_valid(tx_aware, _tenant(subscription_starts_at=naive_start), naive_now)


def test_non_utc_offsets_are_normalised():
    plus_one = timezone(timedelta(hours=1))
    tx = _tx(credit_period_start=START.astimezone(plus_one).isoformat())
    assert credit_is_valid(tx, _tenant(), NOW) is True


@pytest.mark.parametrize(
    "override",
    [
        {"credit_period_start": None},
        {"credit_period_start": "not-a-date"},
        {"credit_created_at": None},
        {"credit_created_at": "garbage"},
        {"credit_created_at": 12345},
    ],
)
def test_malformed_guard_fields_fail_closed(override):
    assert credit_is_valid(_tx(**override), _tenant(), NOW) is False


@pytest.mark.parametrize("bad", ["750", 7.5, True, -1])
def test_malformed_credit_amount_fails_closed(bad):
    tx = SimpleNamespace(billing_meta={**credit_metadata(750, _tenant(), NOW)}, paystack_data=None)
    tx.billing_meta["upgrade_credit_minor"] = bad
    assert credit_is_valid(tx, _tenant(), NOW) is False
