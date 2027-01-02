"""How a payment row stores provider data and billing bookkeeping (no readable provider JSON)."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.config import settings
from app.db.models.payment import (
    BILLING_META_KEYS,
    PAYSTACK_DATA_ALLOWED_KEYS,
    PaymentTransaction,
    validate_billing_meta,
)
from app.db.models.tenant import Tenant, TenantCapabilities
from app.services.billing import enterprise, upgrade_credit
from app.services.billing.payment_data import (
    card_fingerprint,
    get_billing_meta,
    payload_fingerprint,
    record_provider_payload,
    set_billing_meta,
    stripped_payload_json,
)
from app.services.paystack_service import PaystackService
from app.services.subscription_service import SubscriptionService

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

# A Paystack charge.success `data` object with every kind of PII it carries (all placeholders).
CHARGE = {
    "id": 4099260516,
    "domain": "test",
    "status": "success",
    "reference": "ref_placeholder",
    "amount": 5000000,
    "currency": "NGN",
    "gateway_response": "Successful",
    "fees": 7500,
    "channel": "card",
    "paid_at": "2026-12-01T12:00:00.000Z",
    "ip_address": "203.0.113.9",
    "customer": {"id": 1, "email": "buyer@example.com", "customer_code": "CUS_placeholder"},
    "authorization": {
        "authorization_code": "AUTH_placeholder",
        "bin": "408408",
        "last4": "4081",
        "bank": "TEST BANK",
        "card_type": "visa",
        "signature": "SIG_placeholder_card_a",
    },
}


def _row(**kw) -> PaymentTransaction:
    return PaymentTransaction(
        tenant_id=uuid4(),
        reference=f"ref_{uuid4().hex[:10]}",
        amount=100,
        tier="lite",
        billing_cycle="monthly",
        **kw,
    )


# ---- billing_meta is a closed whitelist -----------------------------------------------------


def test_every_whitelisted_key_is_accepted_and_nothing_else():
    assert validate_billing_meta({k: 1 for k in BILLING_META_KEYS})
    assert validate_billing_meta(None) is None
    with pytest.raises(ValueError, match="unknown keys: customer"):
        validate_billing_meta({"offer_id": "x", "customer": {"email": "a@example.com"}})


def test_the_model_rejects_unknown_keys_on_every_write():
    with pytest.raises(ValueError, match="unknown keys: authorization"):
        _row(billing_meta={"authorization": {}})
    row = _row()
    with pytest.raises(ValueError):
        row.billing_meta = {"email": "a@example.com"}
    with pytest.raises(ValueError):
        set_billing_meta(row, {"signature": "x"})
    set_billing_meta(row, {"out_of_order": True})
    assert row.billing_meta == {"out_of_order": True}
    set_billing_meta(row, {})  # empty is stored as NULL, not {}
    assert row.billing_meta is None


def test_no_provider_payload_key_is_whitelisted_as_bookkeeping():
    assert not BILLING_META_KEYS & {"customer", "authorization", "email", "ip_address", "signature"}


# ---- the fingerprint -------------------------------------------------------------------------


def test_fingerprint_is_a_keyed_hash_not_the_signature():
    fp = card_fingerprint("SIG_placeholder_card_a")
    assert fp and len(fp) == 64 and "SIG_placeholder_card_a" not in fp
    assert fp == card_fingerprint("  SIG_placeholder_card_a  ")  # whitespace-insensitive
    assert fp != card_fingerprint("SIG_placeholder_card_b")
    import hashlib

    assert fp != hashlib.sha256(b"SIG_placeholder_card_a").hexdigest()  # not an unkeyed hash


def test_fingerprint_depends_on_the_pepper(monkeypatch):
    derived = card_fingerprint("SIG_x")
    monkeypatch.setattr(settings, "CARD_FINGERPRINT_KEY", "pepper-one")
    one = card_fingerprint("SIG_x")
    monkeypatch.setattr(settings, "CARD_FINGERPRINT_KEY", "pepper-two")
    assert len({derived, one, card_fingerprint("SIG_x")}) == 3


@pytest.mark.parametrize("bad", [None, "", "   ", 123, ["x"], {"a": 1}])
def test_unusable_signatures_have_no_fingerprint(bad):
    assert card_fingerprint(bad) is None


@pytest.mark.parametrize(
    "payload",
    [None, {}, {"authorization": None}, {"authorization": "x"}, {"authorization": {}}, [1]],
)
def test_payloads_without_a_card_have_no_fingerprint(payload):
    assert payload_fingerprint(payload) is None


# ---- record_provider_payload -----------------------------------------------------------------


def test_record_stores_only_the_stripped_copy_the_hash_and_no_plaintext():
    row = _row()
    record_provider_payload(row, CHARGE)
    stored = json.loads(row.paystack_data_encrypted)
    assert set(stored) <= PAYSTACK_DATA_ALLOWED_KEYS
    assert stored["reference"] == "ref_placeholder" and stored["amount"] == 5000000
    # kept for support and disputes: Paystack's transaction id and the gateway outcome text
    assert stored["id"] == 4099260516 and stored["gateway_response"] == "Successful"
    assert "fees" not in stored  # not needed: the amount is on the row
    blob = json.dumps(stored)
    for pii in ("buyer@example.com", "CUS_placeholder", "203.0.113.9", "4081", "SIG_placeholder"):
        assert pii not in blob
    assert row.card_fingerprint_hash == payload_fingerprint(CHARGE)


def test_record_without_a_card_keeps_an_existing_fingerprint():
    row = _row(card_fingerprint_hash="a" * 64)
    record_provider_payload(row, {"reference": "r", "channel": "bank"})
    assert row.card_fingerprint_hash == "a" * 64


def test_record_with_nothing_allowed_stores_no_encrypted_copy():
    row = _row()
    record_provider_payload(row, {"customer": {"email": "a@example.com"}})
    assert row.paystack_data_encrypted is None
    assert stripped_payload_json("not a dict") is None


def test_record_keeps_billing_meta_untouched():
    row = _row(billing_meta={"upgrade_credit_minor": 5})
    record_provider_payload(row, CHARGE)
    assert row.billing_meta == {"upgrade_credit_minor": 5}


def test_get_billing_meta_never_returns_none():
    assert get_billing_meta(_row()) == {}
    assert get_billing_meta(_row(billing_meta={"out_of_order": True})) == {"out_of_order": True}


def test_readers_use_billing_meta():
    tenant = SimpleNamespace(
        subscription_starts_at=NOW - timedelta(days=3), provider_subscription_id="4242"
    )
    row = _row(billing_meta=upgrade_credit.credit_metadata(750, tenant, NOW))
    assert upgrade_credit.has_credit(row)
    assert upgrade_credit._credit_amount(row) == 750
    offer = _row(billing_meta={"offer_id": str(uuid4()), "provider_plan_id": "PLN_x"})
    assert enterprise.has_offer(offer) and enterprise.pending_plan_id(offer) == "PLN_x"
    assert not enterprise.has_offer(_row())


# ---- the Paystack downgrade write path -------------------------------------------------------


@pytest.mark.asyncio
async def test_downgrade_stores_the_new_subscription_encrypted_not_readable(
    db_session, monkeypatch
):
    tenant = Tenant(
        name=f"t-{uuid4().hex[:8]}",
        display_name="Downgrade Test",
        api_key_hash="dummy",
        subscription_tier="professional",
        subscription_status="active",
        billing_cycle="monthly",
        billing_provider="paystack",
        billing_currency="NGN",
        subscription_starts_at=NOW - timedelta(days=5),
    )
    db_session.add(tenant)
    db_session.flush()
    db_session.add(TenantCapabilities(tenant_id=tenant.id))
    db_session.add(
        PaymentTransaction(
            tenant_id=tenant.id,
            reference=f"ref_{uuid4().hex[:10]}",
            amount=100,
            tier="professional",
            billing_cycle="monthly",
            status="success",
            customer_code="CUS_placeholder",
            subscription_code="SUB_old_placeholder",
            authorization_code="AUTH_placeholder",
        )
    )
    db_session.commit()

    async def fake_create_subscription(self, customer_code, plan_code, authorization_code):
        return {
            "subscription_code": "SUB_new_placeholder",
            "status": "active",
            "customer": {"email": "buyer@example.com"},
            "email_token": "TOKEN_placeholder",
        }

    monkeypatch.setattr(PaystackService, "create_subscription", fake_create_subscription)
    monkeypatch.setattr(PaystackService, "get_plan_code", lambda self, tier, cycle: "PLN_x")

    await SubscriptionService(db_session).downgrade_subscription(tenant.id, "lite")

    new = (
        db_session.query(PaymentTransaction)
        .filter(PaymentTransaction.subscription_code == "SUB_new_placeholder")
        .one()
    )
    raw = (
        db_session.execute(
            text("SELECT paystack_data_encrypted FROM payment_transactions WHERE id = :i"),
            {"i": new.id},
        )
        .mappings()
        .one()
    )
    assert "buyer@example.com" not in raw["paystack_data_encrypted"]
    assert "TOKEN_placeholder" not in raw["paystack_data_encrypted"]
    assert json.loads(new.paystack_data_encrypted) == {"status": "active"}
