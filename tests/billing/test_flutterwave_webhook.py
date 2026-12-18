"""POST /webhooks/flutterwave: verif-hash, verified charge.completed, subscription.cancelled.

Postgres (`pg_client`): the row lock and the unique (provider, provider_transaction_id) index
are part of what is under test. The provider is a fake; nothing touches the network.
"""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from loguru import logger
from sqlalchemy import select

from app.core.config import settings
from app.db.models.payment import PaymentTransaction
from app.db.models.subscription import SubscriptionHistory
from app.db.models.tenant import Tenant, TenantCapabilities
from app.main import app
from app.services.billing import checkout, flutterwave_webhooks, registry, upgrade_credit
from app.services.billing.providers.base import ProviderError, VerifiedCharge
from app.services.billing.providers.flutterwave import FlutterwaveProvider
from app.services.email_notification_service import EmailNotificationService
from app.services.referral import rewards as referral_rewards
from app.utils.http_rate_limiter import webhook_rate_limit

HOOK = "/api/v1/webhooks/flutterwave"
PAYSTACK_HOOK = "/api/v1/webhooks/paystack"
HASH = "placeholder-webhook-hash"
NOW = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
EMAIL = "owner@example.com"


def _capture(name: str, request: dict, resp) -> None:
    """Write a real request/response pair to $CAPTURE_DIR (used for the FE guide / SOP)."""
    out = os.environ.get("CAPTURE_DIR")
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        pair = {"status_code": resp.status_code, "request": request, "response": resp.json()}
        (Path(out) / f"{name}.json").write_text(json.dumps(pair, indent=2))


class FakeFlutterwave:
    name = "flutterwave"

    def __init__(self, db):
        self._real = FlutterwaveProvider(db)
        self.charges: dict[str, VerifiedCharge] = {}
        self.verified: list[str] = []
        self.verify_error: Exception | None = None
        self.cancelled: list[str] = []
        self.find_calls: list[tuple] = []
        self.new_subscription_id: str | None = "9001"
        self.subscription_status: str = "cancelled"  # what get_subscription answers
        self.subscription_error: Exception | None = None
        self.subscription_checks: list[str] = []

    async def get_subscription(self, subscription_id):
        self.subscription_checks.append(subscription_id)
        if self.subscription_error:
            raise self.subscription_error
        return {"id": int(subscription_id), "status": self.subscription_status}

    def verify_webhook(self, body, headers):
        return self._real.verify_webhook(body, headers)

    async def verify(self, transaction_id):
        self.verified.append(transaction_id)
        if self.verify_error:
            raise self.verify_error
        return self.charges[transaction_id]

    async def cancel(self, subscription_id, *, email_token=None):
        self.cancelled.append(subscription_id)

    def plan_id(self, tier, billing_cycle):
        return "111"

    async def find_subscription_id(self, email, plan_id):
        self.find_calls.append((email, plan_id))
        return self.new_subscription_id


@pytest.fixture(autouse=True)
def _cfg(monkeypatch):
    app.dependency_overrides[webhook_rate_limit] = lambda: None
    monkeypatch.setattr(settings, "FLUTTERWAVE_WEBHOOK_HASH", HASH)
    monkeypatch.setattr(checkout, "_utcnow", lambda: NOW)
    monkeypatch.setattr(flutterwave_webhooks, "_utcnow", lambda: NOW)
    yield
    app.dependency_overrides.pop(webhook_rate_limit, None)


@pytest.fixture
def fw(db_session, monkeypatch):
    fake = FakeFlutterwave(db_session)
    monkeypatch.setattr(
        registry, "get_provider", lambda name, db: fake if name == "flutterwave" else None
    )
    return fake


@pytest.fixture
def notices(monkeypatch):
    """Records failure e-mails instead of sending them."""
    sent: list[tuple] = []

    async def fake(self, tenant_id, payment_id, grace_days=7, failure_reason=None):
        sent.append((tenant_id, payment_id))
        return True

    monkeypatch.setattr(EmailNotificationService, "send_payment_failure_notification", fake)
    return sent


# ---- builders -----------------------------------------------------------------------------


def _tenant(db, **kw):
    kw.setdefault("subscription_tier", "trial")
    kw.setdefault("subscription_status", "trial_expired")
    kw.setdefault("billing_currency", "USD")
    tenant = Tenant(
        name=f"t-{uuid4().hex[:8]}",
        display_name="Webhook Test",
        api_key_hash="dummy",
        **kw,
    )
    db.add(tenant)
    db.flush()
    db.add(TenantCapabilities(tenant_id=tenant.id))
    db.commit()
    return tenant


def _active_tenant(db, **kw):
    kw.setdefault("subscription_tier", "lite")
    kw.setdefault("subscription_status", "active")
    kw.setdefault("billing_cycle", "monthly")
    kw.setdefault("billing_provider", "flutterwave")
    kw.setdefault("provider_subscription_id", "4242")
    kw.setdefault("subscription_starts_at", NOW - timedelta(days=15))
    kw.setdefault("subscription_ends_at", NOW + timedelta(days=18))
    return _tenant(db, **kw)


def _pending(db, tenant, *, tier="lite", amount=1500, credit=None, email=EMAIL):
    tx = PaymentTransaction(
        tenant_id=tenant.id,
        reference=f"luran_usd_{uuid4().hex[:12]}",
        amount=amount,
        currency="USD",
        provider="flutterwave",
        tier=tier,
        billing_cycle="monthly",
        status="pending",
        customer_email=email,
        billing_meta=upgrade_credit.credit_metadata(credit, tenant, NOW) if credit else None,
    )
    db.add(tx)
    db.commit()
    return tx


def _prior_payment(
    db,
    tenant,
    *,
    email=EMAIL,
    provider_transaction_id="6000",
    tier="lite",
    amount=1500,
    cycle="monthly",
    paid_at=None,
    reference=None,
    billing_meta=None,
):
    """The tenant's earlier successful Flutterwave payment (what the renewal mapping reads)."""
    tx = PaymentTransaction(
        tenant_id=tenant.id,
        reference=reference or f"luran_usd_{uuid4().hex[:12]}",
        amount=amount,
        currency="USD",
        provider="flutterwave",
        provider_transaction_id=provider_transaction_id,
        tier=tier,
        billing_cycle=cycle,
        status="success",
        customer_email=email,
        paid_at=paid_at or NOW - timedelta(days=15),
        billing_meta=billing_meta,
    )
    db.add(tx)
    db.commit()
    return tx


def _charge(**over):
    base = {
        "provider": "flutterwave",
        "transaction_id": "7001",
        "reference": "tx-ref-placeholder",
        "status": "success",
        "amount": 1500,
        "currency": "USD",
        "customer_email": EMAIL,
        "card_country": "US",
        "paid_at": NOW,
        "raw": {},
    }
    base.update(over)
    return VerifiedCharge(**base)


