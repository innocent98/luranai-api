"""Provider-routed checkout: /upgrade/initialize and /upgrade/verify (Postgres: row lock)."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.api.deps import get_current_user
from app.core.config import settings
from app.db.models.payment import PaymentTransaction
from app.db.models.subscription import SubscriptionHistory
from app.db.models.tenant import Tenant, TenantCapabilities
from app.db.models.user import UserRole
from app.main import app
from app.schemas.user import UserResponse
from app.services.billing import checkout, registry, settlement, upgrade_credit
from app.services.billing.providers.base import (
    InvalidReferenceError,
    ProviderError,
    VerifiedCharge,
)
from app.services.billing.providers.flutterwave import FlutterwaveProvider
from app.services.paystack_service import PaystackService
from app.services.webhook_handler_service import WebhookHandlerService
from app.utils.http_rate_limiter import payment_rate_limit

INIT = "/api/v1/subscription/upgrade/initialize"
VERIFY = "/api/v1/subscription/upgrade/verify"
NOW = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)


def _capture(name: str, request: dict, resp) -> None:
    """Write a real request/response pair to $CAPTURE_DIR (used for the FE guide)."""
    out = os.environ.get("CAPTURE_DIR")
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        pair = {"status_code": resp.status_code, "request": request, "response": resp.json()}
        (Path(out) / f"{name}.json").write_text(json.dumps(pair, indent=2))


@pytest.fixture(autouse=True)
def _cfg(monkeypatch):
    app.dependency_overrides[payment_rate_limit] = lambda: None
    monkeypatch.setattr(settings, "BILLING_PROVIDER_NGN", "paystack")
    monkeypatch.setattr(settings, "BILLING_PROVIDER_USD", "flutterwave")
    monkeypatch.setattr(settings, "FLUTTERWAVE_SECRET_KEY", "FLWSECK_TEST-placeholder")
    for tier in ("LITE", "PROFESSIONAL", "GROWTH"):
        for cycle in ("MONTHLY", "ANNUAL"):
            monkeypatch.setattr(settings, f"FLUTTERWAVE_PLAN_{tier}_{cycle}", "111")
    monkeypatch.setattr(checkout, "_utcnow", lambda: NOW)
    yield
    app.dependency_overrides.pop(payment_rate_limit, None)


def _tenant(db, **kw):
    kw.setdefault("subscription_tier", "trial")
    kw.setdefault("subscription_status", "trial_expired")
    tenant = Tenant(
        name=f"t-{uuid4().hex[:8]}",
        display_name="Checkout Test",
        api_key_hash="dummy",
        **kw,
    )
    db.add(tenant)
    db.flush()
    db.add(TenantCapabilities(tenant_id=tenant.id))
    db.commit()
    return tenant


def _login(tenant, email="owner@example.com"):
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


def _fw_transport(sent: list):
    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(
            200, json={"status": "success", "data": {"link": "https://checkout.example/pay/abc"}}
        )

    return httpx.MockTransport(handler)


@pytest.fixture
def fw_sent(monkeypatch):
    """USD routes to a real FlutterwaveProvider over a mock transport; records request bodies."""
    sent: list = []

    def fake(currency, db):
        if currency == "USD":
            return FlutterwaveProvider(db, transport=_fw_transport(sent))
        return registry.get_provider(settings.BILLING_PROVIDER_NGN, db)

    monkeypatch.setattr(registry, "provider_for_currency", fake)
    return sent


def _mock_paystack(monkeypatch, amount=1_500_000):
    mock = AsyncMock(
        return_value={
            "authorization_url": "https://checkout.paystack.com/abc",
            "access_code": "ACCESS_placeholder",
            "reference": f"luran_sub_{uuid4().hex[:8]}",
            "amount": amount,
            "currency": "NGN",
        }
    )
    monkeypatch.setattr(PaystackService, "initialize_subscription", mock)
    return mock


def _rows(db, tenant):
    db.expire_all()
    return list(
        db.execute(
            select(PaymentTransaction).where(PaymentTransaction.tenant_id == tenant.id)
        ).scalars()
    )


# ---- initialize ---------------------------------------------------------------------------


def test_initialize_ngn_unchanged(pg_client, db_session, monkeypatch):
    """A legacy (NULL-currency) tenant in Nigeria gets today's Paystack flow, byte for byte.

    The request sends ``checkout_country="NG"``: since the owner ruling "default to USD"
    (spec §16) a missing country no longer keeps a legacy tenant on Naira.
    """
    mock = _mock_paystack(monkeypatch)
    tenant = _tenant(db_session, subscription_status="trialing", billing_currency=None)
    _login(tenant)
    resp = pg_client.post(
        INIT, json={"tier": "lite", "billing_cycle": "monthly", "checkout_country": "NG"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["currency"] == "NGN"
    assert body["provider"] == "paystack"
    assert body["amount"] == 1_500_000
    assert body["access_code"] == "ACCESS_placeholder"
    assert set(body) == {
        "authorization_url",
        "access_code",
        "reference",
        "amount",
        "currency",
        "provider",
    }
    mock.assert_awaited_once()
    (row,) = _rows(db_session, tenant)
    assert (row.currency, row.provider, row.amount) == ("NGN", "paystack", 1_500_000)


def test_initialize_trial_ng_country_uses_ngn_paystack(pg_client, db_session, monkeypatch):
    _mock_paystack(monkeypatch)
    tenant = _tenant(db_session, subscription_status="trialing", billing_currency="USD")
    _login(tenant)
    body = pg_client.post(
        INIT, json={"tier": "lite", "billing_cycle": "monthly", "checkout_country": "ng"}
    ).json()
    assert (body["currency"], body["provider"]) == ("NGN", "paystack")


def test_initialize_trial_no_country_uses_usd(pg_client, db_session, fw_sent):
    tenant = _tenant(db_session, subscription_status="trialing", billing_currency="USD")
    _login(tenant)
    resp = pg_client.post(INIT, json={"tier": "lite", "billing_cycle": "monthly"})
    assert resp.status_code == 200, resp.text
    assert (resp.json()["currency"], resp.json()["provider"]) == ("USD", "flutterwave")


def test_initialize_trial_ngn_currency_no_country_uses_usd(pg_client, db_session, fw_sent):
    """Owner ruling 2026-11-08: no usable country and no active paid sub means USD."""
    tenant = _tenant(db_session, subscription_status="trialing", billing_currency="NGN")
    _login(tenant)
    resp = pg_client.post(INIT, json={"tier": "lite", "billing_cycle": "monthly"})
    assert resp.status_code == 200, resp.text
    assert (resp.json()["currency"], resp.json()["provider"]) == ("USD", "flutterwave")


@pytest.mark.parametrize("country", [None, "", "  ", "N", "NGA", "12", "ß", "N1"])
def test_initialize_legacy_null_currency_no_usable_country_defaults_to_usd(
    pg_client, db_session, fw_sent, country
):
    """Intended since the owner ruling: a legacy NULL-currency tenant with no active paid
    subscription and no usable country is checked out in USD, not kept on Naira."""
    tenant = _tenant(db_session, subscription_status="trialing", billing_currency=None)
    _login(tenant)
    request = {"tier": "lite", "billing_cycle": "monthly"}
    if country is not None:
        request["checkout_country"] = country
    resp = pg_client.post(INIT, json=request)
    assert resp.status_code == 200, resp.text
    assert (resp.json()["currency"], resp.json()["provider"]) == ("USD", "flutterwave")


def test_initialize_active_ngn_tenant_no_country_stays_ngn(pg_client, db_session, monkeypatch):
    """Soft lock unchanged: an active paid NGN subscription keeps Naira without a country."""
    _mock_paystack(monkeypatch, amount=4_000_000)
    tenant = _tenant(
        db_session,
        subscription_tier="lite",
        subscription_status="active",
        billing_currency="NGN",
        billing_provider="paystack",
        subscription_ends_at=NOW + timedelta(days=10),
    )
    _login(tenant)
    body = pg_client.post(INIT, json={"tier": "professional", "billing_cycle": "monthly"}).json()
    assert (body["currency"], body["provider"]) == ("NGN", "paystack")


def test_initialize_active_ngn_tenant_abroad_stays_ngn(pg_client, db_session, monkeypatch):
    _mock_paystack(monkeypatch, amount=4_000_000)
    tenant = _tenant(
        db_session,
        subscription_tier="lite",
        subscription_status="active",
        billing_currency="NGN",
        billing_provider="paystack",
        subscription_ends_at=NOW + timedelta(days=10),
    )
    _login(tenant)
    body = pg_client.post(
        INIT, json={"tier": "professional", "billing_cycle": "monthly", "checkout_country": "GB"}
    ).json()
    assert (body["currency"], body["provider"]) == ("NGN", "paystack")


def test_initialize_lapsed_ngn_tenant_abroad_gets_usd(pg_client, db_session, fw_sent):
    tenant = _tenant(
        db_session,
        subscription_tier="lite",
        subscription_status="canceled",
        billing_currency="NGN",
        billing_provider="paystack",
        subscription_ends_at=NOW - timedelta(days=2),
    )
    _login(tenant)
    resp = pg_client.post(
        INIT, json={"tier": "lite", "billing_cycle": "monthly", "checkout_country": "GB"}
    )
    assert resp.status_code == 200, resp.text
    assert (resp.json()["currency"], resp.json()["provider"]) == ("USD", "flutterwave")


def test_initialize_usd_disabled_503(pg_client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "BILLING_PROVIDER_USD", None)
    tenant = _tenant(db_session, subscription_status="trialing", billing_currency="USD")
    _login(tenant)
    request = {"tier": "lite", "billing_cycle": "monthly", "checkout_country": "GB"}
    resp = pg_client.post(INIT, json=request)
    assert resp.status_code == 503
    assert resp.json()["detail"] == {
        "code": "checkout_unavailable",
        "message": "Card checkout in this currency is not available yet. Please contact us.",
    }
    assert _rows(db_session, tenant) == []
    _capture("initialize_503_checkout_unavailable", request, resp)


def test_initialize_usd_trial_full_price(pg_client, db_session, fw_sent):
    tenant = _tenant(db_session, subscription_status="trialing", billing_currency="USD")
    _login(tenant)
    request = {"tier": "lite", "billing_cycle": "monthly", "checkout_country": "GB"}
    resp = pg_client.post(INIT, json=request)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["access_code"] is None
    assert body["amount"] == 1500
    assert body["reference"].startswith(f"luran_usd_{tenant.id.hex[:8]}_")
    assert len(fw_sent) == 1
    assert fw_sent[0]["amount"] == "15.00"
    assert fw_sent[0]["currency"] == "USD"
    assert fw_sent[0]["tx_ref"] == body["reference"]
    (row,) = _rows(db_session, tenant)
    assert (row.currency, row.provider, row.amount) == ("USD", "flutterwave", 1500)
    assert (row.tier, row.billing_cycle, row.status) == ("lite", "monthly", "pending")
    _capture("initialize_usd", request, resp)


def test_initialize_usd_upgrade_applies_credit(pg_client, db_session, fw_sent):
    tenant = _tenant(
        db_session,
        subscription_tier="lite",
        subscription_status="active",
        billing_cycle="monthly",
        billing_currency="USD",
        billing_provider="flutterwave",
        provider_subscription_id="4242",
        subscription_starts_at=NOW - timedelta(days=15),
        subscription_ends_at=NOW + timedelta(days=18),
    )
    _login(tenant)
    resp = pg_client.post(
        INIT, json={"tier": "professional", "billing_cycle": "monthly", "checkout_country": "NG"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["amount"] == 4000 - 750 == 3250
    assert fw_sent[0]["amount"] == "32.50"
    (row,) = _rows(db_session, tenant)
    assert row.amount == 3250
    assert row.paystack_data == row.billing_meta  # non-PII rollback mirror (old code reads it)
    assert row.billing_meta == {
        "upgrade_credit_minor": 750,
        "credit_period_start": (NOW - timedelta(days=15)).isoformat(),
        "credit_old_subscription_id": "4242",
        "credit_created_at": NOW.isoformat(),
    }


def test_initialize_lower_tier_active_refused(pg_client, db_session, fw_sent):
    tenant = _tenant(
        db_session,
        subscription_tier="professional",
        subscription_status="active",
        billing_currency="USD",
        billing_provider="flutterwave",
        subscription_ends_at=NOW + timedelta(days=10),
    )
    _login(tenant)
    resp = pg_client.post(INIT, json={"tier": "lite", "billing_cycle": "monthly"})
    assert resp.status_code == 400
    assert "downgrade flow" in resp.json()["detail"]
    assert fw_sent == []


def test_initialize_lower_tier_after_lapse_allowed(pg_client, db_session, fw_sent):
    tenant = _tenant(
        db_session,
        subscription_tier="professional",
        subscription_status="canceled",
        billing_currency="USD",
        billing_provider="flutterwave",
        subscription_ends_at=NOW - timedelta(days=1),
    )
    _login(tenant)
    resp = pg_client.post(INIT, json={"tier": "lite", "billing_cycle": "monthly"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["amount"] == 1500  # no credit once the period is over


def test_initialize_provider_error_is_502(pg_client, db_session, monkeypatch):
    class Boom:
        async def initialize_subscription(self, **kw):
            raise ProviderError("secret detail", status_code=500)

    monkeypatch.setattr(registry, "provider_for_currency", lambda c, db: Boom())
    tenant = _tenant(db_session, subscription_status="trialing", billing_currency="USD")
    _login(tenant)
    resp = pg_client.post(INIT, json={"tier": "lite", "billing_cycle": "monthly"})
    assert resp.status_code == 502
    assert resp.json()["detail"] == {"code": "provider_error", "message": "Payment provider error"}


# ---- verify -------------------------------------------------------------------------------


class FakeFlutterwave:
    name = "flutterwave"

    def __init__(self):
        self.charge: VerifiedCharge | None = None
        self.verified: list[str] = []
        self.cancelled: list[str] = []
        self.cancel_error: Exception | None = None
        self.find_error: Exception | None = None
        self.find_calls: list[tuple] = []
        self.new_subscription_id: str | None = "9001"

    async def verify(self, transaction_id):
        self.verified.append(transaction_id)
        return self.charge

    async def cancel(self, subscription_id, *, email_token=None):
        if self.cancel_error:
            raise self.cancel_error
        self.cancelled.append(subscription_id)

    def plan_id(self, tier, billing_cycle):
        return "111"

    async def find_subscription_id(self, email, plan_id):
        self.find_calls.append((email, plan_id))
        if self.find_error:
            raise self.find_error
        return self.new_subscription_id


@pytest.fixture
def fw(monkeypatch):
    fake = FakeFlutterwave()
    monkeypatch.setattr(
        registry, "get_provider", lambda name, db: fake if name == "flutterwave" else None
    )
    return fake


def _pending(db, tenant, *, tier="lite", amount=1500, reference=None, credit=None):
    tx = PaymentTransaction(
        tenant_id=tenant.id,
        reference=reference or f"luran_usd_{uuid4().hex[:12]}",
        amount=amount,
        currency="USD",
        provider="flutterwave",
        tier=tier,
        billing_cycle="monthly",
        status="pending",
        customer_email="owner@example.com",
        billing_meta=upgrade_credit.credit_metadata(credit, tenant, NOW) if credit else None,
    )
    db.add(tx)
    db.commit()
    return tx


def _charge(tx, **over):
    base = {
        "provider": "flutterwave",
        "transaction_id": "7001",
        "reference": tx.reference,
        "status": "success",
        "amount": tx.amount,
        "currency": "USD",
        "customer_email": "owner@example.com",
        "card_country": "US",
        "paid_at": NOW,
        "raw": {},
    }
    base.update(over)
    return VerifiedCharge(**base)


def _usd_tenant(db, **kw):
    return _tenant(db, billing_currency="USD", **kw)


def _history(db, reference):
    db.expire_all()
    return list(
        db.execute(
            select(SubscriptionHistory).where(SubscriptionHistory.payment_reference == reference)
        ).scalars()
    )


def test_verify_flutterwave_settles_once(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charge = _charge(tx)
    _login(tenant)
    request = {"reference": tx.reference, "transaction_id": "7001"}

    first = pg_client.post(VERIFY, json=request)
    assert first.status_code == 200, first.text
    _capture("verify_flutterwave_success", request, first)
    body = first.json()
    assert body["status"] == "success"
    assert (body["provider"], body["tier"], body["billing_cycle"]) == (
        "flutterwave",
        "lite",
        "monthly",
    )
    assert (body["amount"], body["currency"]) == (1500, "USD")

    second = pg_client.post(VERIFY, json=request)
    assert second.status_code == 200
    assert second.json()["status"] == "success"

    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.subscription_tier == "lite"
    assert refreshed.subscription_status == "active"
    assert refreshed.billing_provider == "flutterwave"
    assert refreshed.provider_subscription_id == "9001"
    rows = _history(db_session, tx.reference)
    assert len(rows) == 1
    assert "upgrade_credit_minor" not in rows[0].event_metadata
    assert fw.verified == ["7001"]  # the replay never re-hit the provider


def _assert_rejected(pg_client, db_session, fw, over, capture=None, row_status="failed"):
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charge = _charge(tx, **over)
    _login(tenant)
    request = {"reference": tx.reference, "transaction_id": "7001"}
    resp = pg_client.post(VERIFY, json=request)
    assert resp.status_code == 409
    assert resp.json()["detail"] == {
        "code": "payment_mismatch",
        "message": (
            "This payment does not match the checkout. You have not been upgraded; "
            "contact support if you were charged."
        ),
    }
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_tier == "trial"
    row = db_session.get(PaymentTransaction, tx.id)
    assert row.status == row_status
    if row_status == "failed":
        assert row.error_message
    else:
        assert row.error_message is None
    assert _history(db_session, tx.reference) == []
    if capture:
        _capture(capture, request, resp)
    return tenant, tx


def test_verify_rejects_amount_mismatch(pg_client, db_session, fw):
    _assert_rejected(pg_client, db_session, fw, {"amount": 1400}, "verify_409_payment_mismatch")


def test_verify_rejects_currency_mismatch(pg_client, db_session, fw):
    _assert_rejected(pg_client, db_session, fw, {"currency": "NGN"})


def test_verify_rejects_tx_ref_mismatch(pg_client, db_session, fw):
    """A foreign tx_ref answers 409 but never poisons the payable checkout."""
    _assert_rejected(
        pg_client,
        db_session,
        fw,
        {"reference": "someone-elses-tx-ref"},
        row_status="pending",
    )


def test_verify_rejects_failed_charge(pg_client, db_session, fw):
    """A declined attempt answers 409 but the row stays pending (the customer can retry)."""
    _assert_rejected(pg_client, db_session, fw, {"status": "failed"}, row_status="pending")


def test_verify_pending_charge_leaves_row_pending(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charge = _charge(tx, status="pending")
    _login(tenant)
    resp = pg_client.post(VERIFY, json={"reference": tx.reference, "transaction_id": "7001"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "pending"
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, tx.id).status == "pending"


def test_verify_other_tenants_reference_403(pg_client, db_session, fw):
    owner = _usd_tenant(db_session)
    tx = _pending(db_session, owner)
    fw.charge = _charge(tx)
    _login(_usd_tenant(db_session))
    resp = pg_client.post(VERIFY, json={"reference": tx.reference, "transaction_id": "7001"})
    assert resp.status_code == 403
    assert fw.verified == []


def test_verify_unknown_reference_404(pg_client, db_session, fw):
    _login(_usd_tenant(db_session))
    resp = pg_client.post(VERIFY, json={"reference": "nope", "transaction_id": "7001"})
    assert resp.status_code == 404


@pytest.mark.parametrize("bad", [None, "", "abc", "12 3", "١٢", "1" * 21])
def test_verify_invalid_transaction_id_400(pg_client, db_session, fw, bad):
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)
    _login(tenant)
    resp = pg_client.post(VERIFY, json={"reference": tx.reference, "transaction_id": bad})
    assert resp.status_code == 400
    assert resp.json()["detail"] == {
        "code": "invalid_transaction",
        "message": "Invalid transaction reference",
    }
    assert fw.verified == []


def test_verify_provider_error_is_502_and_row_stays_pending(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)

    async def boom(_):
        raise ProviderError("upstream said: secret", status_code=503)

    fw.verify = boom
    _login(tenant)
    resp = pg_client.post(VERIFY, json={"reference": tx.reference, "transaction_id": "7001"})
    assert resp.status_code == 502
    assert resp.json()["detail"] == {"code": "provider_error", "message": "Payment provider error"}
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, tx.id).status == "pending"


def test_verify_settle_provider_error_is_502_and_retryable(pg_client, db_session, fw, monkeypatch):
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charge = _charge(tx)
    real = checkout.settle_successful_charge

    def flaky(*a, **k):
        raise ProviderError("down")

    monkeypatch.setattr(checkout, "settle_successful_charge", flaky)
    _login(tenant)
    request = {"reference": tx.reference, "transaction_id": "7001"}
    assert pg_client.post(VERIFY, json=request).status_code == 502
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, tx.id).status == "pending"
    assert db_session.get(Tenant, tenant.id).subscription_tier == "trial"

    monkeypatch.setattr(checkout, "settle_successful_charge", real)
    assert pg_client.post(VERIFY, json=request).status_code == 200


def test_verify_settle_failure_is_500_generic_and_row_pending(
    pg_client, db_session, fw, monkeypatch
):
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charge = _charge(tx)

    def explode(db, transaction, charge, *, actor_name):
        transaction.status = "success"  # partial write that must not survive
        raise RuntimeError("secret internals")

    monkeypatch.setattr(checkout, "settle_successful_charge", explode)
    _login(tenant)
    resp = pg_client.post(VERIFY, json={"reference": tx.reference, "transaction_id": "7001"})
    assert resp.status_code == 500
    assert "secret" not in resp.text
    assert resp.json()["detail"]["code"] == "settlement_failed"
    db_session.expire_all()
    row = db_session.get(PaymentTransaction, tx.id)
    assert row.status == "pending"
    assert row.error_message == checkout.SETTLE_ERROR
    assert db_session.get(Tenant, tenant.id).subscription_tier == "trial"


def test_upgrade_cancels_old_flutterwave_subscription_after_verify(pg_client, db_session, fw):
    tenant = _usd_tenant(
        db_session,
        subscription_tier="lite",
        subscription_status="active",
        billing_cycle="monthly",
        billing_provider="flutterwave",
        provider_subscription_id="4242",
        subscription_starts_at=NOW - timedelta(days=15),
        subscription_ends_at=NOW + timedelta(days=18),
    )
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx)
    _login(tenant)

    # A refused paid charge never cancels the tenant's current subscription ("4242"); only the
    # newly enrolled one ("9001") is cancelled.
    fw.charge = _charge(tx, amount=1)
    assert (
        pg_client.post(
            VERIFY, json={"reference": tx.reference, "transaction_id": "7001"}
        ).status_code
        == 409
    )
    assert fw.cancelled == ["9001"]
    fw.cancelled.clear()

    tx2 = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx2)
    resp = pg_client.post(VERIFY, json={"reference": tx2.reference, "transaction_id": "7001"})
    assert resp.status_code == 200, resp.text
    assert fw.cancelled == ["4242"]
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.subscription_tier == "professional"
    assert refreshed.provider_subscription_id == "9001"
    assert _history(db_session, tx2.reference)[0].event_metadata["old_subscription_cancel"] == "ok"


def test_cancel_failure_does_not_undo_the_upgrade(pg_client, db_session, fw):
    tenant = _usd_tenant(
        db_session,
        subscription_tier="lite",
        subscription_status="active",
        billing_provider="flutterwave",
        provider_subscription_id="4242",
    )
    tx = _pending(db_session, tenant, tier="professional", amount=4000)
    fw.charge = _charge(tx)
    fw.cancel_error = ProviderError("nope")
    fw.new_subscription_id = None
    _login(tenant)
    resp = pg_client.post(VERIFY, json={"reference": tx.reference, "transaction_id": "7001"})
    assert resp.status_code == 200
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.subscription_tier == "professional"
    assert refreshed.provider_subscription_id == "4242"  # still ours to cancel later
    assert _history(db_session, tx.reference)[0].event_metadata["old_subscription_cancel"] == (
        "failed"
    )


def test_paystack_subscription_id_is_never_cancelled_on_flutterwave(pg_client, db_session, fw):
    tenant = _usd_tenant(
        db_session,
        subscription_tier="lite",
        subscription_status="canceled",
        billing_provider="paystack",
        provider_subscription_id="SUB_paystackcode",
    )
    tx = _pending(db_session, tenant, tier="lite")
    fw.charge = _charge(tx)
    _login(tenant)
    assert (
        pg_client.post(
            VERIFY, json={"reference": tx.reference, "transaction_id": "7001"}
        ).status_code
        == 200
    )
    assert fw.cancelled == []


def test_verify_paystack_reference_keeps_todays_flow(pg_client, db_session, monkeypatch):
    tenant = _tenant(db_session, subscription_status="trialing")
    tx = PaymentTransaction(
        tenant_id=tenant.id,
        reference=f"luran_sub_{uuid4().hex[:8]}",
        amount=1_500_000,
        currency="NGN",
        provider="paystack",
        tier="lite",
        billing_cycle="monthly",
        status="pending",
    )
    db_session.add(tx)
    db_session.commit()
    monkeypatch.setattr(
        PaystackService,
        "verify_transaction",
        AsyncMock(
            return_value={
                "status": "success",
                "reference": tx.reference,
                "amount": 1_500_000,
                "currency": "NGN",
                "paid_at": "2026-11-08T12:00:00.000Z",
                "channel": "card",
                "customer_email": "owner@example.com",
            }
        ),
    )
    _login(tenant)
    resp = pg_client.post(VERIFY, json={"reference": tx.reference})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "success"
    assert body["channel"] == "card"
    assert body["provider"] == "paystack"
    assert body["paid_at"].startswith("2026-11-08T12:00:00")
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_tier == "trial"  # webhook settles
    assert db_session.get(PaymentTransaction, tx.id).status == "pending"


# ---- stale upgrade credit ---------------------------------------------------------------


def _credited_tenant(db, **kw):
    kw.setdefault("subscription_tier", "lite")
    kw.setdefault("subscription_status", "active")
    kw.setdefault("billing_cycle", "monthly")
    kw.setdefault("billing_provider", "flutterwave")
    kw.setdefault("provider_subscription_id", "4242")
    kw.setdefault("subscription_starts_at", NOW - timedelta(days=15))
    kw.setdefault("subscription_ends_at", NOW + timedelta(days=18))
    return _usd_tenant(db, **kw)


def _verify(pg_client, tx):
    return pg_client.post(VERIFY, json={"reference": tx.reference, "transaction_id": "7001"})


def _assert_credit_rejected(pg_client, db_session, fw, tenant, tx):
    resp = _verify(pg_client, tx)
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "payment_mismatch"
    assert resp.json()["detail"]["message"] == (
        "This payment does not match the checkout. You have not been upgraded; "
        "contact support if you were charged."
    )
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.subscription_tier == "lite"
    row = db_session.get(PaymentTransaction, tx.id)
    assert row.status == "failed"
    assert row.error_message == "Upgrade credit no longer valid; contact support"
    assert _history(db_session, tx.reference) == []
    # The refused charge enrolled a new subscription: it is cancelled, the tenant's is not.
    assert fw.cancelled == ["9001"]


def test_verify_rejects_credit_when_period_moved(pg_client, db_session, fw):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx)
    # The old period rolled over after the credited checkout was opened.
    tenant.subscription_starts_at = NOW - timedelta(days=1)
    db_session.commit()
    _login(tenant)
    _assert_credit_rejected(pg_client, db_session, fw, tenant, tx)


def test_verify_rejects_credit_when_old_subscription_changed(pg_client, db_session, fw):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx)
    tenant.provider_subscription_id = "9999"
    db_session.commit()
    _login(tenant)
    _assert_credit_rejected(pg_client, db_session, fw, tenant, tx)


def test_verify_rejects_credit_when_tenant_no_longer_active(pg_client, db_session, fw):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx)
    tenant.subscription_status = "canceled"
    db_session.commit()
    _login(tenant)
    resp = _verify(pg_client, tx)
    assert resp.status_code == 409
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_tier == "lite"
    assert db_session.get(PaymentTransaction, tx.id).status == "failed"


def test_verify_rejects_credit_paid_after_one_hour(pg_client, db_session, fw, monkeypatch):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    paid_at = NOW + upgrade_credit.CREDIT_VALIDITY + timedelta(seconds=1)
    fw.charge = _charge(tx, paid_at=paid_at)
    monkeypatch.setattr(checkout, "_utcnow", lambda: paid_at)
    _login(tenant)
    _assert_credit_rejected(pg_client, db_session, fw, tenant, tx)


def test_credit_expiry_is_judged_at_payment_time_not_verify_time(
    pg_client, db_session, fw, monkeypatch
):
    """Paid at minute 59, verified at minute 61 (slow redirect / retry): the credit stands."""
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx, paid_at=NOW + timedelta(minutes=59))
    monkeypatch.setattr(checkout, "_utcnow", lambda: NOW + timedelta(minutes=61))
    _login(tenant)
    resp = _verify(pg_client, tx)
    assert resp.status_code == 200, resp.text
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_tier == "professional"
    (history,) = _history(db_session, tx.reference)
    assert history.event_metadata["upgrade_credit_minor"] == 750


def test_credit_without_paid_at_is_judged_at_verify_time(pg_client, db_session, fw, monkeypatch):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx, paid_at=None)
    monkeypatch.setattr(checkout, "_utcnow", lambda: NOW + timedelta(minutes=61))
    _login(tenant)
    _assert_credit_rejected(pg_client, db_session, fw, tenant, tx)


def test_verify_settles_credit_within_the_hour(pg_client, db_session, fw, monkeypatch):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx, paid_at=NOW + timedelta(minutes=59))
    monkeypatch.setattr(checkout, "_utcnow", lambda: NOW + timedelta(minutes=59))
    _login(tenant)
    resp = _verify(pg_client, tx)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "success"
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_tier == "professional"
    (history,) = _history(db_session, tx.reference)
    assert history.event_metadata["upgrade_credit_minor"] == 750
    assert fw.cancelled == ["4242"]


def test_settlement_voids_other_credited_pending_rows_only(pg_client, db_session, fw):
    tenant = _credited_tenant(db_session)
    winner = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    loser = _pending(db_session, tenant, tier="growth", amount=6250, credit=750)
    plain = _pending(db_session, tenant, tier="growth", amount=7000)  # no credit
    fw.charge = _charge(winner)
    _login(tenant)
    assert _verify(pg_client, winner).status_code == 200

    db_session.expire_all()
    assert db_session.get(PaymentTransaction, winner.id).status == "success"
    voided = db_session.get(PaymentTransaction, loser.id)
    assert (voided.status, voided.error_message) == ("failed", "Superseded by a settled checkout")
    assert db_session.get(PaymentTransaction, plain.id).status == "pending"

    # The voided checkout's link is paid later: it is a mismatch, never an upgrade.
    fw.charge = _charge(loser, transaction_id="7002")
    resp = pg_client.post(VERIFY, json={"reference": loser.reference, "transaction_id": "7002"})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "payment_mismatch"
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_tier == "professional"
    assert db_session.get(PaymentTransaction, loser.id).status == "failed"
    assert _history(db_session, loser.reference) == []


def test_failed_settlement_does_not_void_other_rows(pg_client, db_session, fw, monkeypatch):
    tenant = _credited_tenant(db_session)
    winner = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    other = _pending(db_session, tenant, tier="growth", amount=6250, credit=750)
    fw.charge = _charge(winner)

    def explode(db, transaction, charge, *, actor_name):
        raise RuntimeError("boom")

    monkeypatch.setattr(checkout, "settle_successful_charge", explode)
    _login(tenant)
    assert _verify(pg_client, winner).status_code == 500
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, other.id).status == "pending"


# ---- refused paid charge: cancel the newly enrolled subscription -------------------------


def _stale(db_session, tenant):
    """Move the tenant's period so a credited checkout is stale."""
    tenant.subscription_starts_at = NOW - timedelta(days=1)
    db_session.commit()


