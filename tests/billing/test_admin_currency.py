"""Platform-admin billing-currency override, billing review flags and the pinned admin shapes.

Postgres (`pg_client`): the tenant row lock and the history/audit rows are part of what is under
test. Providers are fakes; nothing touches the network. Authorization is tested per endpoint:
the main risk of this module is a weaker check than the neighbouring platform endpoints.
"""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from loguru import logger
from passlib.context import CryptContext
from sqlalchemy import select

from app.core.security import create_access_token
from app.db.models.audit import AuditLog
from app.db.models.billing_flag import BillingReviewFlag
from app.db.models.payment import PaymentTransaction
from app.db.models.platform_admin import PlatformAdmin, PlatformAdminRole
from app.db.models.subscription import SubscriptionHistory
from app.db.models.tenant import Tenant, TenantCapabilities
from app.main import app
from app.services.billing import registry
from app.services.billing.providers.base import ProviderError
from app.utils.http_rate_limiter import platform_admin_rate_limit

SUBS = "/api/v1/platform/subscriptions"
TENANTS = "/api/v1/platform/tenants"
NOW = datetime.now(UTC).replace(microsecond=0)
PLACEHOLDER_TOKEN = "tok_placeholder"  # placeholder, not a real Paystack email token


def _capture(name: str, request: dict | None, resp) -> None:
    """Write a real request/response pair to $CAPTURE_DIR (used for the FE guide / SOP)."""
    out = os.environ.get("CAPTURE_DIR")
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        pair = {"status_code": resp.status_code, "request": request, "response": resp.json()}
        (Path(out) / f"{name}.json").write_text(json.dumps(pair, indent=2, default=str))


class FakePaystack:
    name = "paystack"

    def __init__(self):
        self.sub: dict = {"status": "active", "email_token": PLACEHOLDER_TOKEN}
        self.get_calls: list[str] = []
        self.cancelled: list[tuple[str, str | None]] = []
        self.get_error: Exception | None = None
        self.cancel_error: Exception | None = None
        self.cancel_hook = None

    async def get_subscription(self, subscription_id):
        self.get_calls.append(subscription_id)
        if self.get_error:
            raise self.get_error
        return dict(self.sub)

    async def cancel(self, subscription_id, *, email_token=None):
        if self.cancel_error:
            raise self.cancel_error
        self.cancelled.append((subscription_id, email_token))
        if self.cancel_hook:
            self.cancel_hook()


class FakeFlutterwave:
    name = "flutterwave"

    def __init__(self):
        self.cancelled: list[str] = []
        self.cancel_error: Exception | None = None
        self.cancel_hook = None
        self.sub_status: str | None = "active"
        self.get_error: Exception | None = None
        self.find_calls: list[tuple] = []

    async def get_subscription(self, subscription_id):
        if self.get_error:
            raise self.get_error
        return {"id": subscription_id, "status": self.sub_status}

    async def cancel(self, subscription_id, *, email_token=None):
        if self.cancel_error:
            raise self.cancel_error
        self.cancelled.append(subscription_id)
        if self.cancel_hook:
            self.cancel_hook()

    async def find_subscription_id(self, email, plan_id):  # must never be used by the override
        self.find_calls.append((email, plan_id))
        return "should-not-be-used"


@pytest.fixture(autouse=True)
def _no_redis_limit():
    app.dependency_overrides[platform_admin_rate_limit] = lambda: None
    yield
    app.dependency_overrides.pop(platform_admin_rate_limit, None)


@pytest.fixture
def ps(monkeypatch):
    fake_ps, fake_fw = FakePaystack(), FakeFlutterwave()
    providers = {"paystack": fake_ps, "flutterwave": fake_fw}
    monkeypatch.setattr(registry, "get_provider", lambda name, db: providers[name])
    fake_ps.fw = fake_fw
    return fake_ps


@pytest.fixture
def fw(ps):
    return ps.fw


@pytest.fixture
def auth(super_admin_token):
    return {"Authorization": f"Bearer {super_admin_token}"}


def _tenant(db, **kw):
    kw.setdefault("subscription_tier", "professional")
    kw.setdefault("subscription_status", "active")
    kw.setdefault("billing_cycle", "monthly")
    kw.setdefault("subscription_starts_at", NOW - timedelta(days=10))
    kw.setdefault("subscription_ends_at", NOW + timedelta(days=20))
    tenant = Tenant(
        name=f"t-{uuid4().hex[:8]}", display_name="Admin Currency Test", api_key_hash="dummy", **kw
    )
    db.add(tenant)
    db.flush()
    db.add(TenantCapabilities(tenant_id=tenant.id))
    db.commit()
    return tenant


def _ngn_tenant(db, code="SUB_placeholder1", customer_code=None, **kw):
    """NGN tenant on Paystack; the subscription code lives on its success payment row."""
    kw.setdefault("billing_provider", "paystack")
    kw.setdefault("billing_currency", "NGN")
    tenant = _tenant(db, **kw)
    if code:
        _payment(db, tenant, subscription_code=code, customer_code=customer_code)
    return tenant


def _usd_tenant(db, **kw):
    kw.setdefault("billing_provider", "flutterwave")
    kw.setdefault("billing_currency", "USD")
    kw.setdefault("provider_subscription_id", "4242")
    return _tenant(db, **kw)


def _payment(db, tenant, *, status="success", currency="NGN", amount=1_000_000, **kw):
    kw.setdefault("provider", "paystack" if currency == "NGN" else "flutterwave")
    tx = PaymentTransaction(
        tenant_id=tenant.id,
        reference=f"ref_{uuid4().hex[:12]}",
        amount=amount,
        currency=currency,
        tier="professional",
        billing_cycle="monthly",
        status=status,
        **kw,
    )
    db.add(tx)
    db.commit()
    return tx


def _flag(db, tenant, *, status="open", payment=None, created=None, country="US", **kw):
    flag = BillingReviewFlag(
        tenant_id=tenant.id,
        payment_id=payment.id if payment else None,
        reason="non_ng_card_on_naira",
        card_country=country,
        status=status,
        **kw,
    )
    db.add(flag)
    db.commit()
    if created is not None:
        flag.created_at = created
        flag.updated_at = created  # last activity: an explicit value wins over ``onupdate``
        db.commit()
    return flag


def _fresh(db, tenant) -> Tenant:
    db.expire_all()
    return db.get(Tenant, tenant.id)


def _history(db, tenant, action="currency_override"):
    db.expire_all()
    return list(
        db.execute(
            select(SubscriptionHistory).where(
                SubscriptionHistory.tenant_id == tenant.id, SubscriptionHistory.action == action
            )
        ).scalars()
    )


def _audit(db, tenant, action="billing_currency_override"):
    db.expire_all()
    return list(
        db.execute(
            select(AuditLog).where(AuditLog.resource_id == tenant.id, AuditLog.action == action)
        ).scalars()
    )


