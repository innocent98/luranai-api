"""Platform revenue, payment analytics, forecast and MRR grouped by currency.

Postgres (`pg_client`): the currency filter and the tenant grouping are SQL, so they are tested
against a real database. Naira and dollars are never summed together; every money figure stays a
major-unit float in the requested currency (the shape that existed before dual currency).
"""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from app.db.models.payment import PaymentTransaction
from app.db.models.tenant import Tenant, TenantCapabilities
from app.main import app
from app.services.platform_analytics_service import PlatformAnalyticsService
from app.utils.http_rate_limiter import platform_analytics_rate_limit

FIN = "/api/v1/platform/financials"
NOW = datetime.now(UTC).replace(microsecond=0)


def _capture(name: str, request: dict | None, resp) -> None:
    """Write a real request/response pair to $CAPTURE_DIR (used for the FE guide / SOP)."""
    out = os.environ.get("CAPTURE_DIR")
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        pair = {"status_code": resp.status_code, "request": request, "response": resp.json()}
        (Path(out) / f"{name}.json").write_text(json.dumps(pair, indent=2, default=str))


@pytest.fixture(autouse=True)
def _no_redis_limit():
    app.dependency_overrides[platform_analytics_rate_limit] = lambda: None
    yield
    app.dependency_overrides.pop(platform_analytics_rate_limit, None)


@pytest.fixture
def auth(super_admin_token):
    return {"Authorization": f"Bearer {super_admin_token}"}


def _tenant(db, *, currency, tier="professional", cycle="monthly", status="active", **kw):
    kw.setdefault("subscription_starts_at", NOW - timedelta(days=10))
    tenant = Tenant(
        name=f"t-{uuid4().hex[:8]}",
        display_name="Revenue Currency Test",
        api_key_hash="dummy",
        subscription_tier=tier,
        subscription_status=status,
        billing_cycle=cycle,
        billing_currency=currency,
        subscription_ends_at=NOW + timedelta(days=20),
        **kw,
    )
    db.add(tenant)
    db.flush()
    db.add(TenantCapabilities(tenant_id=tenant.id))
    db.commit()
    return tenant


def _payment(db, tenant, *, currency, amount, status="success", tier="professional", **kw):
    kw.setdefault("billing_cycle", "monthly")
    # A day back: the reports compare against a naive utcnow(), and the scratch DB is not UTC.
    kw.setdefault("created_at", datetime.now(UTC) - timedelta(days=1))
    tx = PaymentTransaction(
        tenant_id=tenant.id,
        reference=f"ref_{uuid4().hex[:12]}",
        amount=amount,
        currency=currency,
        tier=tier,
        status=status,
        provider="paystack" if currency == "NGN" else "flutterwave",
        **kw,
    )
    db.add(tx)
    db.commit()
    return tx


@pytest.fixture
def both(db_session):
    """One NGN 1_500_000 kobo and one USD 1500 cents success payment."""
    ngn = _tenant(db_session, currency="NGN")
    usd = _tenant(db_session, currency="USD")
    _payment(db_session, ngn, currency="NGN", amount=1_500_000)
    _payment(db_session, usd, currency="USD", amount=1500)
    return ngn, usd


# ---- revenue breakdown -----------------------------------------------------------------------


def test_revenue_breakdown_default_is_ngn_and_never_adds_dollars(pg_client, auth, both):
    resp = pg_client.get(f"{FIN}/revenue-breakdown", headers=auth)
    assert resp.status_code == 200
    body = resp.json()
    assert body["currency"] == "NGN"
    assert body["total_revenue"] == 15000.0
    assert body["total_payments"] == 1
    assert body["revenue_by_billing_cycle"]["monthly"] == 15000.0
    assert body["available_currencies"] == ["NGN", "USD"]
    _capture("revenue_breakdown_default", {"params": {}}, resp)