def test_refused_paid_charge_cancels_the_new_subscription_not_the_old(pg_client, db_session, fw):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx)
    _stale(db_session, tenant)
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 409
    assert fw.find_calls == [("owner@example.com", "111")]
    assert fw.cancelled == ["9001"]
    assert "4242" not in fw.cancelled


def test_refusal_never_cancels_the_tenants_current_subscription(pg_client, db_session, fw):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx)
    fw.new_subscription_id = "4242"  # the lookup resolves to the tenant's own subscription
    _stale(db_session, tenant)
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 409
    assert fw.cancelled == []


def test_refusal_never_cancels_the_subscription_recorded_in_the_credit(pg_client, db_session, fw):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx)
    fw.new_subscription_id = "4242"
    tenant.provider_subscription_id = "9999"  # moved on, but "4242" was the old one
    db_session.commit()
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 409
    assert fw.cancelled == []


def test_amount_mismatch_on_a_paid_charge_cancels_the_new_subscription(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charge = _charge(tx, amount=1400)
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 409
    assert fw.cancelled == ["9001"]
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, tx.id).status == "failed"


def test_reference_mismatch_never_cancels_anything(pg_client, db_session, fw):
    """The charge is not ours (another tx_ref), so its customer's subscription is not ours."""
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charge = _charge(tx, reference="someone-elses-tx-ref", customer_email="victim@example.com")
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 409
    assert fw.find_calls == []
    assert fw.cancelled == []