def _post(client, event, data, *, headers=None):
    body = {"event": event, "data": data}
    return client.post(HOOK, content=json.dumps(body), headers=headers or {"verif-hash": HASH})


def _completed(client, tx_id="7001", **extra):
    return _post(client, "charge.completed", {"id": int(tx_id), **extra})


def _history(db, tenant, action=None):
    db.expire_all()
    query = select(SubscriptionHistory).where(SubscriptionHistory.tenant_id == tenant.id)
    if action:
        query = query.where(SubscriptionHistory.action == action)
    return list(db.execute(query).scalars())


def _payments(db, tenant):
    db.expire_all()
    return list(
        db.execute(
            select(PaymentTransaction).where(PaymentTransaction.tenant_id == tenant.id)
        ).scalars()
    )


# ---- signature ----------------------------------------------------------------------------


def test_bad_hash_401(pg_client, db_session, fw):
    resp = _post(pg_client, "charge.completed", {"id": 7001}, headers={"verif-hash": "wrong"})
    assert resp.status_code == 401
    assert resp.json() == {"error": "Invalid signature"}
    _capture("webhook_401_bad_hash", {"event": "charge.completed", "data": {"id": 7001}}, resp)
    assert fw.verified == []


def test_missing_hash_401(pg_client, db_session, fw):
    resp = _post(pg_client, "charge.completed", {"id": 7001}, headers={"x-other": "1"})
    assert resp.status_code == 401
    assert resp.json() == {"error": "Invalid signature"}


def test_hash_unset_rejects_everything(pg_client, db_session, fw, monkeypatch):
    monkeypatch.setattr(settings, "FLUTTERWAVE_WEBHOOK_HASH", None)
    resp = _post(pg_client, "charge.completed", {"id": 7001}, headers={"verif-hash": ""})
    assert resp.status_code == 401
    resp = _post(pg_client, "charge.completed", {"id": 7001}, headers={"verif-hash": HASH})
    assert resp.status_code == 401
    assert fw.verified == []


def test_signature_is_checked_before_the_body_is_parsed(pg_client, db_session, fw):
    resp = pg_client.post(HOOK, content=b"{not json", headers={"verif-hash": "wrong"})
    assert resp.status_code == 401


def test_bad_json_400(pg_client, db_session, fw):
    resp = pg_client.post(HOOK, content=b"{not json", headers={"verif-hash": HASH})
    assert resp.status_code == 400
    assert resp.json() == {"error": "Invalid JSON"}


def test_unknown_event_ignored(pg_client, db_session, fw):
    resp = _post(pg_client, "transfer.completed", {"id": 1, "email": "leak@example.com"})
    assert resp.status_code == 200
    assert resp.json() == {"status": "ignored"}
    assert fw.verified == []


# ---- initial charge -----------------------------------------------------------------------


def test_initial_charge_settles_and_replay_is_noop(pg_client, db_session, fw):
    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charges["7001"] = _charge(reference=tx.reference)
    request = {"event": "charge.completed", "data": {"id": 7001}}

    first = _completed(pg_client)
    assert first.status_code == 200, first.text
    assert first.json() == {"status": "processed"}
    _capture("webhook_200_processed_initial_charge", request, first)

    second = _completed(pg_client)
    assert second.status_code == 200
    assert second.json() == {"status": "already_processed"}
    _capture("webhook_200_already_processed", request, second)

    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert (refreshed.subscription_tier, refreshed.subscription_status) == ("lite", "active")
    assert refreshed.billing_provider == "flutterwave"
    assert refreshed.provider_subscription_id == "9001"
    assert len(_history(db_session, tenant, "upgrade")) == 1
    rows = _payments(db_session, tenant)
    assert len(rows) == 1
    assert (rows[0].status, rows[0].provider_transaction_id) == ("success", "7001")


def test_initial_charge_settled_under_the_lock_by_this_same_charge_is_already_processed(
    pg_client, db_session, fw, monkeypatch
):
    """The redirect verify settled this charge between the pre-check and our row lock."""
    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant)
    tx.status = "success"
    tx.provider_transaction_id = "7001"
    tx.paid_at = NOW
    db_session.commit()
    fw.charges["7001"] = _charge(reference=tx.reference)
    monkeypatch.setattr(
        flutterwave_webhooks.FlutterwaveWebhookService, "_find_by_provider_id", lambda self, i: None
    )
    messages, sink = _log_errors()
    try:
        resp = _completed(pg_client)
    finally:
        logger.remove(sink)
    assert resp.json() == {"status": "already_processed"}
    assert not any("reconcile" in m for m in messages)  # no false refund alarm
    assert len(_payments(db_session, tenant)) == 1
    assert _history(db_session, tenant) == []


def test_webhook_after_redirect_verify_is_noop(pg_client, db_session, fw):
    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant)
    # What the redirect verify leaves behind.
    tx.status = "success"
    tx.provider_transaction_id = "7001"
    tx.paid_at = NOW
    db_session.commit()
    fw.charges["7001"] = _charge(reference=tx.reference)

    resp = _completed(pg_client)
    assert resp.status_code == 200
    assert resp.json() == {"status": "already_processed"}
    assert _history(db_session, tenant) == []
    assert len(_payments(db_session, tenant)) == 1
    assert fw.cancelled == [] and fw.find_calls == []


def test_payload_amount_is_ignored_verified_amount_used(pg_client, db_session, fw):
    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant, amount=1500)
    # The payload claims 15 (matching nothing real); Flutterwave verifies 40.
    fw.charges["7001"] = _charge(reference=tx.reference, amount=4000)
    resp = _completed(pg_client, amount=15, currency="USD", status="successful", tx_ref="x")
    assert resp.status_code == 200
    assert resp.json() == {"status": "skipped"}
    db_session.expire_all()
    row = db_session.get(PaymentTransaction, tx.id)
    assert row.status == "failed"
    assert row.error_message == checkout.MISMATCH_ERROR
    assert db_session.get(Tenant, tenant.id).subscription_tier == "trial"
    assert _history(db_session, tenant) == []


def test_payload_status_is_ignored_verified_status_used(pg_client, db_session, fw):
    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charges["7001"] = _charge(reference=tx.reference, status="pending")
    resp = _completed(pg_client, status="successful")
    assert resp.json() == {"status": "skipped"}
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, tx.id).status == "pending"
    assert db_session.get(Tenant, tenant.id).subscription_tier == "trial"


