import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.api.deps import get_current_user
from app.core.config import settings
from app.db.models.subscription_plan import SubscriptionPlan
from app.db.models.tenant import Tenant
from app.db.models.user import UserRole
from app.main import app
from app.schemas.user import UserResponse
from app.services.plan_catalog import build_plan_rows

PLANS = "/api/v1/subscription/plans"
MINE = "/api/v1/subscription/my-subscription"


@pytest.fixture
def seeded(db):
    db.query(SubscriptionPlan).delete()
    for row in build_plan_rows():
        db.add(SubscriptionPlan(**row))
    db.flush()


def _by_tier(resp):
    assert resp.status_code == 200, resp.text
    return {p["tier"]: p for p in resp.json()}


def test_plans_default_is_ngn(client, seeded):
    plans = _by_tier(client.get(PLANS))
    assert all(p["currency"] == "NGN" for p in plans.values())
    assert plans["lite"]["monthly_price"] == 1_500_000
    assert plans["lite"]["monthly_price_display"] == "₦15,000"
    assert plans["lite"]["checkout_available"] is True


def test_plans_usd(client, seeded):
    resp = client.get(PLANS, params={"currency": "USD"})
    plans = _by_tier(resp)
    lite, growth = plans["lite"], plans["growth"]
    assert lite["currency"] == "USD"
    assert lite["monthly_price"] == 1500
    assert lite["annual_price"] == 15000
    assert lite["monthly_price_display"] == "$15"
    assert growth["monthly_price"] == 7000
    assert growth["monthly_price_display"] == "$70"
    assert lite["monthly_price_kobo"] == 1_500_000
    assert lite["annual_discount_percentage"] == 16.7
    assert lite["annual_savings"] == 3000
    print(json.dumps(lite, indent=2, default=str))


def test_plans_usd_checkout_unavailable_when_unset(client, seeded, monkeypatch):
    monkeypatch.setattr(settings, "BILLING_PROVIDER_USD", None)
    assert all(
        p["checkout_available"] is False
        for p in _by_tier(client.get(PLANS, params={"currency": "USD"})).values()
    )
    assert all(
        p["checkout_available"] is True
        for p in _by_tier(client.get(PLANS, params={"currency": "NGN"})).values()
    )


def test_plans_invalid_currency_422(client, seeded):
    assert client.get(PLANS, params={"currency": "EUR"}).status_code == 422


def _tenant(db, **kw):
    t = Tenant(
        id=uuid4(),
        name=f"t_{uuid4().hex[:8]}",
        display_name="T",
        api_key_hash=uuid4().hex,
        **kw,
    )
    db.add(t)
    db.flush()
    return t


def _login(tenant):
    now = datetime.now(UTC)
    app.dependency_overrides[get_current_user] = lambda: UserResponse(
        id=uuid4(),
        tenant_id=tenant.id,
        email="a@example.com",
        full_name="A",
        role=UserRole.TENANT_ADMIN,
        is_active=True,
        created_at=now,
        updated_at=now,
    )


def test_my_subscription_legacy_null_currency_is_ngn(client, db):
    t = _tenant(db, subscription_tier="trial", subscription_status="trialing")
    t.billing_currency = None
    db.flush()
    _login(t)
    body = client.get(MINE).json()
    assert body["billing_currency"] == "NGN"
    assert body["billing_currency_locked"] is False
    assert body["billing_provider"] is None
    assert body["checkout_available"] is True
    assert body["current_plan_price"] is None


def test_my_subscription_paid_usd_tenant(client, db, seeded):
    t = _tenant(
        db,
        subscription_tier="lite",
        subscription_status="active",
        billing_cycle="monthly",
        billing_currency="USD",
        billing_provider="flutterwave",
    )
    _login(t)
    resp = client.get(MINE)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["billing_currency"] == "USD"
    assert body["billing_provider"] == "flutterwave"
    assert body["billing_currency_locked"] is True
    assert body["current_plan_price"] == 1500
    print(json.dumps(body, indent=2, default=str))


def test_my_subscription_enterprise_has_no_price(client, db, seeded):
    t = _tenant(
        db, subscription_tier="enterprise", subscription_status="active", billing_cycle="monthly"
    )
    _login(t)
    body = client.get(MINE).json()
    assert body["current_plan_price"] is None
    assert body["billing_currency_locked"] is False
