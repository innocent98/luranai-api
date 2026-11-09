from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.services.billing.currency import has_active_paid_subscription

NOW = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)


def _t(tier, status, ends_at=None):
    return SimpleNamespace(
        subscription_tier=tier, subscription_status=status, subscription_ends_at=ends_at
    )


def test_trial_is_not_locked():
    assert has_active_paid_subscription(_t("trial", "trialing"), NOW) is False


def test_active_lite_open_ended_is_locked():
    assert has_active_paid_subscription(_t("lite", "active"), NOW) is True


def test_active_lite_future_end_is_locked():
    assert has_active_paid_subscription(_t("lite", "active", NOW + timedelta(days=5)), NOW)


def test_naive_future_end_is_locked():
    ends = (NOW + timedelta(days=5)).replace(tzinfo=None)
    assert has_active_paid_subscription(_t("lite", "active", ends), NOW) is True


def test_canceled_past_end_is_not_locked():
    assert not has_active_paid_subscription(_t("lite", "canceled", NOW - timedelta(days=1)), NOW)


def test_canceled_open_ended_is_not_locked():
    assert not has_active_paid_subscription(_t("lite", "canceled"), NOW)


def test_trial_expired_is_not_locked():
    assert not has_active_paid_subscription(
        _t("lite", "trial_expired", NOW + timedelta(days=1)), NOW
    )


def test_past_due_open_ended_is_locked():
    assert has_active_paid_subscription(_t("growth", "past_due"), NOW) is True


def test_enterprise_is_not_locked():
    assert not has_active_paid_subscription(_t("enterprise", "active"), NOW)