@pytest.mark.parametrize(
    "over",
    [{"currency": "NGN"}, {"reference": "someone-elses-tx-ref"}],
    ids=["currency", "tx_ref"],
)
def test_initial_charge_mismatch_is_skipped_not_activated(pg_client, db_session, fw, over):
    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charges["7001"] = _charge(**{"reference": tx.reference, **over})
    resp = _completed(pg_client)
    assert resp.status_code == 200
    # Under another tx_ref the pending row is not found: that is the renewal path, which
    # finds no tenant for this e-mail and skips.
    assert resp.json() == {"status": "skipped"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_tier == "trial"


def test_failed_initial_charge_leaves_the_checkout_pending(pg_client, db_session, fw):
    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charges["7001"] = _charge(reference=tx.reference, status="failed")
    resp = _completed(pg_client)
    assert resp.json() == {"status": "skipped"}
    db_session.expire_all()
    # The customer may retry under the same tx_ref: the row must stay payable.
    assert db_session.get(PaymentTransaction, tx.id).status == "pending"
    assert fw.cancelled == []


def test_declined_card_then_paid_retry_under_the_same_tx_ref_settles_via_the_webhook(
    pg_client, db_session, fw
):
    """Fix wave B / G2: a failed redirect verify must not close a still-payable checkout."""
    import asyncio

    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charges["7000"] = _charge(transaction_id="7000", reference=tx.reference, status="failed")
    with pytest.raises(checkout.CheckoutMismatch):
        asyncio.run(checkout.complete_checkout(db_session, tenant.id, tx.reference, "7000"))
    db_session.expire_all()
    row = db_session.get(PaymentTransaction, tx.id)
    assert (row.status, row.error_message) == ("pending", None)

    fw.charges["7001"] = _charge(transaction_id="7001", reference=tx.reference)
    resp = _completed(pg_client)
    assert resp.json() == {"status": "processed"}
    db_session.expire_all()
    refreshed = db_session.get(PaymentTransaction, tx.id)
    assert (refreshed.status, refreshed.provider_transaction_id) == ("success", "7001")
    assert db_session.get(Tenant, tenant.id).subscription_tier == "lite"


def _flags(db, tenant):
    from app.db.models.billing_flag import BillingReviewFlag

    db.expire_all()
    return list(
        db.execute(
            select(BillingReviewFlag).where(BillingReviewFlag.tenant_id == tenant.id)
        ).scalars()
    )


def test_paid_charge_on_a_refused_row_raises_one_review_flag(pg_client, db_session, fw):
    """Money taken without service: visible to the admin, once, however often it is redelivered."""
    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant)
    tx.status = "failed"
    tx.error_message = checkout.MISMATCH_ERROR
    db_session.commit()
    fw.charges["7001"] = _charge(reference=tx.reference)
    messages, sink = _log_errors()
    try:
        first = _completed(pg_client)
        second = _completed(pg_client)
    finally:
        logger.remove(sink)
    assert first.json() == {"status": "skipped"}
    assert second.json() == {"status": "skipped"}
    flags = _flags(db_session, tenant)
    assert [(f.reason, f.status, f.payment_id) for f in flags] == [
        ("paid_charge_on_closed_checkout", "open", tx.id)
    ]
    assert db_session.get(Tenant, tenant.id).subscription_tier == "trial"
    assert any("reconcile or refund" in m for m in messages)
    assert not any(EMAIL in m for m in messages)


def test_initial_charge_lookup_uses_the_stored_email_never_the_payers(pg_client, db_session, fw):
    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant, email="owner@example.com")
    fw.charges["7001"] = _charge(reference=tx.reference, customer_email="victim@example.com")
    assert _completed(pg_client).json() == {"status": "processed"}
    assert fw.find_calls == [("owner@example.com", "111")]


def test_initial_charge_never_binds_a_subscription_another_tenant_holds(pg_client, db_session, fw):
    other = _active_tenant(db_session, provider_subscription_id="9001")
    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charges["7001"] = _charge(reference=tx.reference)
    assert _completed(pg_client).json() == {"status": "processed"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).provider_subscription_id is None
    assert db_session.get(Tenant, other.id).provider_subscription_id == "9001"


def test_initial_charge_cancels_the_previous_flutterwave_subscription(pg_client, db_session, fw):
    tenant = _active_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=4000)
    fw.charges["7001"] = _charge(reference=tx.reference, amount=4000)
    assert _completed(pg_client).json() == {"status": "processed"}
    assert fw.cancelled == ["4242"]
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.subscription_tier == "professional"
    assert refreshed.provider_subscription_id == "9001"


def test_stale_credit_on_the_webhook_is_skipped_never_activated(pg_client, db_session, fw):
    tenant = _active_tenant(db_session)
    tx = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    fw.charges["7001"] = _charge(reference=tx.reference, amount=3250)
    tenant.subscription_starts_at = NOW - timedelta(days=1)  # the period moved meanwhile
    db_session.commit()

    messages: list[str] = []
    sink = logger.add(lambda m: messages.append(str(m)), level="ERROR")
    try:
        resp = _completed(pg_client)
    finally:
        logger.remove(sink)
    assert resp.status_code == 200
    assert resp.json() == {"status": "skipped"}
    db_session.expire_all()
    row = db_session.get(PaymentTransaction, tx.id)
    assert (row.status, row.error_message) == ("failed", checkout.CREDIT_INVALID_ERROR)
    assert db_session.get(Tenant, tenant.id).subscription_tier == "lite"
    assert _history(db_session, tenant) == []
    # The refused charge enrolled a new subscription (stored e-mail lookup): cancelled, the
    # tenant's own is not.
    assert fw.cancelled == ["9001"]
    text = "\n".join(messages)
    assert str(tenant.id) in text and str(tx.id) in text and "7001" in text
    assert EMAIL not in text


def test_settlement_voids_other_credited_pending_rows(pg_client, db_session, fw):
    tenant = _active_tenant(db_session)
    winner = _pending(db_session, tenant, tier="professional", amount=3250, credit=750)
    loser = _pending(db_session, tenant, tier="growth", amount=6250, credit=750)
    fw.charges["7001"] = _charge(reference=winner.reference, amount=3250)
    assert _completed(pg_client).json() == {"status": "processed"}
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, winner.id).status == "success"
    voided = db_session.get(PaymentTransaction, loser.id)
    assert voided.status == "failed"
    assert voided.error_message == upgrade_credit.CREDIT_SUPERSEDED_ERROR


def test_settle_failure_is_500_and_leaves_the_row_pending(pg_client, db_session, fw, monkeypatch):
    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charges["7001"] = _charge(reference=tx.reference)

    def boom(*args, **kwargs):
        raise RuntimeError("boom with owner@example.com inside")

    monkeypatch.setattr(checkout, "settle_successful_charge", boom)
    resp = _completed(pg_client)
    assert resp.status_code == 500
    assert resp.json() == {"status": "error", "message": "Event processing failed; retry"}
    assert "owner@example.com" not in resp.text
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, tx.id).status == "pending"
    assert db_session.get(Tenant, tenant.id).subscription_tier == "trial"