def _log_errors():
    messages: list[str] = []
    return messages, logger.add(lambda m: messages.append(str(m)), level="ERROR")


def _override(client, auth, tenant, currency="USD", reason="Customer moved abroad", **extra):
    body = {"currency": currency, "reason": reason, **extra}
    return body, client.post(f"{SUBS}/{tenant.id}/billing-currency", json=body, headers=auth)


# ---- authorization (every new endpoint) ------------------------------------------------------


@pytest.fixture
def staff_token(db_session):
    """A platform admin below SUPER_ADMIN (role ADMIN)."""
    admin = PlatformAdmin(
        email=f"{uuid4().hex[:8]}@testdomain.com",
        hashed_password=CryptContext(schemes=["bcrypt"]).hash("test"),
        full_name="Staff Admin",
        role=PlatformAdminRole.ADMIN,
        is_active=True,
    )
    db_session.add(admin)
    db_session.flush()
    return create_access_token(
        subject=str(admin.id),
        additional_claims={"role": admin.role.value, "admin_type": "platform_admin"},
    )


ENDPOINTS = [
    ("post", "{subs}/{t}/billing-currency", {"currency": "USD", "reason": "moving abroad"}),
    ("get", "{subs}/billing-flags", None),
    ("post", "{subs}/billing-flags/{t}/resolve", {"resolution": "checked, fine"}),
    ("get", "{subs}/payments/all", None),
    ("get", "{subs}/{t}", None),
    ("get", "{tenants}", None),
    ("get", "{tenants}/{t}", None),
]


def _call(client, method, template, body, headers=None):
    url = template.format(subs=SUBS, tenants=TENANTS, t=uuid4())
    kwargs = {"headers": headers or {}}
    if body is not None:
        kwargs["json"] = body
    return getattr(client, method)(url, **kwargs)


@pytest.mark.parametrize(("method", "template", "body"), ENDPOINTS)
def test_override_requires_super_admin(
    pg_client, db_session, regular_user_token, staff_token, method, template, body
):
    assert _call(pg_client, method, template, body).status_code == 401
    tenant_user = {"Authorization": f"Bearer {regular_user_token}"}
    assert _call(pg_client, method, template, body, tenant_user).status_code in (401, 403)
    staff = {"Authorization": f"Bearer {staff_token}"}
    assert _call(pg_client, method, template, body, staff).status_code == 403


def test_override_denied_changes_nothing(pg_client, db_session, ps, staff_token):
    tenant = _ngn_tenant(db_session)
    staff = {"Authorization": f"Bearer {staff_token}"}
    resp = pg_client.post(
        f"{SUBS}/{tenant.id}/billing-currency",
        json={"currency": "USD", "reason": "moving abroad"},
        headers=staff,
    )
    assert resp.status_code == 403
    assert ps.get_calls == [] and ps.cancelled == []
    assert _fresh(db_session, tenant).billing_currency == "NGN"
    assert _history(db_session, tenant) == [] and _audit(db_session, tenant) == []


def test_new_routes_declare_the_rate_limit():
    from fastapi.routing import iter_route_contexts

    wanted = {"/billing-currency", "/billing-flags", "/resolve"}
    seen = 0
    # FastAPI >= 0.16x keeps included routers as one node in app.routes; iter_route_contexts
    # walks the effective (flattened) routes, with include-level dependencies applied.
    for route in iter_route_contexts(app.routes):
        if getattr(route, "dependant", None) is None or "/platform/subscriptions" not in route.path:
            continue
        if any(route.path.endswith(w) for w in wanted):
            seen += 1
            deps = [d.call for d in route.dependant.dependencies]
            assert platform_admin_rate_limit in deps, route.path
    assert seen == 3


# ---- override: provider cancel ---------------------------------------------------------------


def test_override_ngn_to_usd_cancels_paystack_end_of_period(
    pg_client, db_session, ps, auth, super_admin_user
):
    tenant = _ngn_tenant(db_session)
    starts = tenant.subscription_starts_at
    body, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200, resp.text
    _capture("override_200_cancelled_true", body, resp)
    data = resp.json()
    assert data["tenant_id"] == str(tenant.id)
    assert data["billing_currency"] == "USD"
    assert data["cancelled_subscription"] is True
    assert datetime.fromisoformat(data["subscription_ends_at"]) == starts + timedelta(days=30)
    assert data["billing_currency_locked_at"] is not None
    # the stored code only; the email token comes from the provider, never from us
    assert ps.get_calls == ["SUB_placeholder1"]
    assert ps.cancelled == [("SUB_placeholder1", PLACEHOLDER_TOKEN)]

    fresh = _fresh(db_session, tenant)
    assert fresh.billing_currency == "USD"
    assert fresh.billing_currency_locked_at is not None
    assert fresh.billing_provider is None
    assert fresh.provider_subscription_id is None
    assert fresh.subscription_status == "active"  # access continues until the period end
    assert fresh.subscription_ends_at == starts + timedelta(days=30)

    history = _history(db_session, tenant)
    assert len(history) == 1
    row = history[0]
    assert row.changed_by_type == "platform_admin"
    assert row.changed_by_id == super_admin_user.id
    assert row.reason == "Customer moved abroad"
    assert row.event_metadata["from"] == "NGN" and row.event_metadata["to"] == "USD"
    assert row.event_metadata["cancelled_subscription"] is True
    audit = _audit(db_session, tenant)
    assert len(audit) == 1
    assert audit[0].resource_type == "tenant"
    changes = audit[0].changes
    assert changes["performed_by_type"] == "platform_admin"
    assert changes["metadata"] == {
        "from": "NGN",
        "to": "USD",
        "reason": "Customer moved abroad",
        "cancelled_subscription": True,
    }
    # no e-mails, tokens or secrets in either record
    blob = json.dumps(
        [row.event_metadata, row.changed_by_name, row.reason, changes], default=str
    ).lower()
    assert super_admin_user.email.lower() not in blob
    assert PLACEHOLDER_TOKEN not in blob and "@" not in blob


def test_override_usd_to_ngn_cancels_flutterwave_by_stored_id(pg_client, db_session, fw, auth):
    tenant = _usd_tenant(db_session)
    starts = tenant.subscription_starts_at
    body, resp = _override(pg_client, auth, tenant, currency="NGN")
    assert resp.status_code == 200, resp.text
    assert resp.json()["cancelled_subscription"] is True
    assert fw.cancelled == ["4242"]
    assert fw.find_calls == []  # never a guess by e-mail
    fresh = _fresh(db_session, tenant)
    assert fresh.billing_currency == "NGN" and fresh.billing_provider is None
    assert fresh.provider_subscription_id is None
    assert fresh.subscription_ends_at == starts + timedelta(days=30)
    assert fresh.subscription_status == "active"