def test_failed_charge_cancels_nothing(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charge = _charge(tx, status="failed")
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 409
    assert fw.find_calls == []
    assert fw.cancelled == []


def test_pending_charge_cancels_nothing(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charge = _charge(tx, status="pending")
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 200
    assert fw.find_calls == []
    assert fw.cancelled == []


@pytest.mark.parametrize("which", ["cancel", "find"])
def test_refusal_cleanup_failure_is_swallowed(pg_client, db_session, fw, which):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx)
    if which == "cancel":
        fw.cancel_error = ProviderError("nope")
    else:
        fw.find_error = ProviderError("nope")
    _stale(db_session, tenant)
    _login(tenant)
    resp = _verify(pg_client, tx)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "payment_mismatch"
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, tx.id).status == "failed"
    assert db_session.get(Tenant, tenant.id).subscription_tier == "lite"


def test_refusal_logs_ids_only(pg_client, db_session, fw):
    from loguru import logger

    messages: list[str] = []
    sink = logger.add(lambda m: messages.append(str(m)), level="ERROR")
    try:
        tenant = _credited_tenant(db_session)
        tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
        fw.charge = _charge(tx, transaction_id="7001")
        _stale(db_session, tenant)
        _login(tenant)
        assert _verify(pg_client, tx).status_code == 409
    finally:
        logger.remove(sink)
    text = "\n".join(messages)
    assert str(tenant.id) in text and str(tx.id) in text and "7001" in text
    assert "owner@example.com" not in text


