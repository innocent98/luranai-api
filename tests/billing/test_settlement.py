"""Settlement core + Paystack charge.success hooks (Postgres: the handler takes a row lock)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db.models.billing_flag import BillingReviewFlag
from app.db.models.payment import PaymentTransaction
from app.db.models.referral import (
    AttributionSource,
    Marketer,
    MarketerStatus,
    ReferralAttribution,
    ReferralReward,
)
from app.db.models.subscription import SubscriptionHistory
from app.db.models.tenant import Tenant, TenantCapabilities
from app.services.billing import settlement
from app.services.billing.providers.base import VerifiedCharge
from app.services.billing.settlement import (
    USD_GRACE,
    flag_foreign_card_on_first_naira_charge,
    period_length,
    settle_successful_charge,
)
from app.services.referral import rewards as referral_rewards
from app.services.webhook_handler_service import WebhookHandlerService

T = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)


def _tenant(db, *, tier="trial", status="trial_expired", currency=None, provider=None):
    tenant = Tenant(
        name=f"t-{uuid4().hex[:8]}",
        display_name="Settlement Test",
        api_key_hash="dummy",
        subscription_tier=tier,
        subscription_status=status,
        billing_currency=currency,
        billing_provider=provider,
    )
    db.add(tenant)
    db.flush()
    db.add(TenantCapabilities(tenant_id=tenant.id))
    db.flush()
    return tenant


def _tx(db, tenant, *, currency="NGN", provider="paystack", tier="lite", amount=1_000_000):
    tx = PaymentTransaction(
        tenant_id=tenant.id,
        reference=f"ref_{uuid4().hex[:12]}",
        amount=amount,
        currency=currency,
        provider=provider,
        tier=tier,
        billing_cycle="monthly",
        status="pending",
    )
    db.add(tx)
    db.commit()
    return tx


def _charge(tx, *, card_country=None, paid_at=T):
    return VerifiedCharge(
        provider=tx.provider,
        transaction_id=f"fw_{uuid4().hex[:8]}",
        reference=tx.reference,
        status="success",
        amount=tx.amount,
        currency=tx.currency,
        customer_email="buyer@example.com",
        card_country=card_country,
        paid_at=paid_at,
        raw={},
    )


def _payload(reference, country=None):
    auth = {"authorization_code": "AUTH_placeholder"}
    if country is not None:
        auth["country_code"] = country
    return {
        "reference": reference,
        "channel": "card",
        "customer": {"email": "buyer@example.com", "customer_code": "CUS_placeholder"},
        "authorization": auth,
    }


def _flags(db, tenant_id):
    db.expire_all()
    return list(
        db.execute(
            select(BillingReviewFlag).where(BillingReviewFlag.tenant_id == tenant_id)
        ).scalars()
    )


def test_period_length_and_grace():
    assert period_length("monthly") == timedelta(days=30)
    assert period_length("annual") == timedelta(days=365)
    assert USD_GRACE == timedelta(days=3)


def test_settle_usd_extends_period_and_locks(db_session):
    tenant = _tenant(db_session)
    tx = _tx(db_session, tenant, currency="USD", provider="flutterwave", amount=1500)

    settle_successful_charge(db_session, tx, _charge(tx), actor_name="Flutterwave Webhook")
    db_session.commit()
    db_session.refresh(tenant)
    db_session.refresh(tx)

    assert tenant.subscription_tier == "lite"
    assert tenant.subscription_status == "active"
    assert tenant.subscription_starts_at == T
    assert tenant.subscription_ends_at == T + timedelta(days=33)
    assert tenant.billing_currency == "USD"
    assert tenant.billing_currency_locked_at == T
    assert tenant.billing_provider == "flutterwave"
    assert tx.status == "success"
    assert tx.paid_at == T
    assert tx.provider_transaction_id.startswith("fw_")
    rows = db_session.query(SubscriptionHistory).filter_by(tenant_id=tenant.id).all()
    assert len(rows) == 1
    assert rows[0].changed_by_name == "Flutterwave Webhook"
    assert rows[0].new_tier == "lite"


def test_settlement_moves_lapsed_ngn_tenant_to_usd(db_session):
    tenant = _tenant(
        db_session, tier="lite", status="canceled", currency="NGN", provider="paystack"
    )
    tx = _tx(db_session, tenant, currency="USD", provider="flutterwave", amount=1500)

    settle_successful_charge(db_session, tx, _charge(tx), actor_name="Flutterwave Webhook")
    db_session.commit()
    db_session.refresh(tenant)

    assert tenant.billing_currency == "USD"
    assert tenant.billing_provider == "flutterwave"
    assert tenant.subscription_status == "active"


def test_settle_usd_does_not_flag_foreign_card(db_session):
    tenant = _tenant(db_session)
    tx = _tx(db_session, tenant, currency="USD", provider="flutterwave", amount=1500)
    settle_successful_charge(
        db_session, tx, _charge(tx, card_country="GB"), actor_name="Flutterwave Webhook"
    )
    assert _flags(db_session, tenant.id) == []


def test_paystack_first_charge_foreign_card_flags_once(db_session):
    tenant = _tenant(db_session)
    first = _tx(db_session, tenant)
    handler = WebhookHandlerService(db_session)

    result = handler.handle_event("charge.success", _payload(first.reference, "gb"))

    assert result["status"] == "success"
    flags = _flags(db_session, tenant.id)
    assert len(flags) == 1
    assert flags[0].card_country == "GB"
    assert flags[0].status == "open"
    assert flags[0].reason == "non_ng_card_on_naira"
    assert flags[0].payment_id == first.id
    db_session.refresh(tenant)
    assert tenant.subscription_tier == "lite"  # money taken, never cancelled

    renewal = _tx(db_session, tenant)
    handler.handle_event("charge.success", _payload(renewal.reference, "GB"))
    assert len(_flags(db_session, tenant.id)) == 1


def test_flag_helper_unique_violation_returns_none(db_session):
    tenant = _tenant(db_session)
    tx = _tx(db_session, tenant)
    tx.status = "success"
    tx.paid_at = T
    db_session.commit()

    first = flag_foreign_card_on_first_naira_charge(db_session, tenant.id, tx, "US")
    assert first is not None
    assert flag_foreign_card_on_first_naira_charge(db_session, tenant.id, tx, "US") is None
    assert len(_flags(db_session, tenant.id)) == 1


def test_flag_not_raised_when_earlier_success_exists(db_session):
    tenant = _tenant(db_session)
    earlier = _tx(db_session, tenant)
    earlier.status = "success"
    earlier.paid_at = T - timedelta(days=30)
    current = _tx(db_session, tenant)
    current.status = "success"
    current.paid_at = T
    db_session.commit()

    assert flag_foreign_card_on_first_naira_charge(db_session, tenant.id, current, "GB") is None
    assert _flags(db_session, tenant.id) == []


def test_flag_missing_empty_or_invalid_country_no_flag(db_session):
    tenant = _tenant(db_session)
    tx = _tx(db_session, tenant)
    tx.status = "success"
    tx.paid_at = T
    db_session.commit()
    for value in (None, "", "  ", "GBR", "NG", "ng"):
        assert flag_foreign_card_on_first_naira_charge(db_session, tenant.id, tx, value) is None
    assert _flags(db_session, tenant.id) == []


def test_paystack_ng_card_no_flag(db_session):
    tenant = _tenant(db_session)
    tx = _tx(db_session, tenant)
    WebhookHandlerService(db_session).handle_event("charge.success", _payload(tx.reference, "NG"))
    assert _flags(db_session, tenant.id) == []


def test_paystack_missing_country_no_flag(db_session):
    tenant = _tenant(db_session)
    tx = _tx(db_session, tenant)
    WebhookHandlerService(db_session).handle_event("charge.success", _payload(tx.reference))
    assert _flags(db_session, tenant.id) == []


def test_paystack_charge_locks_ngn_and_sets_provider(db_session):
    tenant = _tenant(db_session, tier="lite", status="canceled", currency="USD")
    tx = _tx(db_session, tenant)

    WebhookHandlerService(db_session).handle_event("charge.success", _payload(tx.reference, "NG"))
    db_session.refresh(tenant)
    db_session.refresh(tx)

    assert tenant.billing_currency == "NGN"
    assert tenant.billing_provider == "paystack"
    assert tenant.billing_currency_locked_at == tx.paid_at


def test_create_transaction_defaults_and_overrides(db_session):
    tenant = _tenant(db_session)
    handler = WebhookHandlerService(db_session)
    default = handler.create_transaction(tenant.id, f"r_{uuid4().hex[:8]}", 100, "lite", "monthly")
    assert (default.currency, default.provider) == ("NGN", "paystack")
    usd = handler.create_transaction(
        tenant.id, f"r_{uuid4().hex[:8]}", 1500, "lite", "monthly", currency="USD",
        provider="flutterwave",
    )  # fmt: skip
    assert (usd.currency, usd.provider) == ("USD", "flutterwave")


def test_referral_reward_from_usd_settlement(db_session, monkeypatch):
    tenant = _tenant(db_session)
    marketer = Marketer(
        name="Marketer",
        email=f"m_{uuid4().hex[:6]}@marketer-co.example",
        code=f"code-{uuid4().hex[:8]}",
        status=MarketerStatus.ACTIVE,
    )
    db_session.add(marketer)
    db_session.flush()
    db_session.add(
        ReferralAttribution(
            tenant_id=tenant.id,
            marketer_id=marketer.id,
            source=AttributionSource.COOKIE,
            self_referral=False,
            attributed_at=T - timedelta(days=10),
        )
    )
    tenant.created_at = T - timedelta(days=10)
    tx = _tx(db_session, tenant, currency="USD", provider="flutterwave", amount=1500)

    calls = []
    original = referral_rewards.create_reward_for_first_payment

    def spy(db, tenant_id, reference, paid_at):
        calls.append(reference)
        return original(db, tenant_id, reference, paid_at)

    monkeypatch.setattr(settlement.referral_rewards, "create_reward_for_first_payment", spy)

    reward_id = settle_successful_charge(db_session, tx, _charge(tx), actor_name="FW")
    db_session.commit()

    assert calls == [tx.reference]
    assert reward_id is not None
    reward = db_session.get(ReferralReward, reward_id)
    assert reward.amount_kobo == 500_000


def test_settle_is_atomic_rollback_persists_nothing(db_session):
    tenant = _tenant(db_session)
    tx = _tx(db_session, tenant, currency="USD", provider="flutterwave", amount=1500)

    unit = db_session.begin_nested()  # the caller's unit of work
    settle_successful_charge(db_session, tx, _charge(tx), actor_name="FW")
    unit.rollback()  # the caller's later failure: any internal commit would have escaped this
    db_session.refresh(tenant)
    db_session.refresh(tx)

    assert tx.status == "pending"
    assert tenant.subscription_tier == "trial"
    assert tenant.subscription_ends_at is None
    assert tenant.billing_provider is None
    assert db_session.query(SubscriptionHistory).filter_by(tenant_id=tenant.id).count() == 0


def test_settle_sets_status_and_period_in_same_unit(db_session):
    tenant = _tenant(db_session)
    tx = _tx(db_session, tenant, currency="USD", provider="flutterwave", amount=1500)
    settle_successful_charge(db_session, tx, _charge(tx), actor_name="FW")
    # Still uncommitted: the pending state is visible in the same session, all together.
    assert tx.status == "success"
    assert tenant.subscription_status == "active"
    assert tenant.subscription_ends_at == T + timedelta(days=33)


def test_settle_propagates_upgrade_failure(db_session):
    tenant = _tenant(db_session)
    tx = _tx(db_session, tenant, tier="no-such-tier", currency="USD", provider="flutterwave")
    unit = db_session.begin_nested()
    with pytest.raises(ValueError):
        settle_successful_charge(db_session, tx, _charge(tx), actor_name="FW")
    unit.rollback()
    db_session.refresh(tx)
    assert tx.status == "pending"


def test_flag_fires_on_first_naira_charge_after_usd(db_session):
    tenant = _tenant(db_session)
    usd = _tx(db_session, tenant, currency="USD", provider="flutterwave", amount=1500)
    usd.status = "success"
    usd.paid_at = T - timedelta(days=30)
    db_session.commit()
    ngn = _tx(db_session, tenant)
    WebhookHandlerService(db_session).handle_event("charge.success", _payload(ngn.reference, "GB"))
    assert len(_flags(db_session, tenant.id)) == 1


def test_paystack_skips_non_paystack_transaction(db_session):
    tenant = _tenant(db_session)
    tx = _tx(db_session, tenant, currency="USD", provider="flutterwave", amount=1500)
    result = WebhookHandlerService(db_session).handle_event(
        "charge.success", _payload(tx.reference)
    )
    assert result == {"status": "skipped", "message": "Not a Paystack transaction"}
    db_session.refresh(tx)
    db_session.refresh(tenant)
    assert tx.status == "pending"
    assert tenant.subscription_tier == "trial"


def test_paystack_skips_currency_mismatch(db_session):
    tenant = _tenant(db_session)
    tx = _tx(db_session, tenant)
    payload = _payload(tx.reference)
    payload["currency"] = "USD"
    result = WebhookHandlerService(db_session).handle_event("charge.success", payload)
    assert result == {"status": "skipped", "message": "Not a Paystack transaction"}
    db_session.refresh(tx)
    assert tx.status == "pending"


def test_paystack_matching_currency_settles(db_session):
    tenant = _tenant(db_session)
    tx = _tx(db_session, tenant)
    payload = _payload(tx.reference)
    payload["currency"] = "NGN"
    result = WebhookHandlerService(db_session).handle_event("charge.success", payload)
    assert result["status"] == "success"


def test_raising_flag_helper_keeps_payment_and_history(db_session, monkeypatch):
    tenant = _tenant(db_session)
    tx = _tx(db_session, tenant, currency="USD", provider="flutterwave", amount=1500)

    def boom(*a, **k):
        raise RuntimeError("flag boom")

    monkeypatch.setattr(settlement, "flag_foreign_card_on_first_naira_charge", boom)
    settle_successful_charge(db_session, tx, _charge(tx, card_country="GB"), actor_name="FW")
    db_session.commit()
    assert tx.status == "success"
    assert db_session.query(SubscriptionHistory).filter_by(tenant_id=tenant.id).count() == 1

    ngn_tenant = _tenant(db_session)
    ngn = _tx(db_session, ngn_tenant)
    result = WebhookHandlerService(db_session).handle_event(
        "charge.success", _payload(ngn.reference, "GB")
    )
    assert result["status"] == "success"
    assert db_session.query(SubscriptionHistory).filter_by(tenant_id=ngn_tenant.id).count() == 1


def test_create_transaction_billing_meta_is_written_with_the_row(db_session):
    tenant = _tenant(db_session)
    handler = WebhookHandlerService(db_session)
    plain = handler.create_transaction(tenant.id, f"r_{uuid4().hex[:8]}", 100, "lite", "monthly")
    assert plain.billing_meta is None and plain.paystack_data is None
    marked = handler.create_transaction(
        tenant.id,
        f"r_{uuid4().hex[:8]}",
        100,
        "lite",
        "monthly",
        billing_meta={"upgrade_credit_minor": 5},
    )
    db_session.expire_all()
    row = db_session.get(type(marked), marked.id)
    assert row.billing_meta == {"upgrade_credit_minor": 5}
    assert row.paystack_data == {"upgrade_credit_minor": 5}  # non-PII rollback mirror


def test_create_transaction_refuses_an_unknown_billing_meta_key(db_session):
    tenant = _tenant(db_session)
    with pytest.raises(ValueError, match="unknown keys: authorization"):
        WebhookHandlerService(db_session).create_transaction(
            tenant.id,
            f"r_{uuid4().hex[:8]}",
            100,
            "lite",
            "monthly",
            billing_meta={"authorization": {"signature": "x"}},
        )


# --- fix wave B / G1: Paystack settlement clears subscription_ends_at -------------------------


@pytest.mark.parametrize("prior_currency", ["NGN", "USD"])
def test_paystack_settlement_clears_past_ends_at(db_session, prior_currency):
    from types import SimpleNamespace

    from app.api.deps import verify_subscription_active
    from app.services.billing.currency import has_active_paid_subscription

    tenant = _tenant(
        db_session,
        tier="lite",
        status="canceled",
        currency=prior_currency,
        provider="flutterwave" if prior_currency == "USD" else "paystack",
    )
    tenant.subscription_ends_at = datetime.now(UTC) - timedelta(days=5)
    db_session.commit()
    tx = _tx(db_session, tenant)

    WebhookHandlerService(db_session).handle_event("charge.success", _payload(tx.reference, "NG"))
    db_session.expire_all()
    db_session.refresh(tenant)

    assert tenant.subscription_ends_at is None
    assert has_active_paid_subscription(tenant, datetime.now(UTC)) is True

    import asyncio

    result = asyncio.run(
        verify_subscription_active(current_user=SimpleNamespace(tenant_id=tenant.id), db=db_session)
    )
    assert result.id == tenant.id
    db_session.refresh(tenant)
    assert tenant.subscription_status == "active"


# --- fix wave B / G3: Paystack settlement refuses a charge in the wrong currency -------------


def _active_usd_tenant(db_session):
    tenant = _tenant(
        db_session, tier="lite", status="active", currency="USD", provider="flutterwave"
    )
    tenant.subscription_ends_at = datetime.now(UTC) + timedelta(days=20)
    tenant.provider_subscription_id = "4242"
    db_session.commit()
    return tenant


def test_paystack_charge_after_the_tenant_bought_usd_is_refused_and_flagged(db_session):
    tenant = _active_usd_tenant(db_session)
    tx = _tx(db_session, tenant, tier="professional")

    result = WebhookHandlerService(db_session).handle_event(
        "charge.success", _payload(tx.reference, "NG")
    )
    db_session.expire_all()
    db_session.refresh(tenant)
    db_session.refresh(tx)

    assert result["status"] == "skipped"
    assert tx.status == "failed"
    assert tx.error_message == settlement.CURRENCY_LOCKED_ERROR
    assert (tenant.subscription_tier, tenant.billing_currency) == ("lite", "USD")
    assert (tenant.billing_provider, tenant.provider_subscription_id) == ("flutterwave", "4242")
    assert [(f.reason, f.status, f.payment_id) for f in _flags(db_session, tenant.id)] == [
        ("currency_locked_charge_refused", "open", tx.id)
    ]
    assert db_session.query(SubscriptionHistory).filter_by(tenant_id=tenant.id).count() == 0


def test_paystack_same_currency_upgrade_is_unaffected_by_the_currency_lock(db_session):
    tenant = _tenant(db_session, tier="lite", status="active", currency="NGN", provider="paystack")
    tenant.subscription_ends_at = datetime.now(UTC) + timedelta(days=20)
    db_session.commit()
    tx = _tx(db_session, tenant, tier="professional")
    result = WebhookHandlerService(db_session).handle_event(
        "charge.success", _payload(tx.reference, "NG")
    )
    assert result["status"] == "success"
    db_session.refresh(tenant)
    assert tenant.subscription_tier == "professional"
    assert _flags(db_session, tenant.id) == []


def test_paystack_charge_for_a_lapsed_usd_tenant_still_settles(db_session):
    tenant = _tenant(db_session, tier="lite", status="canceled", currency="USD")
    tenant.subscription_ends_at = datetime.now(UTC) - timedelta(days=5)
    db_session.commit()
    tx = _tx(db_session, tenant)
    result = WebhookHandlerService(db_session).handle_event(
        "charge.success", _payload(tx.reference, "NG")
    )
    assert result["status"] == "success"