def test_override_annual_period_is_365_days(pg_client, db_session, fw, auth):
    tenant = _usd_tenant(db_session, billing_cycle="annual", subscription_ends_at=None)
    _, resp = _override(pg_client, auth, tenant, currency="NGN")
    assert resp.status_code == 200
    assert _fresh(db_session, tenant).subscription_ends_at == tenant.subscription_starts_at + (
        timedelta(days=365)
    )


def test_override_keeps_an_already_scheduled_end(pg_client, db_session, fw, auth):
    ends = NOW + timedelta(days=5)
    tenant = _usd_tenant(db_session, subscription_ends_at=ends)
    _, resp = _override(pg_client, auth, tenant, currency="NGN")
    assert resp.status_code == 200
    assert _fresh(db_session, tenant).subscription_ends_at == ends


def test_override_open_ended_overdue_period_ends_now(pg_client, db_session, fw, auth):
    """Status active, no end date, last period long over: nothing left to keep."""
    tenant = _usd_tenant(
        db_session, subscription_ends_at=None, subscription_starts_at=NOW - timedelta(days=90)
    )
    _, resp = _override(pg_client, auth, tenant, currency="NGN")
    assert resp.status_code == 200
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_status == "canceled"
    assert fresh.subscription_ends_at is not None
    assert fresh.subscription_ends_at <= datetime.now(UTC)


def test_override_paystack_already_stopped_skips_the_cancel_call(pg_client, db_session, ps, auth):
    ps.sub = {"status": "non-renewing", "email_token": PLACEHOLDER_TOKEN}
    tenant = _ngn_tenant(db_session)
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200
    assert resp.json()["cancelled_subscription"] is True
    assert ps.cancelled == []
    assert _fresh(db_session, tenant).billing_provider is None


def test_override_flutterwave_retry_after_a_cancel_that_went_through(
    pg_client, db_session, fw, auth
):
    fw.cancel_error = ProviderError("already cancelled", status_code=400)
    fw.sub_status = "cancelled"
    tenant = _usd_tenant(db_session)
    _, resp = _override(pg_client, auth, tenant, currency="NGN")
    assert resp.status_code == 200
    assert _fresh(db_session, tenant).billing_currency == "NGN"


# ---- override: no live subscription / same currency / validation ------------------------------


def test_override_without_live_subscription(pg_client, db_session, ps, auth):
    tenant = _tenant(
        db_session,
        subscription_tier="trial",
        subscription_status="trialing",
        billing_cycle=None,
        subscription_starts_at=None,
        subscription_ends_at=None,
        billing_provider="paystack",  # the old currency's provider (default NGN provider)
    )
    body, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["billing_currency"] == "USD"
    assert data["cancelled_subscription"] is False
    assert data["subscription_ends_at"] is None
    assert ps.get_calls == [] and ps.cancelled == [] and ps.fw.cancelled == []
    fresh = _fresh(db_session, tenant)
    assert fresh.billing_currency == "USD"
    assert fresh.billing_currency_locked_at is not None
    assert fresh.billing_provider is None
    assert fresh.subscription_status == "trialing" and fresh.subscription_ends_at is None
    assert _history(db_session, tenant)[0].event_metadata["cancelled_subscription"] is False
    assert len(_audit(db_session, tenant)) == 1
    _capture("override_200_cancelled_false", body, resp)


def test_override_without_live_subscription_keeps_an_unrelated_provider(
    pg_client, db_session, ps, auth
):
    tenant = _tenant(
        db_session,
        subscription_tier="trial",
        subscription_status="trialing",
        billing_cycle=None,
        subscription_starts_at=None,
        subscription_ends_at=None,
        billing_provider="flutterwave",
    )
    _, resp = _override(pg_client, auth, tenant)  # NGN -> USD; flutterwave is not the NGN provider
    assert resp.status_code == 200
    assert _fresh(db_session, tenant).billing_provider == "flutterwave"


def test_override_same_currency_400(pg_client, db_session, ps, auth):
    tenant = _ngn_tenant(db_session)
    body, resp = _override(pg_client, auth, tenant, currency="NGN")
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "currency_unchanged"
    _capture("override_400_currency_unchanged", body, resp)
    assert ps.get_calls == [] and ps.cancelled == []
    assert _history(db_session, tenant) == [] and _audit(db_session, tenant) == []


def test_override_legacy_null_currency_counts_as_ngn(pg_client, db_session, ps, auth):
    tenant = _tenant(db_session, billing_currency=None, billing_provider=None)
    _, resp = _override(pg_client, auth, tenant, currency="NGN")
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "currency_unchanged"


def test_override_unknown_tenant_404(pg_client, db_session, ps, auth):
    resp = pg_client.post(
        f"{SUBS}/{uuid4()}/billing-currency",
        json={"currency": "USD", "reason": "moving abroad"},
        headers=auth,
    )
    assert resp.status_code == 404
    assert resp.json()["detail"]["code"] == "tenant_not_found"


@pytest.mark.parametrize(
    "body",
    [
        {"currency": "USD", "reason": "ab"},
        {"currency": "USD", "reason": "   "},
        {"currency": "USD", "reason": "x" * 501},
        {"currency": "EUR", "reason": "moving abroad"},
        {"reason": "moving abroad"},
        {"currency": "USD"},
    ],
)
def test_override_validates_the_body(pg_client, db_session, ps, auth, body):
    tenant = _ngn_tenant(db_session)
    resp = pg_client.post(f"{SUBS}/{tenant.id}/billing-currency", json=body, headers=auth)
    assert resp.status_code == 422
    assert ps.cancelled == []
    assert _fresh(db_session, tenant).billing_currency == "NGN"


# ---- override: provider failures change nothing ----------------------------------------------


@pytest.mark.parametrize(
    "setup",
    [
        lambda ps: setattr(ps, "get_error", ProviderError("secret detail", status_code=503)),
        lambda ps: setattr(ps, "get_error", HTTPException(status_code=502, detail="secret detail")),
        lambda ps: setattr(ps, "cancel_error", ProviderError("secret detail", status_code=500)),
        lambda ps: setattr(ps, "cancel_error", RuntimeError("secret detail")),
        lambda ps: setattr(ps, "sub", {"status": "active"}),  # no email token to cancel with
    ],
    ids=[
        "get-provider-error",
        "get-http-error",
        "cancel-provider-error",
        "cancel-boom",
        "no-token",
    ],
)
def test_override_provider_failure_changes_nothing(pg_client, db_session, ps, auth, setup):
    setup(ps)
    tenant = _ngn_tenant(db_session)
    before = (
        tenant.subscription_status,
        tenant.subscription_ends_at,
        tenant.billing_currency,
        tenant.billing_provider,
        tenant.billing_currency_locked_at,
    )
    body, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 502
    assert resp.json()["detail"] == {"code": "provider_error", "message": "Payment provider error"}
    assert "secret" not in resp.text
    fresh = _fresh(db_session, tenant)
    assert (
        fresh.subscription_status,
        fresh.subscription_ends_at,
        fresh.billing_currency,
        fresh.billing_provider,
        fresh.billing_currency_locked_at,
    ) == before
    assert _history(db_session, tenant) == [] and _audit(db_session, tenant) == []
    if setup is not None and ps.cancel_error is not None:
        _capture("override_502", body, resp)