# ---- credit marker is written with the row -----------------------------------------------


def test_credited_checkout_row_is_created_with_its_marker(
    pg_client, db_session, fw_sent, monkeypatch
):
    seen: list[dict | None] = []
    real = WebhookHandlerService.create_transaction

    def spy(self, *args, **kwargs):
        tx = real(self, *args, **kwargs)
        seen.append(dict(tx.billing_meta) if tx.billing_meta else None)  # state at creation
        return tx

    monkeypatch.setattr(WebhookHandlerService, "create_transaction", spy)
    tenant = _credited_tenant(db_session)
    _login(tenant)
    resp = pg_client.post(
        INIT, json={"tier": "professional", "billing_cycle": "monthly", "checkout_country": "NG"}
    )
    assert resp.status_code == 200, resp.text
    (data,) = seen
    assert data is not None
    assert data["upgrade_credit_minor"] == 750
    assert data["credit_old_subscription_id"] == "4242"
    assert set(data) == {
        "upgrade_credit_minor",
        "credit_period_start",
        "credit_old_subscription_id",
        "credit_created_at",
    }


def test_uncredited_checkout_row_has_no_marker(pg_client, db_session, fw_sent):
    tenant = _usd_tenant(db_session, subscription_status="trialing")
    _login(tenant)
    assert (
        pg_client.post(INIT, json={"tier": "lite", "billing_cycle": "monthly"}).status_code == 200
    )
    (row,) = _rows(db_session, tenant)
    assert row.billing_meta is None