def test_revenue_breakdown_ngn_param_matches_default_shape(pg_client, auth, both):
    default = pg_client.get(f"{FIN}/revenue-breakdown", headers=auth).json()
    ngn = pg_client.get(f"{FIN}/revenue-breakdown?currency=NGN", headers=auth)
    assert ngn.status_code == 200
    assert set(ngn.json()) == set(default)
    assert ngn.json()["total_revenue"] == default["total_revenue"] == 15000.0
    _capture("revenue_breakdown_ngn", {"params": {"currency": "NGN"}}, ngn)


def test_revenue_breakdown_usd_counts_only_dollar_payments(pg_client, auth, both):
    resp = pg_client.get(f"{FIN}/revenue-breakdown?currency=USD", headers=auth)
    assert resp.status_code == 200
    body = resp.json()
    assert body["currency"] == "USD"
    assert body["total_revenue"] == 15.0
    assert body["total_payments"] == 1
    assert body["average_revenue_per_payment"] == 15.0
    assert body["revenue_by_tier"] == {"professional": 15.0}
    assert body["available_currencies"] == ["NGN", "USD"]
    _capture("revenue_breakdown_usd", {"params": {"currency": "USD"}}, resp)


def test_revenue_breakdown_usd_ignores_failed_and_pending_payments(db_session, pg_client, auth):
    usd = _tenant(db_session, currency="USD")
    _payment(db_session, usd, currency="USD", amount=4000)
    _payment(db_session, usd, currency="USD", amount=9900, status="failed")
    _payment(db_session, usd, currency="USD", amount=7700, status="pending")
    body = pg_client.get(f"{FIN}/revenue-breakdown?currency=USD", headers=auth).json()
    assert body["total_revenue"] == 40.0
    assert body["total_payments"] == 1


def test_revenue_breakdown_includes_enterprise_in_its_own_currency(db_session, pg_client, auth):
    usd = _tenant(db_session, currency="USD", tier="enterprise")
    _payment(db_session, usd, currency="USD", amount=7500, tier="enterprise")
    usd_body = pg_client.get(f"{FIN}/revenue-breakdown?currency=USD", headers=auth).json()
    ngn_body = pg_client.get(f"{FIN}/revenue-breakdown?currency=NGN", headers=auth).json()
    assert usd_body["revenue_by_tier"] == {"enterprise": 75.0}
    assert ngn_body["total_revenue"] == 0.0
    assert ngn_body["revenue_by_tier"] == {}


def test_empty_usd_is_zero_not_an_error(db_session, pg_client, auth):
    ngn = _tenant(db_session, currency="NGN")
    _payment(db_session, ngn, currency="NGN", amount=1_500_000)
    resp = pg_client.get(f"{FIN}/revenue-breakdown?currency=USD", headers=auth)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_revenue"] == 0.0
    assert body["total_payments"] == 0
    assert body["average_revenue_per_payment"] == 0.0
    assert body["currency"] == "USD"
    assert body["available_currencies"] == ["NGN"]


def test_available_currencies_is_deterministic_ngn_before_usd(db_session, pg_client, auth):
    usd = _tenant(db_session, currency="USD")
    ngn = _tenant(db_session, currency="NGN")
    _payment(db_session, usd, currency="USD", amount=1500)  # inserted first on purpose
    _payment(db_session, ngn, currency="NGN", amount=1_500_000)
    for _ in range(2):
        body = pg_client.get(f"{FIN}/revenue-breakdown", headers=auth).json()
        assert body["available_currencies"] == ["NGN", "USD"]


def test_available_currencies_only_counts_success_payments(db_session, pg_client, auth):
    usd = _tenant(db_session, currency="USD")
    _payment(db_session, usd, currency="USD", amount=1500, status="failed")
    body = pg_client.get(f"{FIN}/revenue-breakdown", headers=auth).json()
    assert body["available_currencies"] == []


@pytest.mark.parametrize(
    "path",
    ["revenue-breakdown", "payment-analytics", "forecast", "summary"],
)
def test_invalid_currency_is_422(pg_client, auth, path):
    for bad in ("EUR", "usd", ""):
        resp = pg_client.get(f"{FIN}/{path}?currency={bad}", headers=auth)
        assert resp.status_code == 422, (path, bad)