def test_override_flutterwave_failure_changes_nothing(pg_client, db_session, fw, auth):
    fw.cancel_error = ProviderError("secret detail", status_code=500)
    tenant = _usd_tenant(db_session)
    _, resp = _override(pg_client, auth, tenant, currency="NGN")
    assert resp.status_code == 502
    fresh = _fresh(db_session, tenant)
    assert fresh.billing_currency == "USD" and fresh.provider_subscription_id == "4242"
    assert _history(db_session, tenant) == [] and _audit(db_session, tenant) == []


def test_override_flutterwave_without_a_stored_id_cancels_nothing_and_says_so(
    pg_client, db_session, fw, auth
):
    tenant = _usd_tenant(db_session, provider_subscription_id=None)
    starts = tenant.subscription_starts_at
    messages, sink = _log_errors()
    try:
        _, resp = _override(pg_client, auth, tenant, currency="NGN")
    finally:
        logger.remove(sink)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["cancelled_subscription"] is False
    assert data["billing_currency"] == "NGN"
    assert datetime.fromisoformat(data["subscription_ends_at"]) == starts + timedelta(days=30)
    assert fw.cancelled == [] and fw.find_calls == []
    fresh = _fresh(db_session, tenant)
    assert fresh.billing_currency == "NGN"
    assert fresh.subscription_ends_at == starts + timedelta(days=30)
    assert fresh.billing_provider == "flutterwave"  # not cancelled, so the link stays
    meta = _history(db_session, tenant)[0].event_metadata
    assert meta["cancelled_subscription"] is False and meta["provider_cancel"] == "not_found"
    text = "\n".join(messages)
    assert str(tenant.id) in text and "@" not in text


def test_override_never_cancels_a_subscription_another_tenant_holds(
    pg_client, db_session, fw, auth
):
    other = _usd_tenant(db_session, provider_subscription_id="9001")
    tenant = _usd_tenant(db_session, provider_subscription_id="9001")  # a stale duplicate
    _, resp = _override(pg_client, auth, tenant, currency="NGN")
    assert resp.status_code == 200
    assert resp.json()["cancelled_subscription"] is False
    assert fw.cancelled == []
    assert (
        _history(db_session, tenant)[0].event_metadata["provider_cancel"] == "held_by_other_tenant"
    )
    assert _fresh(db_session, other).provider_subscription_id == "9001"


def test_override_paystack_without_a_stored_code_is_not_found(pg_client, db_session, ps, auth):
    tenant = _ngn_tenant(db_session, code=None)
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200
    assert resp.json()["cancelled_subscription"] is False
    assert ps.get_calls == [] and ps.cancelled == []
    assert _history(db_session, tenant)[0].event_metadata["provider_cancel"] == "not_found"


def test_override_paystack_code_comes_from_this_tenants_latest_success_payment(
    pg_client, db_session, ps, auth
):
    other = _ngn_tenant(db_session, code="SUB_other_tenant")
    tenant = _ngn_tenant(db_session, code="SUB_old")
    failed = _payment(db_session, tenant, status="failed", subscription_code="SUB_failed_row")
    newer = _payment(db_session, tenant, subscription_code="SUB_new")
    # Pin every created_at explicitly. ``NOW`` is fixed at import (collection) time while rows
    # otherwise take the DB clock, so in a long full-suite run the "old" row looked newer than
    # a ``NOW + 1 min`` row and the query (rightly) returned SUB_old.
    clock = datetime.now(UTC)
    old = db_session.scalars(
        select(PaymentTransaction).where(
            PaymentTransaction.tenant_id == tenant.id,
            PaymentTransaction.subscription_code == "SUB_old",
        )
    ).one()
    old.created_at = clock - timedelta(hours=2)
    newer.created_at = clock - timedelta(hours=1)
    failed.created_at = clock  # the newest row overall, but not a success: must be ignored
    db_session.commit()
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200
    assert ps.get_calls == ["SUB_new"]
    assert _fresh(db_session, other).billing_currency == "NGN"


# ---- override: lock + snapshot re-check ------------------------------------------------------


def test_override_409_when_the_subscription_changes_during_the_provider_call(
    pg_client, db_session, fw, auth
):
    tenant = _usd_tenant(db_session)

    def settle_a_new_checkout():  # a checkout settles while we talk to the provider
        row = db_session.get(Tenant, tenant.id)
        row.provider_subscription_id = "5555"
        row.subscription_starts_at = NOW
        db_session.commit()

    fw.cancel_hook = settle_a_new_checkout
    body, resp = _override(pg_client, auth, tenant, currency="NGN")
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "subscription_changed"
    _capture("override_409_subscription_changed", body, resp)
    fresh = _fresh(db_session, tenant)
    assert fresh.billing_currency == "USD"  # nothing of the override was written
    assert fresh.provider_subscription_id == "5555"
    assert _history(db_session, tenant) == [] and _audit(db_session, tenant) == []


def test_override_409_when_the_currency_changes_during_the_provider_call(
    pg_client, db_session, fw, auth
):
    tenant = _usd_tenant(db_session)

    def another_admin_got_there_first():
        row = db_session.get(Tenant, tenant.id)
        row.billing_currency = "NGN"
        db_session.commit()

    fw.cancel_hook = another_admin_got_there_first
    _, resp = _override(pg_client, auth, tenant, currency="NGN")
    assert resp.status_code == 409
    assert _history(db_session, tenant) == []


def test_override_takes_the_tenant_row_lock_and_releases_it(pg_client, db_session, fw, auth):
    """The write happens under FOR UPDATE and the commit releases it (no connection left open)."""
    from sqlalchemy import event

    statements: list[str] = []

    def spy(conn, cursor, statement, *args):
        statements.append(statement)

    bind = db_session.get_bind()
    event.listen(bind, "before_cursor_execute", spy)
    try:
        tenant = _usd_tenant(db_session)
        statements.clear()
        _, resp = _override(pg_client, auth, tenant, currency="NGN")
    finally:
        event.remove(bind, "before_cursor_execute", spy)
    assert resp.status_code == 200
    assert any("FOR UPDATE" in s and "FROM tenants" in s for s in statements)


# ---- billing review flags --------------------------------------------------------------------