# ---- tier rule depends on the resolved provider ------------------------------------------


def _legacy_ngn(db, **kw):
    kw.setdefault("billing_currency", "NGN")
    kw.setdefault("billing_provider", "paystack")
    kw.setdefault("subscription_ends_at", NOW + timedelta(days=10))
    return _tenant(db, **kw)


def test_past_due_paystack_tenant_same_tier_still_refused(pg_client, db_session, monkeypatch):
    mock = _mock_paystack(monkeypatch)
    tenant = _legacy_ngn(db_session, subscription_tier="lite", subscription_status="past_due")
    _login(tenant)
    resp = pg_client.post(INIT, json={"tier": "lite", "billing_cycle": "monthly"})
    assert resp.status_code == 400
    assert resp.json()["detail"] == (
        "Lower-tier changes must use the downgrade flow. "
        "Please use the downgrade page to move to a lower plan."
    )
    mock.assert_not_awaited()
    assert _rows(db_session, tenant) == []


@pytest.mark.parametrize("state", ["canceled", "expired"])
def test_lapsed_paystack_tenant_may_buy_a_lower_tier(pg_client, db_session, monkeypatch, state):
    _mock_paystack(monkeypatch)
    tenant = _legacy_ngn(
        db_session,
        subscription_tier="professional",
        subscription_status=state,
        subscription_ends_at=NOW - timedelta(days=1),
    )
    _login(tenant)
    resp = pg_client.post(
        INIT, json={"tier": "lite", "billing_cycle": "monthly", "checkout_country": "NG"}
    )
    assert resp.status_code == 200, resp.text
    assert (resp.json()["currency"], resp.json()["provider"]) == ("NGN", "paystack")