# ---- payment analytics -----------------------------------------------------------------------


def test_payment_analytics_usd_counts_only_dollar_attempts(db_session, pg_client, auth, both):
    usd = _tenant(db_session, currency="USD")
    _payment(db_session, usd, currency="USD", amount=4000, status="failed", channel="card")
    resp = pg_client.get(f"{FIN}/payment-analytics?currency=USD", headers=auth)
    assert resp.status_code == 200
    body = resp.json()
    assert body["currency"] == "USD"
    assert body["total_attempts"] == 2
    assert body["status_counts"] == {"success": 1, "failed": 1, "pending": 0}
    assert body["successful_revenue"] == 15.0
    assert body["potential_lost_revenue"] == 40.0
    assert [f["amount"] for f in body["recent_failures"]] == [40.0]
    assert body["available_currencies"] == ["NGN", "USD"]
    _capture("payment_analytics_usd", {"params": {"currency": "USD"}}, resp)


def test_payment_analytics_default_is_ngn(pg_client, auth, both):
    body = pg_client.get(f"{FIN}/payment-analytics", headers=auth).json()
    assert body["currency"] == "NGN"
    assert body["total_attempts"] == 1
    assert body["successful_revenue"] == 15000.0


def test_payment_analytics_failed_dollars_never_leak_into_ngn(db_session, pg_client, auth):
    usd = _tenant(db_session, currency="USD")
    _payment(db_session, usd, currency="USD", amount=4000, status="failed")
    body = pg_client.get(f"{FIN}/payment-analytics", headers=auth).json()
    assert body["total_attempts"] == 0
    assert body["potential_lost_revenue"] == 0.0
    assert body["recent_failures"] == []


# payment_transactions.currency is VARCHAR(3), so a padded " USD" cannot be stored; only case varies.
@pytest.mark.parametrize(
    ("usd_spelling", "ngn_spelling"), [("usd", "ngn"), ("Usd", "Ngn"), ("uSD", "nGN")]
)
def test_currency_filters_match_the_available_currencies_normalisation(
    db_session, pg_client, auth, usd_spelling, ngn_spelling
):
    """A stored "usd" row is listed as available, so it must also be in the totals."""
    usd = _tenant(db_session, currency="USD")
    ngn = _tenant(db_session, currency="NGN")
    _payment(db_session, usd, currency=usd_spelling, amount=1500)
    _payment(db_session, usd, currency=usd_spelling, amount=4000, status="failed")
    _payment(db_session, ngn, currency=ngn_spelling, amount=1_500_000)
    revenue = pg_client.get(f"{FIN}/revenue-breakdown?currency=USD", headers=auth).json()
    assert revenue["available_currencies"] == ["NGN", "USD"]
    assert revenue["total_revenue"] == 15.0
    assert revenue["total_payments"] == 1
    analytics = pg_client.get(f"{FIN}/payment-analytics?currency=USD", headers=auth).json()
    assert analytics["total_attempts"] == 2
    assert analytics["status_counts"] == {"success": 1, "failed": 1, "pending": 0}
    assert analytics["successful_revenue"] == 15.0
    assert [f["amount"] for f in analytics["recent_failures"]] == [40.0]
    ngn_revenue = pg_client.get(f"{FIN}/revenue-breakdown", headers=auth).json()
    assert ngn_revenue["total_revenue"] == 15000.0
    assert ngn_revenue["total_payments"] == 1


# ---- forecast / MRR --------------------------------------------------------------------------


def test_forecast_usd_uses_usd_price_column_for_usd_tenants_only(db_session, pg_client, auth):
    _tenant(db_session, currency="USD", tier="professional", cycle="monthly")  # 4000 cents
    _tenant(db_session, currency="USD", tier="lite", cycle="annual")  # 15000 cents / 12
    _tenant(db_session, currency="NGN", tier="professional", cycle="monthly")  # not USD
    resp = pg_client.get(f"{FIN}/forecast?currency=USD", headers=auth)
    assert resp.status_code == 200
    body = resp.json()
    assert body["currency"] == "USD"
    assert body["current_mrr"] == pytest.approx(40.0 + 150.0 / 12)
    assert body["current_arr"] == pytest.approx(body["current_mrr"] * 12)
    assert len(body["forecast"]) == 6
    assert body["available_currencies"] == []
    _capture("forecast_usd", {"params": {"currency": "USD"}}, resp)