def test_a_reopened_flag_sorts_as_the_newest(pg_client, db_session, auth):
    """Newest first means last activity: a resolved flag reopened by a new incident leads."""
    from app.services.billing import settlement

    t_old, t_mid = _ngn_tenant(db_session, code=None), _ngn_tenant(db_session, code=None)
    reopened = _flag(
        db_session, t_old, status="resolved", created=NOW - timedelta(days=5), resolution="done"
    )
    newer = _flag(db_session, t_mid, created=NOW - timedelta(days=1))
    settlement.raise_review_flag(db_session, t_old.id, reopened.reason)  # the incident again
    db_session.commit()
    rows = pg_client.get(f"{SUBS}/billing-flags", headers=auth).json()
    ids = [r["id"] for r in rows]
    assert ids.index(str(reopened.id)) < ids.index(str(newer.id))


def test_flags_list_and_resolve(pg_client, db_session, auth, super_admin_user):
    t_old = _ngn_tenant(db_session, code=None)
    t_new = _ngn_tenant(db_session, code=None)
    t_done = _ngn_tenant(db_session, code=None)
    payment = _payment(db_session, t_new, customer_email="payer@example.com")
    old = _flag(db_session, t_old, created=NOW - timedelta(days=2), country="GB")
    new = _flag(db_session, t_new, payment=payment, created=NOW - timedelta(days=1))
    done = _flag(
        db_session,
        t_done,
        status="resolved",
        reviewed_by=super_admin_user.id,
        reviewed_at=NOW,
        resolution="Customer is a Nigerian living abroad",
    )

    resp = pg_client.get(f"{SUBS}/billing-flags", headers=auth)  # default = open
    assert resp.status_code == 200, resp.text
    rows = resp.json()
    ids = [r["id"] for r in rows]
    assert str(done.id) not in ids
    assert ids.index(str(new.id)) < ids.index(str(old.id))  # newest first
    row = next(r for r in rows if r["id"] == str(new.id))
    assert set(row) == {
        "id",
        "tenant_id",
        "tenant_name",
        "reason",
        "card_country",
        "status",
        "payment_reference",
        "created_at",
        "reviewed_by",
        "reviewed_at",
        "resolution",
    }
    assert row["tenant_id"] == str(t_new.id) and row["tenant_name"] == t_new.name
    assert row["reason"] == "non_ng_card_on_naira" and row["card_country"] == "US"
    assert row["status"] == "open" and row["payment_reference"] == payment.reference
    assert row["reviewed_by"] is None and row["reviewed_at"] is None and row["resolution"] is None
    assert "payer@example.com" not in resp.text  # never the payer e-mail
    no_payment = next(r for r in rows if r["id"] == str(old.id))
    assert no_payment["payment_reference"] is None
    _capture("flags_list_open", None, resp)

    resolved = pg_client.get(f"{SUBS}/billing-flags?status=resolved", headers=auth).json()
    assert [r["id"] for r in resolved if r["id"] in {str(x.id) for x in (old, new, done)}] == [
        str(done.id)
    ]
    done_row = next(r for r in resolved if r["id"] == str(done.id))
    assert done_row["status"] == "resolved"
    assert done_row["reviewed_by"] == str(super_admin_user.id)
    assert done_row["resolution"] == "Customer is a Nigerian living abroad"

    every = {
        r["id"] for r in pg_client.get(f"{SUBS}/billing-flags?status=all", headers=auth).json()
    }
    assert {str(old.id), str(new.id), str(done.id)} <= every
    assert pg_client.get(f"{SUBS}/billing-flags?status=bogus", headers=auth).status_code == 422

    body = {"resolution": "Checked: genuine customer abroad"}
    res = pg_client.post(f"{SUBS}/billing-flags/{new.id}/resolve", json=body, headers=auth)
    assert res.status_code == 200, res.text
    _capture("flag_resolve_200", body, res)
    out = res.json()
    assert out["id"] == str(new.id) and out["status"] == "resolved"
    assert out["resolution"] == body["resolution"]
    assert out["reviewed_by"] == str(super_admin_user.id) and out["reviewed_at"] is not None
    db_session.expire_all()
    stored = db_session.get(BillingReviewFlag, new.id)
    assert stored.status == "resolved" and stored.reviewed_by == super_admin_user.id
    assert stored.reviewed_at is not None
    open_now = [r["id"] for r in pg_client.get(f"{SUBS}/billing-flags", headers=auth).json()]
    assert str(new.id) not in open_now and str(old.id) in open_now
    audit = (
        db_session.execute(select(AuditLog).where(AuditLog.action == "billing_flag_resolved"))
        .scalars()
        .all()
    )
    assert len(audit) == 1 and audit[0].resource_id == new.id


def test_resolve_twice_409(pg_client, db_session, auth):
    tenant = _ngn_tenant(db_session, code=None)
    flag = _flag(db_session, tenant)
    url = f"{SUBS}/billing-flags/{flag.id}/resolve"
    first = pg_client.post(url, json={"resolution": "first note"}, headers=auth)
    assert first.status_code == 200
    second = pg_client.post(url, json={"resolution": "second note"}, headers=auth)
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "already_resolved"
    _capture("flag_resolve_409", {"resolution": "second note"}, second)
    db_session.expire_all()
    assert db_session.get(BillingReviewFlag, flag.id).resolution == "first note"


def test_resolve_unknown_flag_404_and_validates_body(pg_client, db_session, auth):
    missing = pg_client.post(
        f"{SUBS}/billing-flags/{uuid4()}/resolve", json={"resolution": "fine"}, headers=auth
    )
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "flag_not_found"
    tenant = _ngn_tenant(db_session, code=None)
    flag = _flag(db_session, tenant)
    for bad in ({"resolution": "ab"}, {"resolution": "x" * 501}, {}):
        resp = pg_client.post(f"{SUBS}/billing-flags/{flag.id}/resolve", json=bad, headers=auth)
        assert resp.status_code == 422
    db_session.expire_all()
    assert db_session.get(BillingReviewFlag, flag.id).status == "open"


# ---- pinned admin shapes ---------------------------------------------------------------------


def test_payments_all_rows_have_provider(pg_client, db_session, auth):
    tenant = _usd_tenant(db_session)
    pay = _payment(db_session, tenant, currency="USD", amount=1500)
    resp = pg_client.get(f"{SUBS}/payments/all?tenant_id={tenant.id}", headers=auth)
    assert resp.status_code == 200
    row = next(r for r in resp.json() if r["id"] == str(pay.id))
    assert row["provider"] == "flutterwave" and row["currency"] == "USD"


def test_subscription_details_revenue_by_currency_never_mixed(pg_client, db_session, auth):
    tenant = _usd_tenant(db_session)
    _payment(db_session, tenant, currency="NGN", amount=4_000_000)
    _payment(db_session, tenant, currency="NGN", amount=500_000)
    _payment(db_session, tenant, currency="USD", amount=1500)
    _payment(db_session, tenant, currency="USD", amount=9900, status="failed")
    _payment(db_session, tenant, currency="NGN", amount=777_000, status="pending")
    resp = pg_client.get(f"{SUBS}/{tenant.id}", headers=auth)
    assert resp.status_code == 200, resp.text
    _capture("tenant_subscription_detail", None, resp)
    data = resp.json()
    assert data["revenue_by_currency"] == {"NGN": 4_500_000, "USD": 1500}
    assert all(isinstance(v, int) for v in data["revenue_by_currency"].values())
    assert data["total_revenue_naira"] == 45_000.0  # NGN only, major units
    assert data["total_payments"] == 3
    assert data["billing_currency"] == "USD" and data["billing_provider"] == "flutterwave"
    assert data["billing_currency_locked"] is True  # live paid subscription