def test_past_due_flutterwave_tenant_may_buy_again(pg_client, db_session, fw_sent):
    tenant = _usd_tenant(
        db_session,
        subscription_tier="professional",
        subscription_status="past_due",
        billing_provider="flutterwave",
        subscription_ends_at=NOW + timedelta(days=10),
    )
    _login(tenant)
    resp = pg_client.post(INIT, json={"tier": "lite", "billing_cycle": "monthly"})
    assert resp.status_code == 200, resp.text
    assert (resp.json()["currency"], resp.json()["provider"]) == ("USD", "flutterwave")


# ---- soft lock while canceled but paid-through -------------------------------------------


def test_canceled_but_paid_through_ngn_tenant_abroad_stays_ngn(pg_client, db_session, monkeypatch):
    _mock_paystack(monkeypatch, amount=4_000_000)
    tenant = _legacy_ngn(
        db_session,
        subscription_tier="lite",
        subscription_status="canceled",
        subscription_ends_at=NOW + timedelta(days=10),
    )
    _login(tenant)
    body = pg_client.post(
        INIT, json={"tier": "professional", "billing_cycle": "monthly", "checkout_country": "GB"}
    ).json()
    assert (body["currency"], body["provider"]) == ("NGN", "paystack")


# ---- provider / currency configuration mismatch ------------------------------------------


@pytest.mark.parametrize(
    ("ngn_provider", "usd_provider", "country"),
    [("paystack", "paystack", "GB"), ("flutterwave", "flutterwave", "NG")],
)
def test_provider_currency_mismatch_is_503_checkout_unavailable(
    pg_client, db_session, monkeypatch, ngn_provider, usd_provider, country
):
    monkeypatch.setattr(settings, "BILLING_PROVIDER_NGN", ngn_provider)
    monkeypatch.setattr(settings, "BILLING_PROVIDER_USD", usd_provider)
    tenant = _tenant(db_session, subscription_status="trialing")
    _login(tenant)
    resp = pg_client.post(
        INIT, json={"tier": "lite", "billing_cycle": "monthly", "checkout_country": country}
    )
    assert resp.status_code == 503, resp.text
    assert resp.json()["detail"]["code"] == "checkout_unavailable"
    assert _rows(db_session, tenant) == []


# ---- typed invalid-reference error -------------------------------------------------------


def test_provider_invalid_reference_error_is_400(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)

    async def reject(_):
        raise InvalidReferenceError("Invalid transaction reference")

    fw.verify = reject
    _login(tenant)
    resp = _verify(pg_client, tx)
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "invalid_transaction"


def test_provider_error_with_the_same_text_is_not_matched_by_string(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)

    async def boom(_):
        raise ProviderError("Invalid transaction reference")

    fw.verify = boom
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 502


# ---- settlement is durable before the provider swap --------------------------------------


def test_settlement_is_committed_before_the_provider_swap(pg_client, db_session, fw, monkeypatch):
    """The settlement commit (which releases the row locks) precedes every provider call."""
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx)
    events: list[str] = []
    real_commit = db_session.commit

    def commit():
        events.append("commit")
        real_commit()

    async def cancel(subscription_id, *, email_token=None):
        events.append("cancel")
        assert not db_session.new and not db_session.dirty
        fw.cancelled.append(subscription_id)

    monkeypatch.setattr(db_session, "commit", commit)
    fw.cancel = cancel
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 200
    assert events[:2] == ["commit", "cancel"]
    assert events[-1] == "commit"  # the subscription id / history note: a second short commit
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).provider_subscription_id == "9001"


@pytest.mark.parametrize("which", ["cancel", "find"])
def test_settlement_survives_a_raising_swap(pg_client, db_session, fw, which):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx)
    if which == "cancel":
        fw.cancel_error = RuntimeError("boom")
    else:
        fw.find_error = RuntimeError("boom")
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 200
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_tier == "professional"
    assert db_session.get(PaymentTransaction, tx.id).status == "success"


# ---- two credited checkouts settle exactly one -------------------------------------------


@pytest.mark.parametrize("void_enabled", [True, False])
def test_two_credited_checkouts_settle_exactly_one(
    pg_client, db_session, fw, monkeypatch, void_enabled
):
    """With voiding off, credit_is_valid alone must stop the second (defence in depth)."""
    if not void_enabled:
        monkeypatch.setattr(checkout, "void_other_credited_pending", lambda *a, **k: 0)
    tenant = _credited_tenant(db_session)
    first = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    second = _pending(db_session, tenant, tier="growth", amount=6250, credit=750)
    _login(tenant)

    fw.charge = _charge(first)
    assert _verify(pg_client, first).status_code == 200
    fw.charge = _charge(second, transaction_id="7002")
    resp = pg_client.post(VERIFY, json={"reference": second.reference, "transaction_id": "7002"})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "payment_mismatch"

    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_tier == "professional"
    assert db_session.get(PaymentTransaction, first.id).status == "success"
    assert db_session.get(PaymentTransaction, second.id).status == "failed"
    rows = list(
        db_session.execute(
            select(SubscriptionHistory).where(
                SubscriptionHistory.tenant_id == tenant.id, SubscriptionHistory.action == "upgrade"
            )
        ).scalars()
    )
    assert len(rows) == 1
    assert rows[0].event_metadata["upgrade_credit_minor"] == 750


# ---- never act on a subscription found through the payer-supplied e-mail ------------------

PAYER_EMAIL = "someone-else@example.com"


def _other_tenant_holding(db, subscription_id="9001"):
    return _usd_tenant(
        db,
        subscription_tier="lite",
        subscription_status="active",
        billing_provider="flutterwave",
        provider_subscription_id=subscription_id,
    )


def _clear_email(db, tx):
    tx.customer_email = None
    db.commit()


def test_swap_looks_up_by_the_stored_email_not_the_charge_email(pg_client, db_session, fw):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx, customer_email=PAYER_EMAIL)
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 200
    assert fw.find_calls == [("owner@example.com", "111")]


def test_refusal_looks_up_by_the_stored_email_not_the_charge_email(pg_client, db_session, fw):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx, customer_email=PAYER_EMAIL)
    _stale(db_session, tenant)
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 409
    assert fw.find_calls == [("owner@example.com", "111")]
    assert fw.cancelled == ["9001"]


def test_swap_never_binds_a_subscription_another_tenant_holds(pg_client, db_session, fw):
    other = _other_tenant_holding(db_session, "9001")
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx)
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 200
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.subscription_tier == "professional"  # the payment still settles
    assert refreshed.provider_subscription_id is None  # old one cancelled, "9001" not bound
    assert fw.cancelled == ["4242"]
    assert db_session.get(Tenant, other.id).provider_subscription_id == "9001"


def test_refusal_never_cancels_a_subscription_another_tenant_holds(pg_client, db_session, fw):
    _other_tenant_holding(db_session, "9001")
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx)
    _stale(db_session, tenant)
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 409
    assert fw.find_calls == [("owner@example.com", "111")]
    assert fw.cancelled == []


