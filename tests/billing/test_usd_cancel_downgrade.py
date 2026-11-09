"""USD (Flutterwave) cancel and downgrade: end of period, provider renewals stopped.

Postgres (`pg_client`): the tenant row lock is part of what is under test. The provider is a
fake; nothing touches the network. NGN/Paystack behaviour is pinned by the last tests.
"""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from loguru import logger
from sqlalchemy import select

from app.api.deps import get_current_user
from app.db.models.payment import PaymentTransaction
from app.db.models.subscription import SubscriptionHistory
from app.db.models.tenant import Tenant, TenantCapabilities
from app.db.models.user import UserRole
from app.main import app
from app.schemas.user import UserResponse
from app.services import subscription_service as subscription_service_module
from app.services.billing import checkout, registry
from app.services.billing.providers.base import CheckoutSession, ProviderError
from app.services.paystack_service import PaystackService
from app.services.subscription_validation_service import (
    SubscriptionValidationService,
    ValidationResult,
    ValidationViolation,
)
from app.utils.http_rate_limiter import payment_rate_limit, subscription_rate_limit

CANCEL = "/api/v1/subscription/cancel"
DOWNGRADE = "/api/v1/subscription/downgrade"
EMAIL = "owner@example.com"
NOW = datetime.now(UTC).replace(microsecond=0)


def _capture(name: str, request: dict, resp) -> None:
    """Write a real request/response pair to $CAPTURE_DIR (used for the FE guide / SOP)."""
    out = os.environ.get("CAPTURE_DIR")
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        pair = {"status_code": resp.status_code, "request": request, "response": resp.json()}
        (Path(out) / f"{name}.json").write_text(json.dumps(pair, indent=2, default=str))


class FakeFlutterwave:
    name = "flutterwave"

    def __init__(self):
        self.cancelled: list[str] = []
        self.cancel_error: Exception | None = None
        self.cancel_hook = None
        self.find_calls: list[tuple] = []
        self.find_error: Exception | None = None
        self.found: dict[str, str | None] = {}  # e-mail -> subscription id
        self.plan_error: Exception | None = None
        self.sub_status: str | None = "active"  # what get_subscription reports
        self.get_error: Exception | None = None
        self.get_calls: list[str] = []

    async def get_subscription(self, subscription_id):
        self.get_calls.append(subscription_id)
        if self.get_error:
            raise self.get_error
        return {"id": subscription_id, "status": self.sub_status}

    async def cancel(self, subscription_id, *, email_token=None):
        if self.cancel_error:
            raise self.cancel_error
        self.cancelled.append(subscription_id)
        if self.cancel_hook:
            self.cancel_hook()

    def plan_id(self, tier, billing_cycle):
        if self.plan_error:
            raise self.plan_error
        return "111"

    async def find_subscription_id(self, email, plan_id):
        self.find_calls.append((email, plan_id))
        if self.find_error:
            raise self.find_error
        return self.found.get(email)


@pytest.fixture(autouse=True)
def _cfg(monkeypatch):
    app.dependency_overrides[subscription_rate_limit] = lambda: None
    app.dependency_overrides[payment_rate_limit] = lambda: None
    yield
    app.dependency_overrides.pop(subscription_rate_limit, None)
    app.dependency_overrides.pop(payment_rate_limit, None)


@pytest.fixture
def fw(monkeypatch):
    fake = FakeFlutterwave()
    monkeypatch.setattr(
        registry, "get_provider", lambda name, db: fake if name == "flutterwave" else None
    )
    return fake


def _tenant(db, **kw):
    kw.setdefault("subscription_tier", "professional")
    kw.setdefault("subscription_status", "active")
    kw.setdefault("billing_cycle", "monthly")
    kw.setdefault("subscription_starts_at", NOW - timedelta(days=10))
    kw.setdefault("subscription_ends_at", NOW + timedelta(days=20))
    tenant = Tenant(
        name=f"t-{uuid4().hex[:8]}",
        display_name="Cancel Test",
        api_key_hash="dummy",
        **kw,
    )
    db.add(tenant)
    db.flush()
    db.add(TenantCapabilities(tenant_id=tenant.id))
    db.commit()
    return tenant


def _usd_tenant(db, **kw):
    kw.setdefault("billing_provider", "flutterwave")
    kw.setdefault("billing_currency", "USD")
    kw.setdefault("provider_subscription_id", "4242")
    return _tenant(db, **kw)