def test_subscription_details_revenue_groups_currency_spellings_together(
    pg_client, db_session, auth
):
    """A stored "usd" row is the same currency as "USD": one total, never two buckets."""
    tenant = _usd_tenant(db_session)
    _payment(db_session, tenant, currency="USD", amount=1500)
    _payment(db_session, tenant, currency="usd", amount=2500)
    _payment(db_session, tenant, currency="Ngn", amount=500_000)
    _payment(db_session, tenant, currency="NGN", amount=700_000)
    data = pg_client.get(f"{SUBS}/{tenant.id}", headers=auth).json()
    assert data["revenue_by_currency"] == {"NGN": 1_200_000, "USD": 4000}
    assert data["total_payments"] == 4
    assert data["total_revenue_naira"] == 12_000.0


def test_subscription_details_legacy_tenant_and_no_payments(pg_client, db_session, auth):
    tenant = _tenant(
        db_session,
        subscription_tier="trial",
        subscription_status="trialing",
        billing_cycle=None,
        subscription_starts_at=None,
        subscription_ends_at=None,
        billing_currency=None,
        billing_provider=None,
    )
    data = pg_client.get(f"{SUBS}/{tenant.id}", headers=auth).json()
    assert data["revenue_by_currency"] == {}
    assert data["total_revenue_naira"] == 0.0
    assert data["billing_currency"] == "NGN" and data["billing_provider"] is None
    assert data["billing_currency_locked"] is False


def test_subscription_details_only_usd_revenue_leaves_naira_total_zero(pg_client, db_session, auth):
    tenant = _usd_tenant(db_session)
    _payment(db_session, tenant, currency="USD", amount=7000)
    data = pg_client.get(f"{SUBS}/{tenant.id}", headers=auth).json()
    assert data["revenue_by_currency"] == {"USD": 7000}
    assert data["total_revenue_naira"] == 0.0


def test_tenant_list_has_billing_currency(pg_client, db_session, auth):
    usd = _usd_tenant(db_session)
    legacy = _tenant(db_session, billing_currency=None, billing_provider=None)
    resp = pg_client.get(TENANTS, headers=auth)
    assert resp.status_code == 200, resp.text
    rows = {r["id"]: r for r in resp.json()}
    assert rows[str(usd.id)]["billing_currency"] == "USD"
    assert rows[str(usd.id)]["billing_provider"] == "flutterwave"
    assert rows[str(legacy.id)]["billing_currency"] == "NGN"  # never null
    assert rows[str(legacy.id)]["billing_provider"] is None
    assert all(r["billing_currency"] in ("NGN", "USD") for r in rows.values())
    _capture("tenant_list_row", None, _RowResp(rows[str(usd.id)]))


def test_tenant_list_with_subscription_filter_has_billing_currency(pg_client, db_session, auth):
    usd = _usd_tenant(db_session)
    resp = pg_client.get(f"{TENANTS}?subscription_tier=professional", headers=auth)
    assert resp.status_code == 200
    row = next(r for r in resp.json() if r["id"] == str(usd.id))
    assert row["billing_currency"] == "USD" and row["billing_provider"] == "flutterwave"


def test_tenant_detail_has_billing_currency(pg_client, db_session, auth):
    usd = _usd_tenant(db_session)
    legacy = _tenant(db_session, billing_currency=None, billing_provider=None)
    one = pg_client.get(f"{TENANTS}/{usd.id}", headers=auth)
    assert one.status_code == 200, one.text
    assert one.json()["billing_currency"] == "USD"
    assert one.json()["billing_provider"] == "flutterwave"
    old = pg_client.get(f"{TENANTS}/{legacy.id}", headers=auth).json()
    assert old["billing_currency"] == "NGN" and old["billing_provider"] is None


class _RowResp:
    """Adapter so a single list row can use the same capture helper."""

    status_code = 200

    def __init__(self, row):
        self._row = row

    def json(self):
        return self._row


# ---- fix round 1, item 1: Paystack override is END OF PERIOD past the first cycle -------------


def _paystack_tenant_past_first_cycle(db, days=95, **kw):
    """Paystack renewals never move subscription_starts_at and ends_at stays NULL."""
    kw.setdefault("subscription_starts_at", NOW - timedelta(days=days))
    kw.setdefault("subscription_ends_at", None)
    return _ngn_tenant(db, **kw)