def test_provider_verify_failure_is_500_and_writes_nothing(pg_client, db_session, fw):
    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.verify_error = ProviderError("Payment provider unavailable")
    resp = _completed(pg_client)
    assert resp.status_code == 500
    assert resp.json() == {"status": "error", "message": "Event processing failed; retry"}
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, tx.id).status == "pending"


@pytest.mark.parametrize("bad", [None, "abc", "12 34", True, ["7001"], "9" * 25])
def test_invalid_charge_id_is_skipped_without_calling_the_provider(pg_client, db_session, fw, bad):
    resp = _post(pg_client, "charge.completed", {"id": bad})
    assert resp.status_code == 200
    assert resp.json() == {"status": "skipped"}
    assert fw.verified == []


# ---- renewal ------------------------------------------------------------------------------


def test_renewal_creates_row_and_extends_period(pg_client, db_session, fw):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant, email="Owner@Example.com")
    fw.charges["7100"] = _charge(
        transaction_id="7100", reference="renewal-tx-ref", customer_email="owner@example.COM"
    )
    resp = _completed(pg_client, "7100")
    assert resp.status_code == 200
    assert resp.json() == {"status": "processed"}

    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert (refreshed.subscription_tier, refreshed.subscription_status) == ("lite", "active")
    assert refreshed.subscription_starts_at == NOW
    assert refreshed.subscription_ends_at == NOW + timedelta(days=30) + timedelta(days=3)
    assert refreshed.provider_subscription_id == "4242"  # a renewal never swaps the plan
    rows = {r.reference: r for r in _payments(db_session, tenant)}
    new = rows["flw_7100"]
    assert (new.status, new.provider, new.provider_transaction_id) == (
        "success",
        "flutterwave",
        "7100",
    )
    assert (new.tier, new.billing_cycle, new.amount, new.currency) == (
        "lite",
        "monthly",
        1500,
        "USD",
    )
    assert len(_history(db_session, tenant, "upgrade")) == 1
    assert fw.cancelled == [] and fw.find_calls == []

    replay = _completed(pg_client, "7100")
    assert replay.json() == {"status": "already_processed"}
    assert len(_payments(db_session, tenant)) == 2
    assert len(_history(db_session, tenant, "upgrade")) == 1


def test_renewal_race_on_the_unique_provider_id_index_is_already_processed(
    pg_client, db_session, fw, monkeypatch
):
    """Both deliveries pass the pre-checks; the unique index lets exactly one row in."""
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref")
    assert _completed(pg_client, "7100").json() == {"status": "processed"}

    monkeypatch.setattr(
        flutterwave_webhooks.FlutterwaveWebhookService, "_find_by_provider_id", lambda self, i: None
    )
    resp = _completed(pg_client, "7100")
    assert resp.status_code == 200
    assert resp.json() == {"status": "already_processed"}
    assert len(_payments(db_session, tenant)) == 2
    assert len(_history(db_session, tenant, "upgrade")) == 1


def _log_errors():
    messages: list[str] = []
    return messages, logger.add(lambda m: messages.append(str(m)), level="ERROR")


def test_renewal_underpaid_is_skipped_and_stored_failed(pg_client, db_session, fw):
    """A $15 charge for a Professional tenant (as after a failed upgrade swap) is no renewal."""
    tenant = _active_tenant(db_session, subscription_tier="professional")
    _prior_payment(db_session, tenant)
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref", amount=1500)
    messages, sink = _log_errors()
    try:
        resp = _completed(pg_client, "7100")
    finally:
        logger.remove(sink)
    assert resp.status_code == 200
    assert resp.json() == {"status": "skipped"}
    _capture(
        "webhook_200_skipped_renewal_underpaid",
        {"event": "charge.completed", "data": {"id": 7100}},
        resp,
    )
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.subscription_starts_at == NOW - timedelta(days=15)
    assert refreshed.subscription_ends_at == NOW + timedelta(days=18)
    assert refreshed.subscription_tier == "professional"
    row = next(r for r in _payments(db_session, tenant) if r.reference == "flw_7100")
    assert (row.status, row.error_message) == ("failed", "Renewal amount below plan price")
    assert _history(db_session, tenant) == []
    text = "\n".join(messages)
    assert str(tenant.id) in text and "7100" in text and EMAIL not in text
    assert _completed(pg_client, "7100").json() == {"status": "already_processed"}