def _login(tenant, email=EMAIL):
    now = datetime.now(UTC)
    app.dependency_overrides[get_current_user] = lambda: UserResponse(
        id=uuid4(),
        tenant_id=tenant.id,
        email=email,
        full_name="Owner",
        role=UserRole.TENANT_ADMIN,
        is_active=True,
        created_at=now,
        updated_at=now,
    )


def _fresh(db, tenant) -> Tenant:
    db.expire_all()
    return db.get(Tenant, tenant.id)


def _history(db, tenant, action=None):
    db.expire_all()
    query = select(SubscriptionHistory).where(SubscriptionHistory.tenant_id == tenant.id)
    if action:
        query = query.where(SubscriptionHistory.action == action)
    return list(db.execute(query).scalars())


def _log_errors():
    messages: list[str] = []
    return messages, logger.add(lambda m: messages.append(str(m)), level="ERROR")


def _period_end(tenant, days=30):
    return tenant.subscription_starts_at + timedelta(days=days)


# ---- USD cancel ---------------------------------------------------------------------------


def test_usd_cancel_calls_provider_and_keeps_access(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    starts = tenant.subscription_starts_at
    _login(tenant)
    body = {"reason": "Too expensive", "immediate": False}
    resp = pg_client.post(CANCEL, json=body)
    assert resp.status_code == 200, resp.text
    _capture("usd_cancel_200", body, resp)
    data = resp.json()
    assert data["status"] == "active"
    assert data["refund_eligible"] is False
    assert data["provider_cancel"] == "ok"
    assert datetime.fromisoformat(data["ends_at"]) == starts + timedelta(days=30)
    assert datetime.fromisoformat(data["can_reactivate_until"]) == starts + timedelta(days=30)
    assert fw.cancelled == ["4242"]
    assert fw.find_calls == []  # the recorded id is used; no lookup
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_status == "active"
    assert fresh.subscription_tier == "professional"
    assert fresh.subscription_ends_at == starts + timedelta(days=30)
    assert fresh.provider_subscription_id is None
    history = _history(db_session, tenant, "cancellation")
    assert len(history) == 1
    meta = history[0].event_metadata
    assert meta["provider"] == "flutterwave" and meta["provider_cancel"] == "ok"
    assert meta["immediate"] is False
    assert history[0].reason == "Too expensive"
    assert history[0].changed_by_name == "Account owner"  # never the e-mail


def test_usd_cancel_annual_period_is_365_days(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session, billing_cycle="annual")
    _login(tenant)
    assert pg_client.post(CANCEL, json={}).status_code == 200
    assert _fresh(db_session, tenant).subscription_ends_at == _period_end(tenant, 365)


def test_usd_cancel_ignores_immediate(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    _login(tenant)
    resp = pg_client.post(CANCEL, json={"immediate": True})
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "active" and data["refund_eligible"] is False
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_status == "active"
    assert fresh.subscription_ends_at == _period_end(tenant)
    assert _history(db_session, tenant, "cancellation")[0].event_metadata["immediate"] is False


def test_usd_cancel_provider_error_changes_nothing(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    before = (tenant.subscription_ends_at, tenant.subscription_status)
    fw.cancel_error = ProviderError("secret provider detail", status_code=500)
    _login(tenant)
    body = {"reason": "x"}
    resp = pg_client.post(CANCEL, json=body)
    assert resp.status_code == 502
    assert resp.json()["detail"] == {"code": "provider_error", "message": "Payment provider error"}
    assert "secret" not in resp.text
    _capture("usd_cancel_502", body, resp)
    fresh = _fresh(db_session, tenant)
    assert (fresh.subscription_ends_at, fresh.subscription_status) == before
    assert fresh.provider_subscription_id == "4242"
    assert _history(db_session, tenant) == []


def test_usd_cancel_unexpected_provider_exception_is_502_too(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    fw.cancel_error = RuntimeError("boom")
    _login(tenant)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 502
    assert resp.json()["detail"]["code"] == "provider_error"
    assert _fresh(db_session, tenant).provider_subscription_id == "4242"


def test_usd_cancel_without_a_recorded_id_looks_up_by_the_authenticated_email(
    pg_client, db_session, fw
):
    tenant = _usd_tenant(db_session, provider_subscription_id=None)
    fw.found = {EMAIL: "9001"}
    _login(tenant)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 200
    assert resp.json()["provider_cancel"] == "ok"
    assert fw.find_calls == [(EMAIL, "111")]
    assert fw.cancelled == ["9001"]
    assert _fresh(db_session, tenant).provider_subscription_id is None


def test_usd_cancel_never_cancels_a_subscription_another_tenant_holds(pg_client, db_session, fw):
    _usd_tenant(db_session, provider_subscription_id="9001")  # the other tenant's
    tenant = _usd_tenant(db_session, provider_subscription_id=None)
    fw.found = {EMAIL: "9001"}
    messages, sink = _log_errors()
    try:
        _login(tenant)
        resp = pg_client.post(CANCEL, json={})
    finally:
        logger.remove(sink)
    assert resp.status_code == 200
    assert resp.json()["provider_cancel"] == "not_found"
    assert fw.cancelled == []
    assert str(tenant.id) in "\n".join(messages)


def test_usd_cancel_not_found_still_ends_access_and_says_so(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session, provider_subscription_id=None)
    starts = tenant.subscription_starts_at
    messages, sink = _log_errors()
    try:
        _login(tenant)
        body = {"reason": "closing"}
        resp = pg_client.post(CANCEL, json=body)
    finally:
        logger.remove(sink)
    assert resp.status_code == 200
    data = resp.json()
    assert data["provider_cancel"] == "not_found"
    assert data["status"] == "active"
    assert datetime.fromisoformat(data["ends_at"]) == starts + timedelta(days=30)
    assert "still being charged" in data["message"]
    _capture("usd_cancel_not_found", body, resp)
    assert fw.cancelled == []
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_ends_at == starts + timedelta(days=30)
    assert fresh.provider_subscription_id is None
    meta = _history(db_session, tenant, "cancellation")[0].event_metadata
    assert meta["provider"] == "flutterwave" and meta["provider_cancel"] == "not_found"
    text = "\n".join(messages)
    assert str(tenant.id) in text and EMAIL not in text


def test_usd_cancel_without_a_plan_id_is_not_found_not_an_error(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session, provider_subscription_id=None)
    fw.plan_error = ProviderError("checkout_unavailable")
    _login(tenant)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 200
    assert resp.json()["provider_cancel"] == "not_found"
    assert fw.find_calls == [] and fw.cancelled == []


def test_usd_cancel_lookup_failure_is_502_and_changes_nothing(pg_client, db_session, fw):
    """An outage during the lookup is not "no subscription": ending access while renewals keep
    running would be wrong, so the customer retries."""
    tenant = _usd_tenant(db_session, provider_subscription_id=None)
    before = tenant.subscription_ends_at
    fw.find_error = ProviderError("down", status_code=503)
    _login(tenant)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 502
    assert resp.json()["detail"]["code"] == "provider_error"
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_ends_at == before
    assert _history(db_session, tenant) == []


def test_usd_cancel_twice_is_a_noop_the_second_time(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    _login(tenant)
    first = pg_client.post(CANCEL, json={})
    assert first.status_code == 200
    second = pg_client.post(CANCEL, json={})
    assert second.status_code == 200
    assert second.json() == first.json()
    assert fw.cancelled == ["4242"]
    assert fw.find_calls == []
    assert len(_history(db_session, tenant, "cancellation")) == 1


def test_usd_cancel_after_a_not_found_retries_the_lookup(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session, provider_subscription_id=None)
    _login(tenant)
    assert pg_client.post(CANCEL, json={}).json()["provider_cancel"] == "not_found"
    fw.found = {EMAIL: "9001"}
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 200 and resp.json()["provider_cancel"] == "ok"
    assert fw.cancelled == ["9001"]


def test_usd_cancel_trial_and_already_canceled_are_400(pg_client, db_session, fw):
    trial = _usd_tenant(db_session, subscription_tier="trial", subscription_status="trialing")
    _login(trial)
    assert pg_client.post(CANCEL, json={}).status_code == 400
    canceled = _usd_tenant(db_session, subscription_status="canceled")
    _login(canceled)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 400
    assert fw.cancelled == [] and fw.find_calls == []


def test_usd_cancel_of_a_lapsed_period_ends_now(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session, subscription_starts_at=NOW - timedelta(days=45))
    _login(tenant)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 200
    assert resp.json()["status"] == "canceled"
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_status == "canceled"
    assert fresh.subscription_ends_at <= datetime.now(UTC)
    assert fw.cancelled == ["4242"]


def test_usd_cancel_rechecks_the_status_under_the_lock(pg_client, db_session, fw):
    """The provider call happens before the lock: a state change in between is honoured."""
    tenant = _usd_tenant(db_session)
    before = tenant.subscription_ends_at

    def meanwhile():
        row = db_session.get(Tenant, tenant.id)
        row.subscription_status = "canceled"
        db_session.commit()

    fw.cancel_hook = meanwhile
    _login(tenant)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 400
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_status == "canceled" and fresh.subscription_ends_at == before
    assert _history(db_session, tenant, "cancellation") == []


def test_usd_cancel_requires_a_tenant_admin(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    now = datetime.now(UTC)
    app.dependency_overrides[get_current_user] = lambda: UserResponse(
        id=uuid4(),
        tenant_id=tenant.id,
        email=EMAIL,
        full_name="Agent",
        role=UserRole.SUPPORT_AGENT,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    assert pg_client.post(CANCEL, json={}).status_code == 403
    assert fw.cancelled == []


# ---- USD downgrade ------------------------------------------------------------------------


def test_usd_downgrade_is_end_of_period(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    starts = tenant.subscription_starts_at
    _login(tenant)
    body = {"tier": "lite", "reason": "Reducing costs"}
    resp = pg_client.post(DOWNGRADE, json=body)
    assert resp.status_code == 200, resp.text
    _capture("usd_downgrade_200", body, resp)
    data = resp.json()
    period_end = starts + timedelta(days=30)
    assert data["success"] is True
    assert data["previous_tier"] == "professional" and data["new_tier"] == "lite"
    assert data["checkout_required"] is True
    assert datetime.fromisoformat(data["effective_at"]) == period_end
    assert datetime.fromisoformat(data["next_billing_date"]) == period_end
    assert data["next_billing_amount"] == 1500  # Lite monthly, cents
    assert data["next_billing_currency"] == "USD"
    assert data["next_billing_amount_kobo"] is None
    assert fw.cancelled == ["4242"]
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_tier == "professional"  # the tier stays until the period ends
    assert fresh.subscription_status == "active"
    assert fresh.subscription_ends_at == period_end
    assert fresh.provider_subscription_id is None
    assert _history(db_session, tenant, "downgrade") == []
    history = _history(db_session, tenant, "downgrade_scheduled")
    assert len(history) == 1
    meta = history[0].event_metadata
    assert meta["target_tier"] == "lite" and meta["provider"] == "flutterwave"
    assert meta["provider_cancel"] == "ok"
    assert (history[0].previous_tier, history[0].new_tier) == ("professional", "professional")
    assert history[0].reason == "Reducing costs"


def test_usd_downgrade_annual_quotes_the_annual_price(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session, billing_cycle="annual", subscription_tier="growth")
    _login(tenant)
    resp = pg_client.post(DOWNGRADE, json={"tier": "professional"})
    assert resp.status_code == 200
    assert resp.json()["next_billing_amount"] == 40000
    assert _fresh(db_session, tenant).subscription_ends_at == _period_end(tenant, 365)


def test_usd_downgrade_validates_data_limits_first(pg_client, db_session, fw, monkeypatch):
    tenant = _usd_tenant(db_session)
    violation = ValidationViolation(
        field="knowledge_sources",
        current_value=15,
        allowed_value=10,
        difference=5,
        action_required="Delete 5 knowledge sources before downgrading",
    )
    monkeypatch.setattr(
        SubscriptionValidationService,
        "validate_tier_change",
        lambda self, tenant_id, tier: ValidationResult(valid=False, violations=[violation]),
    )
    _login(tenant)
    resp = pg_client.post(DOWNGRADE, json={"tier": "lite"})
    assert resp.status_code == 400
    assert resp.json()["detail"]["error"] == "data_exceeds_limits"
    assert fw.cancelled == []
    assert _fresh(db_session, tenant).provider_subscription_id == "4242"
    assert _history(db_session, tenant) == []


def test_usd_downgrade_provider_error_changes_nothing(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    fw.cancel_error = ProviderError("secret", status_code=500)
    _login(tenant)
    resp = pg_client.post(DOWNGRADE, json={"tier": "lite"})
    assert resp.status_code == 502
    assert resp.json()["detail"] == {"code": "provider_error", "message": "Payment provider error"}
    fresh = _fresh(db_session, tenant)
    assert fresh.provider_subscription_id == "4242"
    assert fresh.subscription_tier == "professional"
    assert _history(db_session, tenant) == []


def test_usd_downgrade_not_found_still_schedules_and_warns(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session, provider_subscription_id=None)
    _login(tenant)
    resp = pg_client.post(DOWNGRADE, json={"tier": "lite"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["checkout_required"] is True
    assert any("still being charged" in w for w in data["warnings"])
    meta = _history(db_session, tenant, "downgrade_scheduled")[0].event_metadata
    assert meta["provider_cancel"] == "not_found"


@pytest.mark.parametrize("target", ["trial", "growth", "professional"])
def test_usd_downgrade_rejects_a_non_lower_or_non_purchasable_target(
    pg_client, db_session, fw, target
):
    tenant = _usd_tenant(db_session)
    _login(tenant)
    resp = pg_client.post(DOWNGRADE, json={"tier": target})
    assert resp.status_code == 400
    assert fw.cancelled == []
    assert _fresh(db_session, tenant).provider_subscription_id == "4242"


def test_usd_downgrade_after_a_cancel_is_still_recorded(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    _login(tenant)
    assert pg_client.post(CANCEL, json={}).status_code == 200
    resp = pg_client.post(DOWNGRADE, json={"tier": "lite"})
    assert resp.status_code == 200
    assert resp.json()["checkout_required"] is True
    assert fw.cancelled == ["4242"]  # the provider is not called a second time
    assert len(_history(db_session, tenant, "downgrade_scheduled")) == 1


# ---- NGN / Paystack unchanged -------------------------------------------------------------


def _ngn_tenant(db, **kw):
    kw.setdefault("billing_currency", "NGN")
    return _tenant(db, **kw)


def test_ngn_cancel_unchanged(pg_client, db_session, fw):
    tenant = _ngn_tenant(db_session, billing_provider="paystack")
    starts = tenant.subscription_starts_at
    _login(tenant)
    body = {"reason": "Switching", "immediate": False}
    resp = pg_client.post(CANCEL, json=body)
    assert resp.status_code == 200, resp.text
    _capture("ngn_cancel_200", body, resp)
    data = resp.json()
    assert data["status"] == "active" and data["refund_eligible"] is False
    assert datetime.fromisoformat(data["ends_at"]) == starts + timedelta(days=30)
    assert data["message"].startswith("Subscription will be canceled on ")
    assert data["provider_cancel"] is None
    assert fw.cancelled == [] and fw.find_calls == []
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_ends_at == starts + timedelta(days=30)
    meta = _history(db_session, tenant, "cancellation")[0].event_metadata
    assert set(meta) == {"immediate", "ends_at"}


def test_ngn_cancel_immediate_unchanged(pg_client, db_session, fw):
    tenant = _ngn_tenant(db_session, billing_provider=None)
    _login(tenant)
    resp = pg_client.post(CANCEL, json={"immediate": True})
    assert resp.status_code == 200
    assert resp.json()["status"] == "canceled" and resp.json()["refund_eligible"] is True
    assert _fresh(db_session, tenant).subscription_status == "canceled"


def test_ngn_downgrade_unchanged(pg_client, db_session, fw, monkeypatch):
    tenant = _ngn_tenant(db_session, billing_provider="paystack")
    starts = tenant.subscription_starts_at
    db_session.add(
        PaymentTransaction(
            tenant_id=tenant.id,
            reference=f"luran_sub_{uuid4().hex[:8]}",
            amount=4_000_000,
            currency="NGN",
            status="success",
            tier="professional",
            billing_cycle="monthly",
            customer_email=EMAIL,
            customer_code="CUS_placeholder",
            authorization_code="AUTH_placeholder",
            subscription_code="SUB_old_placeholder",
        )
    )
    db_session.commit()
    created: list[dict] = []

    async def fake_create_subscription(self, customer_code, plan_code, authorization_code):
        created.append({"customer_code": customer_code, "plan_code": plan_code})
        return {"subscription_code": "SUB_new_placeholder"}

    monkeypatch.setattr(PaystackService, "create_subscription", fake_create_subscription)
    monkeypatch.setattr(PaystackService, "get_plan_code", lambda self, tier, cycle: "PLN_lite")
    _login(tenant)
    body = {"tier": "lite", "reason": "Cost"}
    resp = pg_client.post(DOWNGRADE, json=body)
    assert resp.status_code == 200, resp.text
    _capture("ngn_downgrade_200", body, resp)
    data = resp.json()
    assert data["new_tier"] == "lite" and data["previous_tier"] == "professional"
    assert data["next_billing_amount_kobo"] is not None and data["next_billing_amount_kobo"] > 0
    assert data["next_billing_amount"] == data["next_billing_amount_kobo"]
    assert data["next_billing_currency"] == "NGN"
    assert data["checkout_required"] is False and data["effective_at"] is None
    assert datetime.fromisoformat(data["next_billing_date"]) == starts + timedelta(days=30)
    assert created == [{"customer_code": "CUS_placeholder", "plan_code": "PLN_lite"}]
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_tier == "lite"  # immediate, as today
    assert fresh.subscription_status == "active"
    assert fw.cancelled == []
    history = _history(db_session, tenant, "downgrade")
    assert len(history) == 1 and history[0].event_metadata["immediate"] is True
    assert _history(db_session, tenant, "downgrade_scheduled") == []


def test_usd_branch_is_chosen_by_billing_provider_not_currency(pg_client, db_session, fw):
    """A tenant whose provider is Paystack never reaches the Flutterwave provider."""
    tenant = _ngn_tenant(db_session, billing_provider="paystack", billing_currency="USD")
    _login(tenant)
    assert pg_client.post(CANCEL, json={}).status_code == 200
    assert fw.cancelled == [] and fw.find_calls == []


# ---- fix round 1, item 1: re-buying once the period is over -------------------------------

INIT = "/api/v1/subscription/upgrade/initialize"


class FakeCheckoutProvider:
    def __init__(self, name, currency):
        self.name = name
        self.currency = currency

    async def initialize_subscription(self, **kw):
        return CheckoutSession(
            provider=self.name,
            authorization_url="https://checkout.example/pay/abc",
            reference=f"ref_{uuid4().hex[:10]}",
            amount=kw.get("amount_minor") or 1500,
            currency=self.currency,
        )


@pytest.fixture
def checkout_time(monkeypatch):
    """Controls ``checkout._utcnow``; USD routes to a fake Flutterwave, NGN to a fake Paystack."""
    clock = {"now": datetime.now(UTC)}
    monkeypatch.setattr(checkout, "_utcnow", lambda: clock["now"])
    monkeypatch.setattr(
        registry,
        "provider_for_currency",
        lambda currency, db: (
            FakeCheckoutProvider("flutterwave", "USD")
            if currency == "USD"
            else FakeCheckoutProvider("paystack", "NGN")
        ),
    )
    return clock


def _init(pg_client, tier, **extra):
    return pg_client.post(INIT, json={"tier": tier, "billing_cycle": "monthly", **extra})


def test_usd_scheduled_downgrade_target_can_be_bought_once_the_period_ends(
    pg_client, db_session, fw, checkout_time
):
    tenant = _usd_tenant(db_session)
    _login(tenant)
    data = pg_client.post(DOWNGRADE, json={"tier": "lite"}).json()
    effective_at = datetime.fromisoformat(data["effective_at"])
    # Before the period ends the tenant is still active on professional: still a downgrade.
    refused = _init(pg_client, "lite")
    assert refused.status_code == 400
    assert "downgrade flow" in refused.json()["detail"]
    # Status is still "active" with tier professional, but the period is over.
    checkout_time["now"] = effective_at + timedelta(minutes=1)
    assert _fresh(db_session, tenant).subscription_status == "active"
    resp = _init(pg_client, "lite")
    assert resp.status_code == 200, resp.text
    assert resp.json()["amount"] == 1500


def test_usd_cancelled_tenant_can_rebuy_the_same_tier_after_the_period(
    pg_client, db_session, fw, checkout_time
):
    tenant = _usd_tenant(db_session)
    _login(tenant)
    ends_at = datetime.fromisoformat(pg_client.post(CANCEL, json={}).json()["ends_at"])
    assert _init(pg_client, "professional").status_code == 400  # still inside the period
    checkout_time["now"] = ends_at + timedelta(minutes=1)
    resp = _init(pg_client, "professional")
    assert resp.status_code == 200, resp.text


def test_paystack_active_tenant_with_an_ended_period_is_still_refused(
    pg_client, db_session, checkout_time
):
    tenant = _ngn_tenant(
        db_session,
        billing_provider="paystack",
        subscription_ends_at=datetime.now(UTC) - timedelta(days=1),
    )
    _login(tenant)
    resp = _init(pg_client, "lite", checkout_country="NG")
    assert resp.status_code == 400
    assert "downgrade flow" in resp.json()["detail"]


# ---- fix round 1, item 2: cancel retry ----------------------------------------------------


def test_usd_cancel_error_but_subscription_already_cancelled_is_ok(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    starts = tenant.subscription_starts_at
    fw.cancel_error = ProviderError("already cancelled", status_code=400)
    fw.sub_status = "cancelled"
    _login(tenant)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 200, resp.text
    assert resp.json()["provider_cancel"] == "ok"
    assert fw.get_calls == ["4242"]
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_ends_at == starts + timedelta(days=30)
    assert fresh.provider_subscription_id is None
    assert _history(db_session, tenant, "cancellation")[0].event_metadata["provider_cancel"] == "ok"


def test_usd_cancel_error_and_subscription_still_active_is_502(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    before = tenant.subscription_ends_at
    fw.cancel_error = ProviderError("boom", status_code=500)
    fw.sub_status = "active"
    _login(tenant)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 502
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_ends_at == before and fresh.provider_subscription_id == "4242"
    assert _history(db_session, tenant) == []


@pytest.mark.parametrize("unknown", ["error", "no_status"])
def test_usd_cancel_error_and_unreadable_subscription_is_502(pg_client, db_session, fw, unknown):
    tenant = _usd_tenant(db_session)
    fw.cancel_error = ProviderError("boom", status_code=500)
    if unknown == "error":
        fw.get_error = ProviderError("down", status_code=503)
    else:
        fw.sub_status = None
    _login(tenant)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 502
    assert _fresh(db_session, tenant).provider_subscription_id == "4242"
    assert _history(db_session, tenant) == []


def test_usd_cancel_after_a_webhook_cancellation_is_idempotent(pg_client, db_session, fw):
    """Flutterwave already told us (subscription.cancelled): a later cancel does nothing."""
    tenant = _usd_tenant(db_session, provider_subscription_id=None)
    db_session.add(
        SubscriptionHistory(
            tenant_id=tenant.id,
            action="cancellation",
            previous_tier=tenant.subscription_tier,
            new_tier=tenant.subscription_tier,
            previous_status="active",
            new_status="active",
            changed_by_type="webhook",
            changed_by_name="Flutterwave Webhook",
            reason="Flutterwave subscription cancelled; access continues until the period ends",
            event_metadata={"subscription_ends_at": tenant.subscription_ends_at.isoformat()},
        )
    )
    db_session.commit()
    _login(tenant)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 200
    assert resp.json()["provider_cancel"] == "ok"
    assert fw.cancelled == [] and fw.find_calls == [] and fw.get_calls == []
    assert len(_history(db_session, tenant, "cancellation")) == 1


def test_usd_cancel_ignores_a_webhook_cancellation_of_an_earlier_period(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session, provider_subscription_id=None)
    row = SubscriptionHistory(
        tenant_id=tenant.id,
        action="cancellation",
        previous_tier="professional",
        new_tier="professional",
        previous_status="active",
        new_status="active",
        changed_by_type="webhook",
        changed_by_name="Flutterwave Webhook",
        reason="old",
        event_metadata={},
    )
    db_session.add(row)
    db_session.commit()
    # The tenant paid again since: the period moved after that cancellation.
    tenant.subscription_starts_at = datetime.now(UTC) + timedelta(seconds=5)
    db_session.commit()
    _login(tenant)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 200
    assert resp.json()["provider_cancel"] == "not_found"  # the lookup ran: not treated as done


# ---- fix round 1, item 4: the tenant changed during the provider call ---------------------


@pytest.mark.parametrize("change", ["subscription_id", "period"])
def test_usd_cancel_is_refused_when_a_checkout_settled_during_the_provider_call(
    pg_client, db_session, fw, change
):
    tenant = _usd_tenant(db_session)
    before = tenant.subscription_ends_at

    def meanwhile():
        row = db_session.get(Tenant, tenant.id)
        if change == "subscription_id":
            row.provider_subscription_id = "9001"
        else:
            row.subscription_starts_at = NOW
        db_session.commit()

    fw.cancel_hook = meanwhile
    _login(tenant)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 409
    assert resp.json()["detail"] == {
        "code": "subscription_changed",
        "message": (
            "Your subscription changed while we processed this request. "
            "Please review it and try again."
        ),
    }
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_ends_at == before
    assert _history(db_session, tenant) == []


def test_usd_downgrade_is_refused_when_the_tenant_changed_during_the_provider_call(
    pg_client, db_session, fw
):
    tenant = _usd_tenant(db_session)

    def meanwhile():
        row = db_session.get(Tenant, tenant.id)
        row.provider_subscription_id = "9001"
        db_session.commit()

    fw.cancel_hook = meanwhile
    _login(tenant)
    assert pg_client.post(DOWNGRADE, json={"tier": "lite"}).status_code == 409
    assert _history(db_session, tenant) == []


# ---- fix round 1, item 5: the quote is computed before the cancel commits ------------------


def test_usd_downgrade_prices_the_target_before_cancelling(pg_client, db_session, fw, monkeypatch):
    tenant = _usd_tenant(db_session)

    def boom(plan, currency, cycle):
        raise RuntimeError("catalog unreadable")

    monkeypatch.setattr(subscription_service_module, "plan_price_minor", boom)
    _login(tenant)
    resp = pg_client.post(DOWNGRADE, json={"tier": "lite"})
    assert resp.status_code == 500
    assert fw.cancelled == []  # nothing was cancelled at the provider
    fresh = _fresh(db_session, tenant)
    assert fresh.provider_subscription_id == "4242"
    assert _history(db_session, tenant) == []


# ---- fix wave B / G7: the history row names the user, never their e-mail --------------------


def _user_row(db, tenant, full_name):
    import hashlib

    from app.db.models.user import User

    email = f"ada-{uuid4().hex[:6]}@example.com"
    user = User(
        email=email,
        email_hash=hashlib.sha256(email.encode()).hexdigest(),
        hashed_password="x",
        full_name=full_name,
        role=UserRole.TENANT_ADMIN,
        tenant_id=tenant.id,
        is_active=True,
    )
    db.add(user)
    db.commit()
    return user


def _login_as(user):
    now = datetime.now(UTC)
    app.dependency_overrides[get_current_user] = lambda: UserResponse(
        id=user.id,
        tenant_id=user.tenant_id,
        email=EMAIL,
        full_name=user.full_name,
        role=UserRole.TENANT_ADMIN,
        is_active=True,
        created_at=now,
        updated_at=now,
    )


def test_usd_cancel_history_uses_the_users_full_name(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    user = _user_row(db_session, tenant, "Ada Lovelace")
    _login_as(user)
    assert pg_client.post(CANCEL, json={}).status_code == 200
    row = _history(db_session, tenant, "cancellation")[0]
    assert row.changed_by_name == "Ada Lovelace"
    assert row.changed_by_id == user.id


def test_platform_detail_of_a_usd_cancel_and_downgrade_carries_no_email(
    pg_client, db_session, fw, super_admin_token
):
    from app.utils.http_rate_limiter import platform_admin_rate_limit

    app.dependency_overrides[platform_admin_rate_limit] = lambda: None
    try:
        tenant = _usd_tenant(db_session, subscription_tier="growth")
        _login(tenant)  # a user that has no users row: neutral label
        assert pg_client.post(DOWNGRADE, json={"tier": "lite"}).status_code == 200
        assert _history(db_session, tenant, "downgrade_scheduled")
        auth = {"Authorization": f"Bearer {super_admin_token}"}
        resp = pg_client.get(f"/api/v1/platform/subscriptions/{tenant.id}", headers=auth)
        assert resp.status_code == 200, resp.text
        assert EMAIL not in resp.text
        names = {c["changed_by_name"] for c in resp.json()["recent_changes"]}
        assert names == {"Account owner"}
    finally:
        app.dependency_overrides.pop(platform_admin_rate_limit, None)