def test_swap_with_no_stored_email_does_no_lookup(pg_client, db_session, fw):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    _clear_email(db_session, tx)
    fw.charge = _charge(tx, customer_email=PAYER_EMAIL)
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 200
    assert fw.find_calls == []  # settlement copies the charge e-mail onto the row; not used
    assert fw.cancelled == ["4242"]
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).provider_subscription_id is None


def test_refusal_with_no_stored_email_does_no_lookup_and_no_cancel(pg_client, db_session, fw):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    _clear_email(db_session, tx)
    fw.charge = _charge(tx, customer_email=PAYER_EMAIL)
    _stale(db_session, tenant)
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 409
    assert fw.find_calls == []
    assert fw.cancelled == []


# ---- stale credit: a sibling settled in the meantime ------------------------------------


def test_stale_credit_refusal_skips_cancel_when_a_sibling_settled(pg_client, db_session, fw):
    tenant = _credited_tenant(db_session)
    winner = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    loser = _pending(db_session, tenant, tier="growth", amount=6250, credit=750)
    _login(tenant)
    fw.charge = _charge(winner)
    assert _verify(pg_client, winner).status_code == 200
    assert fw.cancelled == ["4242"]  # the old subscription, cancelled by the swap
    finds_before = len(fw.find_calls)

    fw.charge = _charge(loser, transaction_id="7002")
    resp = pg_client.post(VERIFY, json={"reference": loser.reference, "transaction_id": "7002"})
    assert resp.status_code == 409
    # The lookup could resolve to the subscription the sibling just created: no auto-cancel.
    assert fw.cancelled == ["4242"]
    assert len(fw.find_calls) == finds_before
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_tier == "professional"
    assert db_session.get(PaymentTransaction, loser.id).status == "failed"


# ---- swap failure logs the ids -----------------------------------------------------------


def test_swap_failure_logs_the_old_id_and_no_emails(pg_client, db_session, fw):
    from loguru import logger

    messages: list[str] = []
    sink = logger.add(lambda m: messages.append(str(m)), level="WARNING")
    try:
        tenant = _credited_tenant(db_session)
        tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
        fw.charge = _charge(tx, customer_email=PAYER_EMAIL)
        fw.cancel_error = ProviderError("nope")
        fw.find_error = ProviderError("nope")
        _login(tenant)
        assert _verify(pg_client, tx).status_code == 200
    finally:
        logger.remove(sink)
    text = "\n".join(messages)
    assert "4242" in text  # old id, for manual reconciliation
    assert "owner@example.com" not in text and PAYER_EMAIL not in text


def test_swap_logs_the_new_subscription_id_it_binds(pg_client, db_session, fw):
    from loguru import logger

    messages: list[str] = []
    sink = logger.add(lambda m: messages.append(str(m)), level="INFO")
    try:
        tenant = _credited_tenant(db_session)
        tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
        fw.charge = _charge(tx, customer_email=PAYER_EMAIL)
        fw.new_subscription_id = "9001"
        _login(tenant)
        assert _verify(pg_client, tx).status_code == 200
    finally:
        logger.remove(sink)
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).provider_subscription_id == "9001"
    bind_lines = [m for m in messages if "9001" in m]
    assert bind_lines, "the bound subscription id must be logged"
    text = "\n".join(bind_lines)
    assert str(tenant.id) in text and "4242" in text
    assert "owner@example.com" not in text and PAYER_EMAIL not in text


def test_a_failing_sibling_check_keeps_the_409_and_skips_the_cancel(
    pg_client, db_session, fw, monkeypatch
):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charge = _charge(tx)
    _stale(db_session, tenant)
    _login(tenant)

    def boom(db, tenant_id, credit_created_at):
        raise RuntimeError("db down")

    monkeypatch.setattr(checkout, "_sibling_settled_since_credit", boom)
    resp = _verify(pg_client, tx)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "payment_mismatch"
    assert fw.find_calls == [] and fw.cancelled == []  # fail closed: no automatic cancel


# ---- fix wave B / G3: the soft lock is enforced at settlement -----------------------------


def _flags_for(db, tenant):
    from app.db.models.billing_flag import BillingReviewFlag

    db.expire_all()
    return list(
        db.execute(
            select(BillingReviewFlag).where(BillingReviewFlag.tenant_id == tenant.id)
        ).scalars()
    )


def test_abandoned_usd_link_paid_after_the_tenant_bought_naira_is_refused(
    pg_client, db_session, fw
):
    tenant = _tenant(
        db_session,
        subscription_tier="lite",
        subscription_status="active",
        billing_cycle="monthly",
        billing_currency="NGN",
        billing_provider="paystack",
        provider_subscription_id="SUB_naira",
        subscription_starts_at=NOW - timedelta(days=5),
        subscription_ends_at=NOW + timedelta(days=25),
    )
    tx = _pending(db_session, tenant, tier="professional", amount=4000)
    fw.charge = _charge(tx)
    _login(tenant)
    resp = _verify(pg_client, tx)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "payment_mismatch"
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert (refreshed.billing_currency, refreshed.billing_provider) == ("NGN", "paystack")
    assert (refreshed.subscription_tier, refreshed.provider_subscription_id) == (
        "lite",
        "SUB_naira",
    )
    row = db_session.get(PaymentTransaction, tx.id)
    assert row.status == "failed"
    assert row.error_message == settlement.CURRENCY_LOCKED_ERROR
    assert [(f.reason, f.status, f.payment_id) for f in _flags_for(db_session, tenant)] == [
        ("currency_locked_charge_refused", "open", tx.id)
    ]
    assert fw.cancelled == ["9001"]  # the NEW Flutterwave subscription, never the tenant's own
    assert _history(db_session, tx.reference) == []


def test_currency_lock_refusal_never_cancels_a_subscription_another_tenant_holds(
    pg_client, db_session, fw
):
    tenant = _tenant(
        db_session,
        subscription_tier="lite",
        subscription_status="active",
        billing_currency="NGN",
        billing_provider="paystack",
        subscription_ends_at=NOW + timedelta(days=25),
    )
    _usd_tenant(db_session, provider_subscription_id="9001")
    tx = _pending(db_session, tenant, tier="professional", amount=4000)
    fw.charge = _charge(tx)
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 409
    assert fw.cancelled == []
    assert len(_flags_for(db_session, tenant)) == 1


def test_same_currency_flutterwave_upgrade_is_unaffected_by_the_currency_lock(
    pg_client, db_session, fw
):
    tenant = _credited_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=4000)
    fw.charge = _charge(tx)
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 200
    assert _flags_for(db_session, tenant) == []


# ---- fix wave B / G4: checkout hygiene -----------------------------------------------------


def test_initialize_missing_flutterwave_plan_id_is_503_checkout_unavailable(
    pg_client, db_session, fw_sent, monkeypatch
):
    monkeypatch.setattr(settings, "FLUTTERWAVE_PLAN_LITE_MONTHLY", None)
    tenant = _tenant(db_session, subscription_status="trialing", billing_currency="USD")
    _login(tenant)
    resp = pg_client.post(INIT, json={"tier": "lite", "billing_cycle": "monthly"})
    assert resp.status_code == 503, resp.text
    assert resp.json()["detail"]["code"] == "checkout_unavailable"
    assert fw_sent == []
    assert _rows(db_session, tenant) == []


