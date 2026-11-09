import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.db.models.billing_flag import BillingReviewFlag
from app.db.models.payment import PaymentTransaction
from app.db.models.subscription_plan import SubscriptionPlan
from tests.entitlements.helpers import make_tenant


def test_usd_columns_are_plan_meta_not_capabilities():
    caps = SubscriptionPlan.capability_columns()
    assert "monthly_price_usd_cents" not in caps
    assert "annual_price_usd_cents" not in caps


def test_plan_to_dict_includes_usd(db_session):
    plan = db_session.query(SubscriptionPlan).filter_by(tier="lite").one()
    d = plan.to_dict()
    assert d["monthly_price_usd_cents"] == 1500
    assert d["annual_price_usd_cents"] == 15000


def test_payment_provider_defaults_to_paystack(db_session):
    tenant = make_tenant(db_session, "lite")
    pay = PaymentTransaction(
        tenant_id=tenant.id,
        reference=f"ref_{uuid.uuid4().hex}",
        amount=100,
        tier="lite",
        billing_cycle="monthly",
    )
    db_session.add(pay)
    db_session.flush()
    db_session.refresh(pay)
    assert pay.provider == "paystack"
    assert pay.provider_transaction_id is None


def test_payment_provider_txn_unique(db_session):
    tenant = make_tenant(db_session, "lite")

    def mk():
        return PaymentTransaction(
            tenant_id=tenant.id,
            reference=f"ref_{uuid.uuid4().hex}",
            amount=100,
            tier="lite",
            billing_cycle="monthly",
            provider="flutterwave",
            provider_transaction_id="txn-1",
        )

    db_session.add(mk())
    db_session.flush()
    db_session.add(mk())
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_review_flag_unique_per_tenant_reason(db_session):
    tenant = make_tenant(db_session, "lite")
    db_session.add(BillingReviewFlag(tenant_id=tenant.id, reason="non_ng_card_on_naira"))
    db_session.flush()
    db_session.add(BillingReviewFlag(tenant_id=tenant.id, reason="non_ng_card_on_naira"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_review_flag_defaults_open(db_session):
    tenant = make_tenant(db_session, "lite")
    flag = BillingReviewFlag(tenant_id=tenant.id, reason="x")
    db_session.add(flag)
    db_session.flush()
    db_session.refresh(flag)
    assert flag.status == "open"


def test_tenant_billing_columns_default_null(db_session):
    tenant = make_tenant(db_session, "lite")
    db_session.refresh(tenant)
    assert tenant.billing_currency is None
    assert tenant.billing_currency_locked_at is None
    assert tenant.billing_provider is None
    assert tenant.provider_subscription_id is None
