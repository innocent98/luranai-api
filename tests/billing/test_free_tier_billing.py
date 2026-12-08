"""Free is a tier with no paid subscription, and the lowest tier (Free tier spec 2026-12-07 §2/§3).

A Free tenant is tier "free", status "active", `subscription_ends_at=None`, no provider
subscription, ₦0. Every billing path must read it like Trial reads there: nothing to cancel, no
upgrade credit, no currency soft lock, not a paying customer. Postgres (`pg_client`) where a row
lock or SQL filter is under test; the payment providers are fakes and nothing touches the network.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.api.deps import get_current_user
from app.core.config import settings
from app.db.models.payment import PaymentTransaction
from app.db.models.subscription import SubscriptionHistory
from app.db.models.tenant import Tenant, TenantCapabilities
from app.db.models.user import User, UserRole
from app.main import app
from app.schemas.user import UserResponse
from app.services.billing import checkout, registry
from app.services.billing.currency import has_active_paid_subscription
from app.services.billing.providers.base import VerifiedCharge
from app.services.billing.providers.flutterwave import FlutterwaveProvider
from app.services.email_notification_service import EmailNotificationService
from app.services.paystack_service import PaystackService
from app.services.plan_catalog import (
    NO_PAID_SUBSCRIPTION_TIERS,
    TIER_ORDER,
    TIER_RANK,
    plan_capabilities,
)
from app.services.platform_analytics_service import PlatformAnalyticsService
from app.services.platform_email_campaign_service import PlatformEmailCampaignService
from app.services.platform_subscription_service import PlatformSubscriptionService
from app.services.subscription_service import SubscriptionService
from app.services.webhook_handler_service import WebhookHandlerService
from app.utils.http_rate_limiter import payment_rate_limit, subscription_rate_limit
from tests.billing.test_checkout_endpoints import FakeFlutterwave, _fw_transport

INIT = "/api/v1/subscription/upgrade/initialize"
VERIFY = "/api/v1/subscription/upgrade/verify"
CANCEL = "/api/v1/subscription/cancel"
DOWNGRADE = "/api/v1/subscription/downgrade"
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _cfg(monkeypatch):
    app.dependency_overrides[payment_rate_limit] = lambda: None
    app.dependency_overrides[subscription_rate_limit] = lambda: None
    monkeypatch.setattr(settings, "BILLING_PROVIDER_NGN", "paystack")
    monkeypatch.setattr(settings, "BILLING_PROVIDER_USD", "flutterwave")
    monkeypatch.setattr(settings, "FLUTTERWAVE_SECRET_KEY", "FLWSECK_TEST-placeholder")
    for tier in ("LITE", "PROFESSIONAL", "GROWTH"):
        for cycle in ("MONTHLY", "ANNUAL"):
            monkeypatch.setattr(settings, f"FLUTTERWAVE_PLAN_{tier}_{cycle}", "111")
    monkeypatch.setattr(checkout, "_utcnow", lambda: NOW)
    yield
    app.dependency_overrides.pop(payment_rate_limit, None)
    app.dependency_overrides.pop(subscription_rate_limit, None)


def _free_tenant(db, **kw):
    """A tenant as `move_tenant_to_free` leaves it: tier free, active, no end date, no cycle."""
    kw.setdefault("subscription_tier", "free")
    kw.setdefault("subscription_status", "active")
    kw.setdefault("trial_ends_at", NOW - timedelta(days=3))
    tenant = Tenant(
        name=f"t-{uuid4().hex[:8]}",
        display_name="Free Billing Test",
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


def _fresh(db, tenant) -> Tenant:
    db.expire_all()
    return db.get(Tenant, tenant.id)


def _history(db, tenant) -> list[SubscriptionHistory]:
    db.expire_all()
    return list(
        db.execute(
            select(SubscriptionHistory).where(SubscriptionHistory.tenant_id == tenant.id)
        ).scalars()
    )


@pytest.fixture
def fw(monkeypatch):
    """`registry.get_provider("flutterwave")` is the verify/cancel fake."""
    fake = FakeFlutterwave()
    monkeypatch.setattr(
        registry, "get_provider", lambda name, db: fake if name == "flutterwave" else None
    )
    return fake


@pytest.fixture
def fw_sent(monkeypatch):
    """USD checkouts go to a real FlutterwaveProvider over a mock transport (request bodies kept)."""
    sent: list = []

    def fake(currency, db):
        if currency == "USD":
            return FlutterwaveProvider(db, transport=_fw_transport(sent))
        return registry.get_provider(settings.BILLING_PROVIDER_NGN, db)

    monkeypatch.setattr(registry, "provider_for_currency", fake)
    return sent


# ---- the shared constants -----------------------------------------------------------------


def test_free_and_trial_are_the_no_paid_subscription_tiers():
    assert NO_PAID_SUBSCRIPTION_TIERS == {"free", "trial"}


def test_tier_rank_puts_free_lowest_and_every_rank_map_agrees():
    assert TIER_RANK == {tier: rank for rank, tier in enumerate(TIER_ORDER)}
    assert min(TIER_RANK, key=TIER_RANK.get) == "free"
    assert checkout._TIER_RANK["free"] < checkout._TIER_RANK["trial"] < checkout._TIER_RANK["lite"]
    assert dict(checkout._TIER_RANK) == dict(TIER_RANK)


# ---- currency soft lock -------------------------------------------------------------------


def test_free_tenant_has_no_active_paid_subscription():
    tenant = Tenant(subscription_tier="free", subscription_status="active")
    assert has_active_paid_subscription(tenant, NOW) is False
    # Even a stray future end date (e.g. an admin edit) does not make Free a paid period.
    tenant.subscription_ends_at = NOW + timedelta(days=10)
    assert has_active_paid_subscription(tenant, NOW) is False


def test_free_tenant_checkout_follows_the_country_not_a_soft_lock(pg_client, db_session, fw_sent):
    """Like a trial: with no paid subscription and no country, checkout is USD, even when the
    stored currency is NGN. Before the fix Free read as an active paid NGN subscription."""
    tenant = _free_tenant(db_session, billing_currency="NGN")
    _login(tenant)
    resp = pg_client.post(INIT, json={"tier": "lite", "billing_cycle": "monthly"})
    assert resp.status_code == 200, resp.text
    assert (resp.json()["currency"], resp.json()["provider"]) == ("USD", "flutterwave")


# ---- checkout / upgrade from Free ---------------------------------------------------------


def test_free_to_lite_usd_checkout_is_full_price_with_no_credit(pg_client, db_session, fw_sent):
    tenant = _free_tenant(
        db_session,
        billing_currency="USD",
        billing_provider="flutterwave",
        subscription_starts_at=NOW - timedelta(days=5),
    )
    _login(tenant)
    resp = pg_client.post(
        INIT, json={"tier": "lite", "billing_cycle": "monthly", "checkout_country": "GB"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["amount"] == 1500
    assert fw_sent[0]["amount"] == "15.00"
    db_session.expire_all()
    (row,) = db_session.execute(
        select(PaymentTransaction).where(PaymentTransaction.tenant_id == tenant.id)
    ).scalars()
    assert row.paystack_data is None  # no upgrade-credit marker


def test_free_to_lite_ngn_checkout_is_allowed(pg_client, db_session, monkeypatch):
    """Free is below every paid tier: the "move up only" rule lets it buy Lite on Paystack."""
    from unittest.mock import AsyncMock

    mock = AsyncMock(
        return_value={
            "authorization_url": "https://checkout.paystack.com/abc",
            "access_code": "ACCESS_placeholder",
            "reference": f"luran_sub_{uuid4().hex[:8]}",
            "amount": 1_500_000,
            "currency": "NGN",
        }
    )
    monkeypatch.setattr(PaystackService, "initialize_subscription", mock)
    tenant = _free_tenant(db_session, billing_currency="NGN")
    _login(tenant)
    resp = pg_client.post(
        INIT, json={"tier": "lite", "billing_cycle": "monthly", "checkout_country": "NG"}
    )
    assert resp.status_code == 200, resp.text
    assert (resp.json()["currency"], resp.json()["provider"]) == ("NGN", "paystack")
    mock.assert_awaited_once()


def test_free_to_lite_verify_settles_and_cancels_no_provider_subscription(
    pg_client, db_session, fw
):
    tenant = _free_tenant(db_session, billing_currency="USD")
    tx = PaymentTransaction(
        tenant_id=tenant.id,
        reference=f"luran_usd_{uuid4().hex[:12]}",
        amount=1500,
        currency="USD",
        provider="flutterwave",
        tier="lite",
        billing_cycle="monthly",
        status="pending",
        customer_email="owner@example.com",
    )
    db_session.add(tx)
    db_session.commit()
    fw.charge = VerifiedCharge(
        provider="flutterwave",
        transaction_id="7001",
        reference=tx.reference,
        status="success",
        amount=1500,
        currency="USD",
        customer_email="owner@example.com",
        card_country="US",
        paid_at=NOW,
        raw={},
    )
    _login(tenant)
    resp = pg_client.post(VERIFY, json={"reference": tx.reference, "transaction_id": "7001"})
    assert resp.status_code == 200, resp.text
    assert fw.cancelled == []  # Free had no provider subscription to replace
    fresh = _fresh(db_session, tenant)
    assert (fresh.subscription_tier, fresh.subscription_status) == ("lite", "active")
    assert fresh.provider_subscription_id == "9001"
    upgrade = [h for h in _history(db_session, tenant) if h.action == "upgrade"]
    assert upgrade[0].previous_tier == "free"
    assert "upgrade_credit_minor" not in upgrade[0].event_metadata


# ---- cancel -------------------------------------------------------------------------------


@pytest.mark.parametrize("immediate", [False, True])
def test_free_cancel_is_rejected_and_stays_active(pg_client, db_session, fw, immediate):
    """Cancelling Free must never drop the tenant into `canceled` (a lockout)."""
    tenant = _free_tenant(db_session, billing_provider=None)
    _login(tenant)
    resp = pg_client.post(CANCEL, json={"immediate": immediate})
    assert resp.status_code == 400, resp.text
    assert "Free plan" in resp.json()["detail"]
    fresh = _fresh(db_session, tenant)
    assert (fresh.subscription_tier, fresh.subscription_status) == ("free", "active")
    assert fresh.subscription_ends_at is None
    assert _history(db_session, tenant) == []


def test_free_usd_cancel_is_rejected_without_calling_the_provider(pg_client, db_session, fw):
    """A Free tenant that once paid by card (billing_provider flutterwave) takes the USD branch."""
    tenant = _free_tenant(db_session, billing_provider="flutterwave", billing_currency="USD")
    _login(tenant)
    resp = pg_client.post(CANCEL, json={})
    assert resp.status_code == 400, resp.text
    assert "Free plan" in resp.json()["detail"]
    assert fw.cancelled == [] and fw.find_calls == []
    fresh = _fresh(db_session, tenant)
    assert (fresh.subscription_tier, fresh.subscription_status) == ("free", "active")


# ---- downgrade ----------------------------------------------------------------------------


def test_free_tenant_cannot_downgrade(pg_client, db_session, fw):
    tenant = _free_tenant(db_session)
    _login(tenant)
    resp = pg_client.post(DOWNGRADE, json={"tier": "lite"})
    assert resp.status_code == 402, resp.text
    assert "Free plan" in resp.json()["detail"]
    assert _fresh(db_session, tenant).subscription_tier == "free"


def test_trial_tenant_downgrade_keeps_its_402(pg_client, db_session, fw):
    """The guard's 402 used to be swallowed into a 500 by the endpoint's catch-all."""
    tenant = _free_tenant(db_session, subscription_tier="trial", subscription_status="trialing")
    _login(tenant)
    resp = pg_client.post(DOWNGRADE, json={"tier": "lite"})
    assert resp.status_code == 402, resp.text
    assert resp.json()["detail"] == "Cannot downgrade from trial. Please upgrade first."


@pytest.mark.parametrize("target", ["free", "trial"])
def test_paid_tenant_cannot_downgrade_onto_a_no_paid_tier(
    pg_client, db_session, fw, monkeypatch, target
):
    """A paid tenant's provider subscription would keep renewing at the old price on Free:
    landing a paid cancellation on Free is a v1 follow-up (spec "Follow-ups"), not a downgrade."""
    created: list = []

    async def fake_create_subscription(self, customer_code, plan_code, authorization_code):
        created.append(plan_code)
        return {"subscription_code": "SUB_new_placeholder"}

    monkeypatch.setattr(PaystackService, "create_subscription", fake_create_subscription)
    tenant = _free_tenant(
        db_session,
        subscription_tier="professional",
        billing_cycle="monthly",
        billing_provider="paystack",
        billing_currency="NGN",
        subscription_starts_at=NOW - timedelta(days=5),
    )
    _login(tenant)
    resp = pg_client.post(DOWNGRADE, json={"tier": target})
    assert resp.status_code == 400, resp.text
    assert created == []
    fresh = _fresh(db_session, tenant)
    assert (fresh.subscription_tier, fresh.subscription_status) == ("professional", "active")


# ---- my-subscription ----------------------------------------------------------------------


def test_my_subscription_for_free_is_upgradeable_and_not_cancellable(db_session):
    tenant = _free_tenant(db_session, billing_currency="NGN", subscription_starts_at=NOW)
    data = SubscriptionService(db_session).get_my_subscription(tenant.id)
    assert data["subscription_tier"] == "free"
    assert data["can_upgrade"] is True
    assert data["can_cancel"] is False
    assert data["is_trial"] is False
    assert data["next_billing_date"] is None
    assert data["days_until_expiry"] is None
    assert data["billing_currency_locked"] is False
    assert data["current_plan_price"] is None


def test_my_subscription_for_free_with_a_leftover_cycle_shows_no_next_billing(db_session):
    tenant = _free_tenant(db_session, billing_cycle="monthly", subscription_starts_at=NOW)
    data = SubscriptionService(db_session).get_my_subscription(tenant.id)
    assert data["next_billing_date"] is None


# ---- Paystack subscription.create backstop ------------------------------------------------


def test_subscription_create_webhook_activates_the_paid_plan_for_a_free_tenant(db_session):
    """The backstop for a lost charge.success: a Free tenant who paid lands on the paid tier,
    exactly as a trial tenant does."""
    tenant = _free_tenant(db_session, billing_currency="NGN")
    db_session.add(
        PaymentTransaction(
            tenant_id=tenant.id,
            reference=f"luran_sub_{uuid4().hex[:8]}",
            amount=1_500_000,
            currency="NGN",
            status="success",
            tier="lite",
            billing_cycle="monthly",
            customer_email="owner@example.com",
            customer_code="CUS_free_placeholder",
        )
    )
    db_session.commit()
    result = WebhookHandlerService(db_session)._handle_subscription_create(
        {
            "subscription_code": "SUB_free_placeholder",
            "customer": {"customer_code": "CUS_free_placeholder"},
            "plan": {"plan_code": "PLN_lite_placeholder"},
        }
    )
    assert result["status"] == "success"
    fresh = _fresh(db_session, tenant)
    assert (fresh.subscription_tier, fresh.subscription_status) == ("lite", "active")
    assert fresh.billing_cycle == "monthly"


# ---- platform-admin override --------------------------------------------------------------


def test_platform_admin_sets_a_tenant_to_free_without_a_billing_cycle(db_session):
    ends = NOW - timedelta(days=2)  # a past paid end date that would read as lapsed
    tenant = _free_tenant(
        db_session,
        subscription_tier="lite",
        subscription_status="canceled",
        billing_cycle="monthly",
        subscription_ends_at=ends,
    )
    PlatformSubscriptionService(db_session).override_tenant_subscription(
        tenant_id=tenant.id,
        tier="free",
        billing_cycle=None,
        reason="Moving tenant to the Free plan",
        admin_id=uuid4(),
        admin_name="Platform Admin",
    )
    fresh = _fresh(db_session, tenant)
    assert (fresh.subscription_tier, fresh.subscription_status) == ("free", "active")
    assert fresh.billing_cycle is None
    assert fresh.subscription_ends_at is None
    caps = db_session.execute(
        select(TenantCapabilities).where(TenantCapabilities.tenant_id == tenant.id)
    ).scalar_one()
    assert (
        caps.max_conversations_per_month == plan_capabilities("free")["max_conversations_per_month"]
    )
    [entry] = [h for h in _history(db_session, tenant) if h.action == "override"]
    assert (entry.new_tier, entry.new_status) == ("free", "active")


def test_platform_admin_free_override_drops_a_supplied_billing_cycle(db_session):
    tenant = _free_tenant(db_session, subscription_tier="trial", subscription_status="trialing")
    PlatformSubscriptionService(db_session).override_tenant_subscription(
        tenant_id=tenant.id,
        tier="free",
        billing_cycle="monthly",
        reason="Moving tenant to the Free plan",
        admin_id=uuid4(),
        admin_name="Platform Admin",
    )
    fresh = _fresh(db_session, tenant)
    assert (fresh.subscription_tier, fresh.subscription_status) == ("free", "active")
    assert fresh.billing_cycle is None


# ---- paying-customer and revenue filters --------------------------------------------------


def _admin(db, tenant) -> User:
    user = User(
        tenant_id=tenant.id,
        email=f"admin-{uuid4().hex[:6]}@example.com",
        full_name="Free Admin",
        role=UserRole.TENANT_ADMIN,
        is_active=True,
        hashed_password="x",
    )
    db.add(user)
    db.commit()
    return user


def test_active_paid_campaign_audience_excludes_free(db_session):
    free = _free_tenant(db_session)
    paid = _free_tenant(db_session, subscription_tier="lite", billing_cycle="monthly")
    free_admin, paid_admin = _admin(db_session, free), _admin(db_session, paid)
    recipients = PlatformEmailCampaignService(db_session)._resolve_tenant_admins_by_status(
        subscription_statuses={"active"}, exclude_trial=True
    )
    emails = {r.recipient_email for r in recipients}
    assert paid_admin.email in emails
    assert free_admin.email not in emails


async def test_free_tenant_has_no_renewal_to_remind_about(db_session):
    """Even with a successful payment on record (a Free tenant who once paid), Free renews
    nothing: no renewal estimate, so the renewal-reminder sweep skips it."""
    tenant = _free_tenant(db_session, billing_cycle="monthly")
    db_session.add(
        PaymentTransaction(
            tenant_id=tenant.id,
            reference=f"luran_sub_{uuid4().hex[:8]}",
            amount=1_500_000,
            currency="NGN",
            status="success",
            tier="lite",
            billing_cycle="monthly",
            paid_at=NOW - timedelta(days=40),
        )
    )
    db_session.commit()
    service = EmailNotificationService(db_session)
    assert await service.estimate_next_renewal_at(tenant.id) is None
    assert await service.send_subscription_renewal_reminder(tenant.id, days_remaining=3) is False


def test_revenue_metrics_do_not_count_free_as_a_paying_tier(db_session):
    _free_tenant(db_session, billing_cycle="monthly", billing_currency="NGN")
    metrics = PlatformAnalyticsService(db_session).get_revenue_metrics()
    assert "free" not in metrics["revenue_by_tier"]


def test_forecast_mrr_counts_a_paid_tenant_but_not_a_free_one(db_session):
    """Forecast MRR filter (`FinancialReportingService.get_subscription_forecast`): an active
    monthly Free tenant adds nothing, an active monthly Lite tenant adds the Lite price."""
    from app.db.models.subscription_plan import SubscriptionPlan
    from app.services.financial_reporting_service import FinancialReportingService

    def mrr() -> float:
        return FinancialReportingService(db_session).get_subscription_forecast(currency="NGN")[
            "current_mrr"
        ]

    def plan(tier: str) -> SubscriptionPlan:
        return db_session.execute(
            select(SubscriptionPlan).where(SubscriptionPlan.tier == tier)
        ).scalar_one()

    # The Free row is ₦0, so its price alone would hide a broken tier filter. Price it inside this
    # (rolled-back) transaction so only the filter can keep a Free tenant out of MRR.
    plan("free").monthly_price_kobo = 999_900
    db_session.commit()

    baseline = mrr()  # whatever else the shared database holds
    _free_tenant(db_session, billing_cycle="monthly", billing_currency="NGN")
    assert mrr() == baseline

    _free_tenant(
        db_session, subscription_tier="lite", billing_cycle="monthly", billing_currency="NGN"
    )
    assert mrr() == pytest.approx(baseline + plan("lite").monthly_price_kobo / 100)


class _NoCloseSession:
    """The worker closes its session; keep the shared test session open."""

    def __init__(self, session):
        self._session = session

    def close(self):
        pass

    def __getattr__(self, name):
        return getattr(self._session, name)


async def test_renewal_reminder_sweep_skips_free_and_still_checks_paid(db_session, monkeypatch):
    """Worker renewal query (`check_subscription_renewal_reminders`): only paid tenants are
    candidates, so a Free tenant with a leftover cycle is never even estimated."""
    import app.workers.document_processor as worker

    free = _free_tenant(db_session, billing_cycle="monthly")
    paid = _free_tenant(db_session, subscription_tier="lite", billing_cycle="monthly")
    estimated: set = set()

    async def fake_estimate(self, tenant_id):
        estimated.add(tenant_id)
        return None  # no renewal date: nothing is sent

    monkeypatch.setattr(worker, "SessionLocal", lambda: _NoCloseSession(db_session))
    monkeypatch.setattr(EmailNotificationService, "estimate_next_renewal_at", fake_estimate)

    result = await worker.check_subscription_renewal_reminders({})

    assert result["status"] == "success"
    assert paid.id in estimated
    assert free.id not in estimated