def test_verify_that_loses_the_race_to_a_settlement_settles_exactly_once(pg_client, db_session, fw):
    """The webhook settles while the redirect verify is still talking to the provider.

    ``verify`` runs BEFORE the row lock is taken; the row is re-checked under the lock and the
    already-settled outcome returned, so the charge is never settled twice.
    """
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)
    charge = _charge(tx)
    fw.charge = charge
    row_id = tx.id

    async def verify_while_the_webhook_settles(transaction_id):
        fw.verified.append(transaction_id)
        row = db_session.get(PaymentTransaction, row_id)
        checkout.settle_successful_charge(db_session, row, charge, actor_name="Flutterwave webhook")
        db_session.commit()
        return charge

    fw.verify = verify_while_the_webhook_settles
    _login(tenant)
    resp = _verify(pg_client, tx)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "success"
    assert len(_history(db_session, tx.reference)) == 1
    assert fw.cancelled == [] and fw.find_calls == []  # no second settlement, no swap


# ---- fix wave B / G6: no double subscription at Flutterwave settlement ----------------------


def _late_usd_tenant(db, **kw):
    """Past the 3-day grace: the period ended, a job has not yet flipped it, the recorded
    Flutterwave subscription may still be live."""
    kw.setdefault("subscription_tier", "lite")
    kw.setdefault("subscription_status", "past_due")
    kw.setdefault("billing_cycle", "monthly")
    kw.setdefault("billing_provider", "flutterwave")
    kw.setdefault("provider_subscription_id", "4242")
    kw.setdefault("subscription_starts_at", NOW - timedelta(days=40))
    kw.setdefault("subscription_ends_at", NOW - timedelta(days=6))
    return _usd_tenant(db, **kw)


def test_late_usd_tenant_buying_another_plan_cancels_the_old_subscription_once(
    pg_client, db_session, fw
):
    tenant = _late_usd_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=4000)
    fw.charge = _charge(tx)
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 200
    assert fw.cancelled == ["4242"]
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).provider_subscription_id == "9001"
    assert _flags_for(db_session, tenant) == []


def test_old_subscription_held_by_another_tenant_is_not_cancelled_and_is_flagged(
    pg_client, db_session, fw
):
    from loguru import logger

    tenant = _late_usd_tenant(db_session)
    _usd_tenant(db_session, provider_subscription_id="4242")  # another tenant holds the id
    tx = _pending(db_session, tenant, tier="professional", amount=4000)
    fw.charge = _charge(tx)
    _login(tenant)
    messages: list[str] = []
    sink = logger.add(lambda m: messages.append(str(m)), level="ERROR")
    try:
        assert _verify(pg_client, tx).status_code == 200
    finally:
        logger.remove(sink)
    assert fw.cancelled == []
    flags = _flags_for(db_session, tenant)
    assert [(f.reason, f.status, f.payment_id) for f in flags] == [
        (checkout.PREVIOUS_SUBSCRIPTION_FLAG, "open", tx.id)
    ]
    text = "\n".join(m for m in messages if "4242" in m)
    assert str(tenant.id) in text and "owner@example.com" not in text
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, tx.id).status == "success"  # settlement stands


def test_same_subscription_found_at_settlement_cancels_nothing_but_flags_and_logs(
    pg_client, db_session, fw
):
    """The lookup returned the id already recorded: the new subscription cannot be told apart
    from the old one, so nothing is cancelled and an admin must look (ids only)."""
    from loguru import logger

    tenant = _late_usd_tenant(db_session)
    tx = _pending(db_session, tenant, tier="lite", amount=1500)
    fw.charge = _charge(tx)
    fw.new_subscription_id = "4242"  # the lookup finds the very subscription already recorded
    _login(tenant)
    messages: list[str] = []
    sink = logger.add(lambda m: messages.append(str(m)), level="ERROR")
    try:
        assert _verify(pg_client, tx).status_code == 200
    finally:
        logger.remove(sink)
    assert fw.cancelled == []
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).provider_subscription_id == "4242"
    flags = _flags_for(db_session, tenant)
    assert [(f.reason, f.payment_id) for f in flags] == [
        (checkout.PREVIOUS_SUBSCRIPTION_UNCHANGED_FLAG, tx.id)
    ]
    text = "\n".join(m for m in messages if "4242" in m)
    assert str(tenant.id) in text and tx.reference in text and "owner@example.com" not in text


def test_failed_cancel_of_the_old_subscription_flags_and_keeps_the_settlement(
    pg_client, db_session, fw
):
    tenant = _late_usd_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=4000)
    fw.charge = _charge(tx)
    fw.cancel_error = ProviderError("nope")
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 200
    flags = _flags_for(db_session, tenant)
    assert [f.reason for f in flags] == [checkout.PREVIOUS_SUBSCRIPTION_FLAG]
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, tx.id).status == "success"


# ---- fix round 1 (wave B): a refused row never settles later ----------------------------------


def _refuse_by_currency_lock(pg_client, db_session, fw):
    tenant = _tenant(
        db_session,
        subscription_tier="lite",
        subscription_status="active",
        billing_cycle="monthly",
        billing_currency="NGN",
        billing_provider="paystack",
        provider_subscription_id="SUB_naira",
        subscription_starts_at=NOW - timedelta(days=5),
        subscription_ends_at=NOW + timedelta(days=25),
    )
    tx = _pending(db_session, tenant, tier="professional", amount=4000)
    fw.charge = _charge(tx)
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 409
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, tx.id).status == "failed"
    return tenant, tx


def test_a_refused_row_cannot_settle_through_a_later_verify_once_the_lock_is_gone(
    pg_client, db_session, fw
):
    tenant, tx = _refuse_by_currency_lock(pg_client, db_session, fw)
    # The condition that caused the refusal goes away (the naira period ended) ...
    refreshed = db_session.get(Tenant, tenant.id)
    refreshed.subscription_ends_at = NOW - timedelta(days=1)
    refreshed.subscription_status = "canceled"
    db_session.commit()
    fw.cancelled.clear()
    # ... and verifying the same paid charge again must still not settle the refused row.
    resp = _verify(pg_client, tx)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "payment_mismatch"
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, tx.id).status == "failed"
    assert db_session.get(Tenant, tenant.id).subscription_tier == "lite"
    assert _history(db_session, tx.reference) == []
    assert fw.cancelled == []


def test_declined_attempt_row_still_settles_on_a_later_paid_retry(pg_client, db_session, fw):
    tenant = _usd_tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charge = _charge(tx, status="failed")
    _login(tenant)
    assert _verify(pg_client, tx).status_code == 409
    fw.charge = _charge(tx, transaction_id="7001")
    assert _verify(pg_client, tx).status_code == 200
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, tx.id).status == "success"


def test_paystack_verify_reports_failure_for_a_row_refused_by_the_currency_lock(
    pg_client, db_session, monkeypatch
):
    tenant = _tenant(
        db_session,
        subscription_tier="lite",
        subscription_status="active",
        billing_currency="USD",
        billing_provider="flutterwave",
        subscription_ends_at=NOW + timedelta(days=25),
    )
    tx = PaymentTransaction(
        tenant_id=tenant.id,
        reference=f"luran_sub_{uuid4().hex[:8]}",
        amount=1_500_000,
        currency="NGN",
        provider="paystack",
        tier="lite",
        billing_cycle="monthly",
        status="failed",
        error_message=settlement.CURRENCY_LOCKED_ERROR,
    )
    db_session.add(tx)
    db_session.commit()
    verify = AsyncMock(
        return_value={
            "status": "success",
            "reference": tx.reference,
            "amount": 1_500_000,
            "currency": "NGN",
            "paid_at": "2026-11-08T12:00:00.000Z",
            "channel": "card",
            "customer_email": "owner@example.com",
        }
    )
    monkeypatch.setattr(PaystackService, "verify_transaction", verify)
    _login(tenant)
    resp = pg_client.post(VERIFY, json={"reference": tx.reference})
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "payment_mismatch"
    verify.assert_not_called()