def test_renewal_overpaid_settles_and_logs_the_difference_ids_only(pg_client, db_session, fw):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref", amount=1600)
    messages, sink = _log_errors()
    try:
        resp = _completed(pg_client, "7100")
    finally:
        logger.remove(sink)
    assert resp.json() == {"status": "processed"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_starts_at == NOW
    text = "\n".join(messages)
    assert str(tenant.id) in text and "7100" in text
    assert "is 100 above the plan price" in text
    assert EMAIL not in text


def test_renewal_enterprise_expects_the_latest_successful_payment(pg_client, db_session, fw):
    tenant = _active_tenant(db_session, subscription_tier="enterprise")
    _prior_payment(db_session, tenant, tier="enterprise")  # 1500
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref", amount=1400)
    assert _completed(pg_client, "7100").json() == {"status": "skipped"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_starts_at == NOW - timedelta(days=15)
    fw.charges["7101"] = _charge(transaction_id="7101", reference="renewal-tx-ref-2", amount=1500)
    assert _completed(pg_client, "7101").json() == {"status": "processed"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_starts_at == NOW


def test_enterprise_expected_amount_ignores_other_tiers_and_cycles(pg_client, db_session, fw):
    """A newer non-enterprise or annual payment must not become the enterprise expectation."""
    tenant = _active_tenant(db_session, subscription_tier="enterprise")
    _prior_payment(
        db_session, tenant, tier="enterprise", amount=3000, provider_transaction_id="6000"
    )
    _prior_payment(
        db_session,
        tenant,
        tier="lite",
        amount=1500,
        provider_transaction_id="6001",
        paid_at=NOW - timedelta(days=10),
    )
    _prior_payment(
        db_session,
        tenant,
        tier="enterprise",
        cycle="annual",
        amount=30000,
        provider_transaction_id="6002",
        paid_at=NOW - timedelta(days=5),
    )
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref", amount=1500)
    assert _completed(pg_client, "7100").json() == {"status": "skipped"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_starts_at == NOW - timedelta(days=15)
    fw.charges["7101"] = _charge(transaction_id="7101", reference="renewal-tx-ref-2", amount=3000)
    assert _completed(pg_client, "7101").json() == {"status": "processed"}


def test_enterprise_without_a_matching_payment_fails_closed(pg_client, db_session, fw):
    tenant = _active_tenant(db_session, subscription_tier="enterprise")
    _prior_payment(db_session, tenant, tier="lite")  # not enterprise
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref")
    assert _completed(pg_client, "7100").json() == {"status": "skipped"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_starts_at == NOW - timedelta(days=15)
    assert len(_payments(db_session, tenant)) == 1


def test_renewal_with_an_unknown_expected_price_fails_closed(
    pg_client, db_session, fw, monkeypatch
):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    monkeypatch.setattr(flutterwave_webhooks.PlanService, "get_plan", lambda self, tier: None)
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref")
    messages, sink = _log_errors()
    try:
        resp = _completed(pg_client, "7100")
    finally:
        logger.remove(sink)
    assert resp.json() == {"status": "skipped"}
    assert "7100" in "\n".join(messages)
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_starts_at == NOW - timedelta(days=15)
    assert len(_payments(db_session, tenant)) == 1


def test_reused_tx_ref_of_a_settled_checkout_is_a_renewal_for_that_tenant(
    pg_client, db_session, fw
):
    tenant = _active_tenant(db_session)
    settled = _prior_payment(db_session, tenant, provider_transaction_id="6000")
    # A second charge under the same tx_ref, with a different payer e-mail: no e-mail mapping.
    fw.charges["7100"] = _charge(
        transaction_id="7100", reference=settled.reference, customer_email="payer@example.org"
    )
    resp = _completed(pg_client, "7100")
    assert resp.json() == {"status": "processed"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_starts_at == NOW
    rows = {r.reference: r for r in _payments(db_session, tenant)}
    assert rows["flw_7100"].status == "success"
    assert rows[settled.reference].provider_transaction_id == "6000"
    assert _completed(pg_client, "7100").json() == {"status": "already_processed"}


def test_reused_tx_ref_underpaid_is_skipped(pg_client, db_session, fw):
    tenant = _active_tenant(db_session, subscription_tier="professional")
    settled = _prior_payment(db_session, tenant, provider_transaction_id="6000")
    fw.charges["7100"] = _charge(transaction_id="7100", reference=settled.reference, amount=1500)
    assert _completed(pg_client, "7100").json() == {"status": "skipped"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_starts_at == NOW - timedelta(days=15)


def test_out_of_order_renewal_is_recorded_without_moving_the_period(pg_client, db_session, fw):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    older = NOW - timedelta(days=20)  # before the current period started (NOW - 15 days)
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref", paid_at=older)
    resp = _completed(pg_client, "7100")
    assert resp.json() == {"status": "processed"}
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.subscription_starts_at == NOW - timedelta(days=15)
    assert refreshed.subscription_ends_at == NOW + timedelta(days=18)
    row = next(r for r in _payments(db_session, tenant) if r.reference == "flw_7100")
    assert (row.status, row.paid_at) == ("success", older)
    history = _history(db_session, tenant, "renewal_out_of_order")
    assert len(history) == 1 and history[0].payment_reference == "flw_7100"
    assert _history(db_session, tenant, "upgrade") == []
    assert _completed(pg_client, "7100").json() == {"status": "already_processed"}


def test_out_of_order_renewal_below_the_current_price_is_recorded_success(
    pg_client, db_session, fw
):
    """A late, legitimately paid old-plan renewal ($15 after an upgrade to Professional) is a
    success that does not move the period, not a failed 'below plan price' row."""
    tenant = _active_tenant(db_session, subscription_tier="professional")
    _prior_payment(db_session, tenant)
    older = NOW - timedelta(days=20)
    fw.charges["7100"] = _charge(
        transaction_id="7100", reference="renewal-tx-ref", amount=1500, paid_at=older
    )
    assert _completed(pg_client, "7100").json() == {"status": "processed"}
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.subscription_starts_at == NOW - timedelta(days=15)
    assert refreshed.subscription_ends_at == NOW + timedelta(days=18)
    row = next(r for r in _payments(db_session, tenant) if r.reference == "flw_7100")
    assert (row.status, row.error_message) == ("success", None)
    assert len(_history(db_session, tenant, "renewal_out_of_order")) == 1
    assert row.billing_meta == {"out_of_order": True}
    assert row.paystack_data == {"out_of_order": True}  # non-PII rollback mirror


def test_out_of_order_renewal_below_the_price_floor_is_stored_failed(pg_client, db_session, fw):
    """The floor is the cheapest paid plan (Lite monthly): below it nothing is recorded as a
    success, and the period never moves."""
    tenant = _active_tenant(db_session, subscription_tier="professional")
    _prior_payment(db_session, tenant)
    older = NOW - timedelta(days=20)
    fw.charges["7100"] = _charge(
        transaction_id="7100", reference="renewal-tx-ref", amount=1499, paid_at=older
    )
    messages, sink = _log_errors()
    try:
        resp = _completed(pg_client, "7100")
    finally:
        logger.remove(sink)
    assert resp.json() == {"status": "skipped"}
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.subscription_starts_at == NOW - timedelta(days=15)
    assert refreshed.subscription_ends_at == NOW + timedelta(days=18)
    row = next(r for r in _payments(db_session, tenant) if r.reference == "flw_7100")
    assert (row.status, row.error_message) == ("failed", "Renewal amount below plan price")
    assert _history(db_session, tenant) == []
    text = "\n".join(messages)
    assert str(tenant.id) in text and "7100" in text and EMAIL not in text
    assert _completed(pg_client, "7100").json() == {"status": "already_processed"}


def test_out_of_order_rows_do_not_become_the_enterprise_expectation(pg_client, db_session, fw):
    tenant = _active_tenant(db_session, subscription_tier="enterprise")
    _prior_payment(
        db_session, tenant, tier="enterprise", amount=3000, provider_transaction_id="6000"
    )
    _prior_payment(
        db_session,
        tenant,
        tier="enterprise",
        amount=1500,
        provider_transaction_id="6001",
        paid_at=NOW - timedelta(days=1),
        billing_meta={"out_of_order": True},
    )
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref", amount=1500)
    assert _completed(pg_client, "7100").json() == {"status": "skipped"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_starts_at == NOW - timedelta(days=15)
    fw.charges["7101"] = _charge(transaction_id="7101", reference="renewal-tx-ref-2", amount=3000)
    assert _completed(pg_client, "7101").json() == {"status": "processed"}


def test_out_of_order_rows_do_not_take_part_in_the_email_mapping(pg_client, db_session, fw):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant, provider_transaction_id="6000")  # EMAIL, 15 days ago
    _prior_payment(
        db_session,
        tenant,
        email="late-payer@example.org",
        provider_transaction_id="6001",
        paid_at=NOW - timedelta(days=1),
        billing_meta={"out_of_order": True},
    )
    # The flagged row's e-mail maps to nothing ...
    fw.charges["7100"] = _charge(
        transaction_id="7100", reference="renewal-tx-ref", customer_email="late-payer@example.org"
    )
    assert _completed(pg_client, "7100").json() == {"status": "skipped"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_starts_at == NOW - timedelta(days=15)
    # ... and it does not displace the latest real payment's e-mail.
    fw.charges["7101"] = _charge(transaction_id="7101", reference="renewal-tx-ref-2")
    assert _completed(pg_client, "7101").json() == {"status": "processed"}


def test_failed_charge_via_a_reused_tx_ref_is_reconcile_only(pg_client, db_session, fw, notices):
    tenant = _active_tenant(db_session)
    settled = _prior_payment(db_session, tenant, provider_transaction_id="6000")
    fw.charges["7100"] = _charge(
        transaction_id="7100",
        reference=settled.reference,
        status="failed",
        customer_email="payer@example.org",
    )
    messages, sink = _log_errors()
    try:
        resp = _completed(pg_client, "7100")
    finally:
        logger.remove(sink)
    assert resp.json() == {"status": "skipped"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_status == "active"
    assert len(_payments(db_session, tenant)) == 1
    assert notices == []
    text = "\n".join(messages)
    assert str(tenant.id) in text and "7100" in text and "payer@example.org" not in text


def test_reused_tx_ref_branch_never_applies_to_our_own_renewal_rows(pg_client, db_session, fw):
    """A charge carrying the reference of one of our `flw_` renewal rows is not mapped to that
    row's tenant by the reference alone."""
    tenant = _active_tenant(db_session)
    own = _prior_payment(db_session, tenant, provider_transaction_id="6000", reference="flw_6000")
    fw.charges["7100"] = _charge(
        transaction_id="7100", reference=own.reference, customer_email="payer@example.org"
    )
    assert _completed(pg_client, "7100").json() == {"status": "skipped"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_starts_at == NOW - timedelta(days=15)
    assert len(_payments(db_session, tenant)) == 1


@pytest.mark.parametrize("action", ["cancellation", "downgrade_scheduled"])
def test_renewal_after_a_cancel_or_downgrade_is_logged_but_still_settles(
    pg_client, db_session, fw, action
):
    tenant = _active_tenant(db_session, provider_subscription_id=None)
    _prior_payment(db_session, tenant)
    db_session.add(
        SubscriptionHistory(
            tenant_id=tenant.id,
            action=action,
            previous_tier="lite",
            new_tier="lite",
            previous_status="active",
            new_status="active",
            changed_by_type="user",
            changed_by_name=EMAIL,
            reason="x",
            event_metadata={"provider": "flutterwave", "provider_cancel": "ok"},
        )
    )
    db_session.commit()
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref")
    messages, sink = _log_errors()
    try:
        resp = _completed(pg_client, "7100")
    finally:
        logger.remove(sink)
    assert resp.json() == {"status": "processed"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_starts_at == NOW
    text = "\n".join(messages)
    assert "after a cancellation or downgrade" in text
    assert str(tenant.id) in text and "7100" in text and EMAIL not in text


def test_renewal_without_a_prior_cancel_is_not_flagged(pg_client, db_session, fw):
    tenant = _active_tenant(db_session, provider_subscription_id=None)
    _prior_payment(db_session, tenant)
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref")
    messages, sink = _log_errors()
    try:
        assert _completed(pg_client, "7100").json() == {"status": "processed"}
    finally:
        logger.remove(sink)
    assert "after a cancellation or downgrade" not in "\n".join(messages)


def test_renewal_ambiguous_email_skipped(pg_client, db_session, fw):
    first = _active_tenant(db_session)
    second = _active_tenant(db_session, provider_subscription_id="4343")
    _prior_payment(db_session, first, provider_transaction_id="6000")
    _prior_payment(db_session, second, provider_transaction_id="6001")
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref")
    messages: list[str] = []
    sink = logger.add(lambda m: messages.append(str(m)), level="ERROR")
    try:
        resp = _completed(pg_client, "7100")
    finally:
        logger.remove(sink)
    assert resp.status_code == 200
    assert resp.json() == {"status": "skipped"}
    _capture(
        "webhook_200_skipped_renewal_ambiguous",
        {"event": "charge.completed", "data": {"id": 7100}},
        resp,
    )
    assert len(_payments(db_session, first)) == 1 and len(_payments(db_session, second)) == 1
    db_session.expire_all()
    assert db_session.get(Tenant, first.id).subscription_starts_at == NOW - timedelta(days=15)
    assert "7100" in "\n".join(messages)
    assert EMAIL not in "\n".join(messages)


def test_renewal_unknown_email_skipped(pg_client, db_session, fw):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant, email="someone-else@example.com")
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref")
    resp = _completed(pg_client, "7100")
    assert resp.json() == {"status": "skipped"}
    assert len(_payments(db_session, tenant)) == 1
    assert _history(db_session, tenant) == []


def test_renewal_only_the_latest_payment_email_counts(pg_client, db_session, fw):
    tenant = _active_tenant(db_session)
    old = _prior_payment(db_session, tenant, email=EMAIL, provider_transaction_id="6000")
    old.paid_at = NOW - timedelta(days=45)
    newer = _prior_payment(
        db_session, tenant, email="new-payer@example.com", provider_transaction_id="6001"
    )
    newer.paid_at = NOW - timedelta(days=15)
    db_session.commit()
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref")
    assert _completed(pg_client, "7100").json() == {"status": "skipped"}


def test_renewal_ignores_tenants_on_other_providers(pg_client, db_session, fw):
    tenant = _active_tenant(db_session, billing_provider="paystack", billing_currency="NGN")
    _prior_payment(db_session, tenant)
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref")
    assert _completed(pg_client, "7100").json() == {"status": "skipped"}


def test_non_usd_charge_is_skipped(pg_client, db_session, fw):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref", currency="NGN")
    assert _completed(pg_client, "7100").json() == {"status": "skipped"}
    assert len(_payments(db_session, tenant)) == 1


def test_failed_renewal_sets_past_due(pg_client, db_session, fw, notices):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref", status="failed")
    resp = _completed(pg_client, "7100")
    assert resp.status_code == 200
    assert resp.json() == {"status": "processed"}
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.subscription_status == "past_due"
    assert refreshed.subscription_starts_at == NOW - timedelta(days=15)  # period untouched
    failed = [r for r in _payments(db_session, tenant) if r.status == "failed"]
    assert len(failed) == 1 and failed[0].provider_transaction_id == "7100"
    assert notices == [(tenant.id, failed[0].id)]

    replay = _completed(pg_client, "7100")
    assert replay.json() == {"status": "already_processed"}
    assert len(notices) == 1


@pytest.mark.parametrize(
    ("tenant_kw", "charge_over"),
    [
        ({}, {"amount": 1400}),
        ({"provider_subscription_id": None}, {}),
        ({"subscription_status": "past_due"}, {}),
        ({"subscription_status": "canceled"}, {}),
        ({}, {"raw": {"plan": 999}}),
        ({}, {"raw": {"data": {"payment_plan": "999"}}}),
    ],
    ids=["amount", "no_subscription_id", "past_due", "canceled", "plan", "nested_plan"],
)
def test_failed_charge_that_is_not_the_subscription_renewal_is_skipped(
    pg_client, db_session, fw, notices, tenant_kw, charge_over
):
    tenant = _active_tenant(db_session, **tenant_kw)
    _prior_payment(db_session, tenant)
    status_before = tenant.subscription_status
    fw.charges["7100"] = _charge(
        transaction_id="7100", reference="renewal-tx-ref", status="failed", **charge_over
    )
    messages, sink = _log_errors()
    try:
        resp = _completed(pg_client, "7100")
    finally:
        logger.remove(sink)
    assert resp.status_code == 200
    assert resp.json() == {"status": "skipped"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_status == status_before
    assert len(_payments(db_session, tenant)) == 1
    assert notices == []
    text = "\n".join(messages)
    assert str(tenant.id) in text and "7100" in text and EMAIL not in text


@pytest.mark.parametrize(
    "raw",
    [{}, {"plan": 111}, {"payment_plan": "111"}, {"data": {"plan": {"id": 111}}}, {"plan": None}],
    ids=["absent", "plan", "payment_plan", "nested_dict", "null"],
)
def test_failed_renewal_with_a_matching_or_absent_plan_id_sets_past_due(
    pg_client, db_session, fw, notices, raw
):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    fw.charges["7100"] = _charge(
        transaction_id="7100", reference="renewal-tx-ref", status="failed", raw=raw
    )
    assert _completed(pg_client, "7100").json() == {"status": "processed"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_status == "past_due"
    assert len(notices) == 1


def test_failed_renewal_notification_error_does_not_fail_the_webhook(
    pg_client, db_session, fw, monkeypatch
):
    async def boom(self, *args, **kwargs):
        raise RuntimeError("smtp down")

    monkeypatch.setattr(EmailNotificationService, "send_payment_failure_notification", boom)
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref", status="failed")
    assert _completed(pg_client, "7100").status_code == 200
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_status == "past_due"


def test_pending_renewal_charge_is_skipped(pg_client, db_session, fw):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    fw.charges["7100"] = _charge(
        transaction_id="7100", reference="renewal-tx-ref", status="pending"
    )
    assert _completed(pg_client, "7100").json() == {"status": "skipped"}
    assert len(_payments(db_session, tenant)) == 1


# ---- subscription.cancelled ---------------------------------------------------------------


def test_subscription_cancelled_sets_end_of_period_once(pg_client, db_session, fw):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    data = {"id": 4242, "customer": {"email": EMAIL}}
    request = {"event": "subscription.cancelled", "data": data}

    resp = _post(pg_client, "subscription.cancelled", data)
    assert resp.status_code == 200
    assert resp.json() == {"status": "processed"}
    _capture("webhook_200_subscription_cancelled", request, resp)

    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.subscription_status == "active"  # lazy expiry flips it at the period end
    assert refreshed.subscription_ends_at == NOW - timedelta(days=15) + timedelta(days=30)
    assert refreshed.provider_subscription_id is None
    rows = _history(db_session, tenant, "cancellation")
    assert len(rows) == 1
    assert (rows[0].changed_by_type, rows[0].changed_by_name) == ("webhook", "Flutterwave Webhook")

    replay = _post(pg_client, "subscription.cancelled", data)
    assert replay.status_code == 200
    assert replay.json() == {"status": "skipped"}
    assert len(_history(db_session, tenant, "cancellation")) == 1
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_ends_at == refreshed.subscription_ends_at


def test_subscription_cancelled_acts_only_after_the_provider_confirms_it_stopped(
    pg_client, db_session, fw
):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    data = {"id": 4242, "customer": {"email": EMAIL}}
    _post(pg_client, "subscription.cancelled", data)
    assert fw.subscription_checks == ["4242"]
    assert len(_history(db_session, tenant, "cancellation")) == 1


@pytest.mark.parametrize("status", ["active", "", "paused", "inactive"])
def test_subscription_cancelled_not_confirmed_by_the_provider_is_skipped(
    pg_client, db_session, fw, status
):
    """A forged or premature event cannot end a live subscription's period."""
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    fw.subscription_status = status
    resp = _post(pg_client, "subscription.cancelled", {"id": 4242, "customer": {"email": EMAIL}})
    assert resp.status_code == 200
    assert resp.json() == {"status": "skipped"}
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.provider_subscription_id == "4242"
    assert refreshed.subscription_ends_at == NOW + timedelta(days=18)
    assert _history(db_session, tenant, "cancellation") == []


def test_subscription_cancelled_provider_error_is_skipped_with_ids_only_never_a_5xx(
    pg_client, db_session, fw
):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    fw.subscription_error = ProviderError("upstream said: secret", status_code=503)
    messages, sink = _log_errors()
    try:
        resp = _post(
            pg_client, "subscription.cancelled", {"id": 4242, "customer": {"email": EMAIL}}
        )
    finally:
        logger.remove(sink)
    assert resp.status_code == 200
    assert resp.json() == {"status": "skipped"}
    text = "\n".join(m for m in messages if "4242" in m)
    assert str(tenant.id) in text and "ProviderError" in text
    assert EMAIL not in text and "secret" not in text
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).provider_subscription_id == "4242"
    assert _history(db_session, tenant, "cancellation") == []


def test_subscription_cancelled_without_an_id_cannot_be_confirmed_and_is_skipped(
    pg_client, db_session, fw
):
    tenant = _active_tenant(db_session, provider_subscription_id=None)
    _prior_payment(db_session, tenant)
    resp = _post(pg_client, "subscription.cancelled", {"customer": {"email": EMAIL}})
    assert resp.json() == {"status": "skipped"}
    assert fw.subscription_checks == []
    assert _history(db_session, tenant, "cancellation") == []


def test_subscription_cancelled_after_period_end_ends_now(pg_client, db_session, fw):
    tenant = _active_tenant(db_session, subscription_starts_at=NOW - timedelta(days=40))
    _prior_payment(db_session, tenant)
    resp = _post(pg_client, "subscription.cancelled", {"id": 4242, "customer": {"email": EMAIL}})
    assert resp.json() == {"status": "processed"}
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).subscription_ends_at == NOW


def test_subscription_cancelled_for_a_replaced_subscription_is_ignored(pg_client, db_session, fw):
    """Upgrading cancels the old plan: its cancelled event must not end the new period."""
    tenant = _active_tenant(db_session, provider_subscription_id="9001")
    _prior_payment(db_session, tenant)
    resp = _post(pg_client, "subscription.cancelled", {"id": 4242, "customer": {"email": EMAIL}})
    assert resp.json() == {"status": "skipped"}
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.provider_subscription_id == "9001"
    assert refreshed.subscription_ends_at == NOW + timedelta(days=18)
    assert _history(db_session, tenant, "cancellation") == []


def test_subscription_cancelled_without_an_id_is_ignored_when_the_tenant_has_one(
    pg_client, db_session, fw
):
    tenant = _active_tenant(db_session, provider_subscription_id="9001")
    _prior_payment(db_session, tenant)
    data = {"customer": {"email": EMAIL}}
    resp = _post(pg_client, "subscription.cancelled", data)
    assert resp.json() == {"status": "skipped"}
    _capture(
        "webhook_200_skipped_cancel_without_id",
        {"event": "subscription.cancelled", "data": data},
        resp,
    )
    db_session.expire_all()
    refreshed = db_session.get(Tenant, tenant.id)
    assert refreshed.provider_subscription_id == "9001"
    assert refreshed.subscription_ends_at == NOW + timedelta(days=18)
    assert _history(db_session, tenant, "cancellation") == []


def test_subscription_cancelled_ambiguous_or_unknown_email_skipped(pg_client, db_session, fw):
    first = _active_tenant(db_session)
    second = _active_tenant(db_session, provider_subscription_id="4343")
    _prior_payment(db_session, first, provider_transaction_id="6000")
    _prior_payment(db_session, second, provider_transaction_id="6001")
    # Id 5555 is recorded on nobody, so the e-mail mapping decides.
    messages, sink = _log_errors()
    try:
        resp = _post(
            pg_client, "subscription.cancelled", {"id": 5555, "customer": {"email": EMAIL}}
        )
        assert resp.json() == {"status": "skipped"}
        assert "matched 2 tenants" in "\n".join(messages)
        other = {"id": 5555, "customer": {"email": "nobody@example.com"}}
        resp = _post(pg_client, "subscription.cancelled", other)
        assert resp.json() == {"status": "skipped"}
        assert "matched 0 tenants" in "\n".join(messages)
    finally:
        logger.remove(sink)
    assert _history(db_session, first, "cancellation") == []
    assert _history(db_session, second, "cancellation") == []


def test_subscription_cancelled_without_an_email_is_skipped(pg_client, db_session, fw):
    resp = _post(pg_client, "subscription.cancelled", {"id": 4242})
    assert resp.json() == {"status": "skipped"}


# ---- disputes -----------------------------------------------------------------------------


@pytest.mark.parametrize("event", ["chargeback.created", "charge.dispute.create"])
def test_dispute_event_holds_the_owning_tenants_reward(
    pg_client, db_session, fw, monkeypatch, event
):
    calls: list = []
    monkeypatch.setattr(
        referral_rewards, "record_dispute", lambda db, tenant_id: calls.append(tenant_id)
    )
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant, provider_transaction_id="6000")
    resp = _post(pg_client, event, {"transaction_id": 6000})
    assert resp.status_code == 200
    assert resp.json() == {"status": "processed"}
    assert calls == [tenant.id]
    assert fw.verified == []


def test_dispute_event_maps_by_tx_ref(pg_client, db_session, fw, monkeypatch):
    calls: list = []
    monkeypatch.setattr(
        referral_rewards, "record_dispute", lambda db, tenant_id: calls.append(tenant_id)
    )
    tenant = _active_tenant(db_session)
    prior = _prior_payment(db_session, tenant)
    resp = _post(pg_client, "chargeback.created", {"tx_ref": prior.reference})
    assert resp.json() == {"status": "processed"}
    assert calls == [tenant.id]


def test_dispute_event_never_maps_by_the_events_own_id(pg_client, db_session, fw, monkeypatch):
    """`id` of a dispute event may be the dispute's: it must not hit another tenant's payment."""
    calls: list = []
    monkeypatch.setattr(
        referral_rewards, "record_dispute", lambda db, tenant_id: calls.append(tenant_id)
    )
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant, provider_transaction_id="6000")
    messages, sink = _log_errors()
    try:
        resp = _post(pg_client, "chargeback.created", {"id": 6000})
    finally:
        logger.remove(sink)
    assert resp.json() == {"status": "skipped"}
    assert calls == []
    assert "unmapped dispute" in "\n".join(messages)


def test_dispute_event_for_an_unknown_transaction_is_skipped(
    pg_client, db_session, fw, monkeypatch
):
    calls: list = []
    monkeypatch.setattr(
        referral_rewards, "record_dispute", lambda db, tenant_id: calls.append(tenant_id)
    )
    resp = _post(pg_client, "chargeback.created", {"transaction_id": 123456})
    assert resp.json() == {"status": "skipped"}
    assert calls == []


# ---- hygiene ------------------------------------------------------------------------------


def test_response_never_echoes_payload_data(pg_client, db_session, fw):
    tenant = _tenant(db_session)
    tx = _pending(db_session, tenant)
    fw.charges["7001"] = _charge(reference=tx.reference)
    resp = _completed(pg_client, secret="payload-secret-value", email="leak@example.com")
    assert "payload-secret-value" not in resp.text
    assert "leak@example.com" not in resp.text
    assert EMAIL not in resp.text


def test_paystack_route_unchanged(pg_client, db_session):
    resp = pg_client.post(
        PAYSTACK_HOOK, content=b"{}", headers={"x-paystack-signature": "not-a-valid-signature"}
    )
    assert resp.status_code == 400
    assert resp.json() == {"error": "Invalid signature"}


def test_renewal_settle_failure_logs_ids_and_reraises_so_flutterwave_retries(
    pg_client, db_session, fw, monkeypatch
):
    tenant = _active_tenant(db_session)
    _prior_payment(db_session, tenant)
    tenant_id = tenant.id
    fw.charges["7100"] = _charge(transaction_id="7100", reference="renewal-tx-ref", amount=1500)

    def boom(*args, **kwargs):
        raise RuntimeError("boom with owner@example.com inside")

    monkeypatch.setattr(flutterwave_webhooks, "settle_successful_charge", boom)
    messages, sink = _log_errors()
    try:
        resp = _completed(pg_client, "7100")
    finally:
        logger.remove(sink)
    assert resp.status_code == 500  # propagated: the transient failure is retried
    assert resp.json() == {"status": "error", "message": "Event processing failed; retry"}
    text = "\n".join(m for m in messages if "7100" in m)
    assert str(tenant_id) in text and "RuntimeError" in text
    assert "owner@example.com" not in text
    db_session.expire_all()
    stored = db_session.scalars(
        select(PaymentTransaction.provider_transaction_id).where(
            PaymentTransaction.tenant_id == tenant_id
        )
    ).all()
    assert "7100" not in stored  # no row stored: Flutterwave's retry settles it afresh