def test_forecast_ngn_ignores_usd_tenants_and_counts_legacy_null_as_naira(
    db_session, pg_client, auth
):
    _tenant(db_session, currency="NGN", tier="lite", cycle="monthly")  # 1_500_000 kobo
    _tenant(db_session, currency=None, tier="lite", cycle="monthly")  # legacy => NGN
    _tenant(db_session, currency="USD", tier="professional", cycle="monthly")
    for url in (f"{FIN}/forecast", f"{FIN}/forecast?currency=NGN"):
        body = pg_client.get(url, headers=auth).json()
        assert body["currency"] == "NGN"
        assert body["current_mrr"] == 30000.0


def test_forecast_enterprise_adds_nothing_as_before(db_session, pg_client, auth):
    """Enterprise carries no price on its plan row; today's forecast therefore adds 0 for it."""
    _tenant(db_session, currency="USD", tier="enterprise", cycle="monthly")
    body = pg_client.get(f"{FIN}/forecast?currency=USD", headers=auth).json()
    assert body["current_mrr"] == 0.0


def test_forecast_empty_usd_is_zero_not_an_error(pg_client, auth):
    resp = pg_client.get(f"{FIN}/forecast?currency=USD", headers=auth)
    assert resp.status_code == 200
    assert resp.json()["current_mrr"] == 0.0


def test_forecast_growth_rate_counts_only_the_requested_currency(db_session, pg_client, auth):
    old, recent = NOW - timedelta(days=75), NOW - timedelta(days=5)
    for starts in (old, old, recent, recent):  # NGN: 2 old, 2 recent => flat
        _tenant(db_session, currency="NGN", subscription_starts_at=starts)
    for starts in (old, recent, recent, recent):  # USD: 1 old, 3 recent => capped at +20%
        _tenant(db_session, currency="USD", subscription_starts_at=starts)
    ngn = pg_client.get(f"{FIN}/forecast?currency=NGN", headers=auth).json()
    usd = pg_client.get(f"{FIN}/forecast?currency=USD", headers=auth).json()
    assert ngn["monthly_growth_rate"] == 0.0
    assert usd["monthly_growth_rate"] == pytest.approx(20.0)


# ---- summary ---------------------------------------------------------------------------------


def test_summary_usd_carries_the_currency_through_every_section(db_session, pg_client, auth, both):
    # `both` already holds one active USD professional tenant (4000 cents); this is the second
    _tenant(db_session, currency="USD", tier="professional", cycle="monthly")
    resp = pg_client.get(f"{FIN}/summary?currency=USD", headers=auth)
    assert resp.status_code == 200
    body = resp.json()
    assert body["revenue"]["currency"] == "USD"
    assert body["revenue"]["total_revenue"] == 15.0
    assert body["payments"]["currency"] == "USD"
    assert body["payments"]["successful_revenue"] == 15.0
    assert body["forecast"]["currency"] == "USD"
    assert body["forecast"]["current_mrr"] == 80.0
    assert body["currency"] == "USD"
    assert body["available_currencies"] == ["NGN", "USD"]
    assert "refunds" in body
    _capture("financial_summary_usd", {"params": {"currency": "USD"}}, resp)


def test_summary_default_is_ngn(pg_client, auth, both):
    body = pg_client.get(f"{FIN}/summary", headers=auth).json()
    assert body["currency"] == "NGN"
    assert body["revenue"]["total_revenue"] == 15000.0
    assert set(body) >= {"revenue", "payments", "forecast", "refunds", "generated_at"}


# ---- platform analytics: get_revenue_metrics -------------------------------------------------