def test_override_paystack_past_first_cycle_uses_next_payment_date(pg_client, db_session, ps, auth):
    next_payment = (NOW + timedelta(days=12)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    ps.sub = {
        "status": "active",
        "email_token": PLACEHOLDER_TOKEN,
        "next_payment_date": next_payment,
    }
    tenant = _paystack_tenant_past_first_cycle(db_session)
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200, resp.text
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_status == "active"
    assert fresh.subscription_ends_at == NOW + timedelta(days=12)
    assert datetime.fromisoformat(resp.json()["subscription_ends_at"]) == NOW + timedelta(days=12)
    assert resp.json()["cancelled_subscription"] is True


@pytest.mark.parametrize("bad", [None, "", "not-a-date", 12345, "2020-01-01T00:00:00.000Z"])
def test_override_paystack_unusable_next_payment_date_rolls_the_period(
    pg_client, db_session, ps, auth, bad
):
    ps.sub = {"status": "active", "email_token": PLACEHOLDER_TOKEN, "next_payment_date": bad}
    tenant = _paystack_tenant_past_first_cycle(db_session, days=95)
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200, resp.text
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_status == "active"
    # 95 days in, monthly: the first boundary after now is start + 4 periods (120 days)
    assert fresh.subscription_ends_at == tenant.subscription_starts_at + timedelta(days=120)


def test_override_paystack_rolled_period_annual(pg_client, db_session, ps, auth):
    tenant = _paystack_tenant_past_first_cycle(db_session, days=400, billing_cycle="annual")
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_status == "active"
    assert fresh.subscription_ends_at == tenant.subscription_starts_at + timedelta(days=730)


def test_override_paystack_without_a_stored_code_still_ends_at_the_period_end(
    pg_client, db_session, ps, auth
):
    tenant = _paystack_tenant_past_first_cycle(db_session, code=None)
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200
    assert resp.json()["cancelled_subscription"] is False
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_status == "active"
    assert fresh.subscription_ends_at == tenant.subscription_starts_at + timedelta(days=120)


def test_override_paystack_past_due_ends_now(pg_client, db_session, ps, auth):
    tenant = _paystack_tenant_past_first_cycle(db_session, subscription_status="past_due")
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_status == "canceled"
    assert fresh.subscription_ends_at <= datetime.now(UTC)


@pytest.mark.parametrize("provider_status", ["non-renewing", "expiring"])
def test_override_paystack_old_only_payment_row_does_not_end_access(
    pg_client, db_session, ps, auth, provider_status
):
    """Paystack renewals never create payment rows, so an old row proves nothing about the paid
    period: a paying tenant (retry after our own cancel, or a subscription disabled by e-mail)
    keeps access to the rolled period end."""
    ps.sub = {"status": provider_status, "email_token": PLACEHOLDER_TOKEN}
    tenant = _paystack_tenant_past_first_cycle(db_session, days=95)
    pay = db_session.execute(
        select(PaymentTransaction).where(PaymentTransaction.tenant_id == tenant.id)
    ).scalar_one()
    pay.created_at = NOW - timedelta(days=95)  # the ONLY row, from the first charge
    db_session.commit()
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200, resp.text
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_status == "active"
    assert fresh.subscription_ends_at == tenant.subscription_starts_at + timedelta(days=120)
    assert fresh.subscription_ends_at > datetime.now(UTC)
    if provider_status == "non-renewing":
        assert ps.cancelled == []  # already stopped: no second provider cancel


def test_override_paystack_stopped_but_recently_paid_keeps_the_period(
    pg_client, db_session, ps, auth
):
    ps.sub = {"status": "non-renewing", "email_token": PLACEHOLDER_TOKEN}
    tenant = _paystack_tenant_past_first_cycle(db_session)  # payment row created just now
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_status == "active"
    assert fresh.subscription_ends_at == tenant.subscription_starts_at + timedelta(days=120)


# ---- fix round 1, item 2: Paystack cross-tenant guard ------------------------------------------


def test_override_paystack_code_on_another_tenants_payment_cancels_nothing(
    pg_client, db_session, ps, auth
):
    other = _ngn_tenant(db_session, code="SUB_shared")
    tenant = _ngn_tenant(db_session, code="SUB_shared")
    messages, sink = _log_errors()
    try:
        _, resp = _override(pg_client, auth, tenant)
    finally:
        logger.remove(sink)
    assert resp.status_code == 200, resp.text
    assert resp.json()["cancelled_subscription"] is False
    assert resp.json()["billing_currency"] == "USD"  # the override itself still applies
    assert ps.get_calls == [] and ps.cancelled == []
    assert _history(db_session, tenant)[0].event_metadata["provider_cancel"] == (
        "held_by_other_tenant"
    )
    assert _fresh(db_session, other).billing_currency == "NGN"
    assert str(tenant.id) in "\n".join(messages)


def test_override_paystack_customer_funding_two_tenants_cancels_nothing(
    pg_client, db_session, ps, auth
):
    _ngn_tenant(db_session, code="SUB_other", customer_code="CUS_payer")
    tenant = _ngn_tenant(db_session, code="SUB_mine", customer_code="CUS_payer")
    messages, sink = _log_errors()
    try:
        _, resp = _override(pg_client, auth, tenant)
    finally:
        logger.remove(sink)
    assert resp.status_code == 200, resp.text
    assert resp.json()["cancelled_subscription"] is False
    assert ps.get_calls == [] and ps.cancelled == []
    assert _history(db_session, tenant)[0].event_metadata["provider_cancel"] == (
        "ambiguous_customer"
    )
    text = "\n".join(messages)
    assert str(tenant.id) in text and "CUS_payer" not in text and "@" not in text


def test_override_paystack_other_tenants_failed_payment_does_not_block(
    pg_client, db_session, ps, auth
):
    """Only the other tenant's SUCCESS payments by the same customer make the payer ambiguous."""
    other = _ngn_tenant(db_session, code=None)
    _payment(db_session, other, status="failed", customer_code="CUS_payer")
    tenant = _ngn_tenant(db_session, code="SUB_mine", customer_code="CUS_payer")
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200
    assert resp.json()["cancelled_subscription"] is True
    assert ps.cancelled == [("SUB_mine", PLACEHOLDER_TOKEN)]


def test_override_paystack_provider_customer_mismatch_is_502_and_changes_nothing(
    pg_client, db_session, ps, auth
):
    ps.sub = {
        "status": "active",
        "email_token": PLACEHOLDER_TOKEN,
        "customer": {"customer_code": "CUS_someone_else"},
    }
    tenant = _ngn_tenant(db_session, code="SUB_mine", customer_code="CUS_mine")
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 502
    assert resp.json()["detail"]["code"] == "provider_error"
    assert "CUS_" not in resp.text
    assert ps.get_calls == ["SUB_mine"] and ps.cancelled == []
    assert _fresh(db_session, tenant).billing_currency == "NGN"
    assert _history(db_session, tenant) == [] and _audit(db_session, tenant) == []


@pytest.mark.parametrize(
    "customer",
    [
        {"customer_code": "CUS_mine"},
        "CUS_mine",
        None,  # the field is absent: the shape is unverified on the sandbox, so no check
        {},
    ],
    ids=["matching-object", "matching-string", "absent", "empty-object"],
)
def test_override_paystack_provider_customer_match_or_absent_proceeds(
    pg_client, db_session, ps, auth, customer
):
    ps.sub = {"status": "active", "email_token": PLACEHOLDER_TOKEN}
    if customer is not None:
        ps.sub["customer"] = customer
    tenant = _ngn_tenant(db_session, code="SUB_mine", customer_code="CUS_mine")
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200, resp.text
    assert resp.json()["cancelled_subscription"] is True
    assert ps.cancelled == [("SUB_mine", PLACEHOLDER_TOKEN)]


# ---- fix round 1, item 3: commit/audit failure after a successful provider cancel --------------


@pytest.fixture
def savepoint_rollback(db_session, monkeypatch):
    """`db_session.rollback()` rolls back the fixture's OUTER transaction (after the first commit
    no savepoint is left), which would also delete the test's own rows. Call the returned
    function once the test data exists: a rollback then undoes only the work after that point,
    as it does in production."""
    holder: dict = {}

    def rollback():
        savepoint = holder.get("savepoint")
        if savepoint is not None and savepoint.is_active:
            savepoint.rollback()

    monkeypatch.setattr(db_session, "rollback", rollback)

    def arm():
        holder["savepoint"] = db_session.begin_nested()

    return arm


def test_override_not_recorded_after_provider_cancel_then_retry_succeeds(
    pg_client, db_session, ps, auth, monkeypatch, savepoint_rollback
):
    from app.services.enhanced_audit_service import EnhancedAuditService

    tenant = _ngn_tenant(db_session)
    savepoint_rollback()
    real = EnhancedAuditService.log_action

    def boom(self, *args, **kwargs):
        raise RuntimeError("audit store down: secret detail")

    monkeypatch.setattr(EnhancedAuditService, "log_action", boom)
    messages, sink = _log_errors()
    try:
        body, resp = _override(pg_client, auth, tenant)
    finally:
        logger.remove(sink)
    assert resp.status_code == 500
    detail = resp.json()["detail"]
    assert detail["code"] == "override_not_recorded_retry"
    assert "secret" not in resp.text and "audit store" not in resp.text
    _capture("override_500_not_recorded", body, resp)
    assert len(ps.cancelled) == 1  # the provider side already happened
    fresh = _fresh(db_session, tenant)
    assert fresh.billing_currency == "NGN" and fresh.billing_provider == "paystack"
    assert _history(db_session, tenant) == []
    text = "\n".join(messages)
    assert str(tenant.id) in text and "retry" in text and "secret" not in text

    # retry: the provider now reports the subscription as stopped, so no second cancel call
    monkeypatch.setattr(EnhancedAuditService, "log_action", real)
    ps.sub = {"status": "non-renewing", "email_token": PLACEHOLDER_TOKEN}
    retry = pg_client.post(f"{SUBS}/{tenant.id}/billing-currency", json=body, headers=auth)
    assert retry.status_code == 200, retry.text
    assert retry.json()["cancelled_subscription"] is True
    assert len(ps.cancelled) == 1
    assert _fresh(db_session, tenant).billing_currency == "USD"
    assert len(_history(db_session, tenant)) == 1 and len(_audit(db_session, tenant)) == 1


def test_override_failure_without_a_provider_cancel_is_the_generic_500(
    pg_client, db_session, ps, auth, monkeypatch, savepoint_rollback
):
    from app.services.enhanced_audit_service import EnhancedAuditService

    monkeypatch.setattr(
        EnhancedAuditService, "log_action", lambda self, *a, **k: (_ for _ in ()).throw(KeyError())
    )
    tenant = _tenant(
        db_session,
        subscription_tier="trial",
        subscription_status="trialing",
        billing_cycle=None,
        subscription_starts_at=None,
        subscription_ends_at=None,
    )
    savepoint_rollback()  # armed: the rollback below must really undo the pending override
    _, resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 500
    # not the "retry" code: nothing was cancelled at the provider
    assert "override_not_recorded_retry" not in resp.text
    fresh = _fresh(db_session, tenant)
    assert fresh.billing_currency is None and fresh.billing_currency_locked_at is None
    assert _history(db_session, tenant) == []


def test_override_response_does_not_reload_the_tenant_after_the_commit(
    pg_client, db_session, ps, auth, monkeypatch
):
    """The override is recorded once log_action commits; a failed reload afterwards must not
    turn it into a 500 (the response is built from values read before the commit)."""
    from sqlalchemy import delete

    from app.services.enhanced_audit_service import EnhancedAuditService

    real = EnhancedAuditService.log_action
    tenant = _tenant(
        db_session,
        subscription_tier="trial",
        subscription_status="trialing",
        billing_cycle=None,
        subscription_starts_at=None,
        subscription_ends_at=None,
    )
    tenant_id = tenant.id

    def commit_then_lose_the_row(self, *args, **kwargs):
        result = real(self, *args, **kwargs)
        db_session.execute(delete(Tenant).where(Tenant.id == tenant_id))
        db_session.expire_all()  # any later attribute read of the tenant would now raise
        return result

    monkeypatch.setattr(EnhancedAuditService, "log_action", commit_then_lose_the_row)
    resp = pg_client.post(
        f"{SUBS}/{tenant_id}/billing-currency",
        json={"currency": "USD", "reason": "moving abroad"},
        headers=auth,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["billing_currency"] == "USD"
    assert resp.json()["billing_currency_locked_at"] is not None


# ---- fix round 1, item 4: one shared "provider subscription is stopped" rule -------------------


@pytest.mark.parametrize(
    ("provider", "status", "stopped"),
    [
        ("flutterwave", "cancelled", True),
        ("flutterwave", "Canceled", True),
        (" flutterwave".strip(), " CANCELLED ", True),
        ("flutterwave", "active", False),
        ("flutterwave", "inactive", False),
        ("flutterwave", "expired", False),
        ("flutterwave", "paused", False),
        ("flutterwave", "non-renewing", False),
        ("flutterwave", "", False),
        ("flutterwave", None, False),
        ("paystack", "non-renewing", True),
        ("paystack", "cancelled", True),
        ("paystack", "canceled", True),
        ("paystack", "complete", True),
        ("paystack", "completed", True),
        ("paystack", "active", False),
        ("paystack", "attention", False),
        ("paystack", None, False),
        ("stripe", "cancelled", False),
    ],
)
def test_provider_status_helper(provider, status, stopped):
    from app.services.billing.provider_status import is_subscription_stopped

    assert is_subscription_stopped(provider, {"status": status}) is stopped


@pytest.mark.parametrize("payload", [None, "cancelled", [], {}, {"state": "cancelled"}])
def test_provider_status_helper_unreadable_is_not_stopped(payload):
    from app.services.billing.provider_status import is_subscription_stopped

    assert is_subscription_stopped("flutterwave", payload) is False
    assert is_subscription_stopped("paystack", payload) is False


@pytest.mark.parametrize("status", ["inactive", "expired", "paused", "active", None, ""])
def test_override_flutterwave_failed_cancel_only_cancelled_counts_as_stopped(
    pg_client, db_session, fw, auth, status
):
    fw.cancel_error = ProviderError("boom", status_code=400)
    fw.sub_status = status
    tenant = _usd_tenant(db_session)
    _, resp = _override(pg_client, auth, tenant, currency="NGN")
    assert resp.status_code == 502
    assert _fresh(db_session, tenant).billing_currency == "USD"


def test_override_flutterwave_failed_cancel_unreadable_status_is_502(
    pg_client, db_session, fw, auth
):
    fw.cancel_error = ProviderError("boom", status_code=400)
    fw.get_error = ProviderError("down", status_code=503)
    tenant = _usd_tenant(db_session)
    _, resp = _override(pg_client, auth, tenant, currency="NGN")
    assert resp.status_code == 502


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("cancelled", True),
        ("Canceled", True),
        ("inactive", False),
        ("expired", False),
        ("active", False),
        (None, False),
    ],
)
def test_usd_cancel_inactive_check_uses_the_shared_rule(db_session, fw, status, expected):
    import asyncio

    from app.services.subscription_service import SubscriptionService

    fw.sub_status = status
    got = asyncio.run(SubscriptionService(db_session)._usd_subscription_is_inactive(fw, "4242"))
    assert got is expected


def test_usd_cancel_inactive_check_unreadable_provider_is_false(db_session, fw):
    import asyncio

    from app.services.subscription_service import SubscriptionService

    fw.get_error = ProviderError("down", status_code=503)
    assert asyncio.run(SubscriptionService(db_session)._usd_subscription_is_inactive(fw, "1")) is (
        False
    )