def test_revenue_metrics_mrr_by_currency_has_both_keys_in_minor_units(db_session):
    before = PlatformAnalyticsService(db_session).get_revenue_metrics()
    assert before["mrr_by_currency"] == {"NGN": 0, "USD": 0}
    _tenant(db_session, currency="NGN", tier="lite", cycle="monthly")  # 1_500_000 kobo
    _tenant(db_session, currency="USD", tier="professional", cycle="monthly")  # 4000 cents
    _tenant(db_session, currency="USD", tier="lite", cycle="annual")  # 15000 / 12 = 1250
    metrics = PlatformAnalyticsService(db_session).get_revenue_metrics()
    assert metrics["mrr_by_currency"] == {"NGN": 1_500_000, "USD": 5250}
    assert all(isinstance(v, int) for v in metrics["mrr_by_currency"].values())


def test_revenue_metrics_ngn_fields_exclude_usd_tenants_and_keep_shape(db_session):
    _tenant(db_session, currency="NGN", tier="lite", cycle="monthly")
    _tenant(db_session, currency=None, tier="lite", cycle="monthly")
    _tenant(db_session, currency="USD", tier="professional", cycle="monthly")
    metrics = PlatformAnalyticsService(db_session).get_revenue_metrics()
    assert metrics["currency"] == "NGN"
    assert metrics["mrr"] == 30000.0
    assert metrics["arr"] == 360000.0
    assert metrics["revenue_by_tier"] == {"lite": 30000.0}
    assert {"mrr", "arr", "mrr_growth_rate", "revenue_by_tier", "currency", "period"} <= set(
        metrics
    )


def test_revenue_metrics_endpoint_returns_mrr_by_currency(db_session, pg_client, auth):
    _tenant(db_session, currency="USD", tier="professional", cycle="monthly")
    resp = pg_client.get("/api/v1/platform/analytics/revenue", headers=auth)
    assert resp.status_code == 200
    assert resp.json()["mrr_by_currency"] == {"NGN": 0, "USD": 4000}
    assert resp.json()["mrr"] == 0.0


def _set_prices(db, tier, **columns):
    from sqlalchemy import select

    from app.db.models.subscription_plan import SubscriptionPlan

    plan = db.execute(select(SubscriptionPlan).where(SubscriptionPlan.tier == tier)).scalar_one()
    for name, value in columns.items():
        setattr(plan, name, value)
    db.commit()  # rolled back with the test's outer transaction


def test_usd_annual_mrr_for_three_tenants_is_the_group_total_over_twelve(db_session):
    for _ in range(3):
        _tenant(db_session, currency="USD", tier="lite", cycle="annual")  # 15000 cents each
    metrics = PlatformAnalyticsService(db_session).get_revenue_metrics()
    assert metrics["mrr_by_currency"]["USD"] == 3750  # 45000 // 12
    assert metrics["mrr_by_currency"]["NGN"] == 0


def test_annual_mrr_rounding_keeps_the_remainder_out_and_stays_an_integer(db_session):
    """Summed first, floored once: 3 x 15001 cents = 45003 // 12 = 3750 (not 3 x 1250)."""
    _set_prices(db_session, "lite", annual_price_usd_cents=15001, annual_price_kobo=1_000_001)
    for _ in range(3):
        _tenant(db_session, currency="USD", tier="lite", cycle="annual")
        _tenant(db_session, currency="NGN", tier="lite", cycle="annual")
    mrr = PlatformAnalyticsService(db_session).get_revenue_metrics()["mrr_by_currency"]
    assert mrr == {"NGN": 250_000, "USD": 3750}  # 3_000_003 // 12 and 45003 // 12
    assert all(isinstance(v, int) for v in mrr.values())


def test_a_single_annual_tenant_whose_price_does_not_divide_by_twelve_floors(db_session):
    _set_prices(db_session, "lite", annual_price_kobo=1_000_001)
    _tenant(db_session, currency="NGN", tier="lite", cycle="annual")
    mrr = PlatformAnalyticsService(db_session).get_revenue_metrics()["mrr_by_currency"]
    assert mrr["NGN"] == 83_333  # 1_000_001 // 12, the 5 leftover kobo are dropped
