"""Enterprise by member count: quotes, on-demand custom provider plan, card checkout, settlement.

Money path. Postgres (`pg_client`): row locks, the offer lifecycle and the settlement transaction
are part of what is under test. Providers are fakes or ``httpx.MockTransport``; nothing touches
the network. Amounts are integer minor units.
"""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.routing import APIRoute
from loguru import logger
from passlib.context import CryptContext
from sqlalchemy import select

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.security import create_access_token
from app.db.models.audit import AuditLog
from app.db.models.enterprise_offer import EnterpriseOffer
from app.db.models.payment import PaymentTransaction  # noqa: F401
from app.db.models.platform_admin import PlatformAdmin, PlatformAdminRole
from app.db.models.subscription import SubscriptionHistory
from app.db.models.tenant import Tenant, TenantCapabilities
from app.db.models.user import UserRole
from app.main import app
from app.schemas.user import UserResponse
from app.services.billing import enterprise, registry
from app.services.billing.providers.base import ProviderError, VerifiedCharge
from app.services.billing.providers.flutterwave import FlutterwaveProvider
from app.services.billing.providers.paystack import PaystackProvider
from app.services.enhanced_audit_service import EnhancedAuditService
from app.utils.http_rate_limiter import payment_rate_limit, platform_admin_rate_limit

SUBS = "/api/v1/platform/subscriptions"
PRICING = "/api/v1/platform/pricing"
INIT = "/api/v1/subscription/upgrade/initialize"
VERIFY = "/api/v1/subscription/upgrade/verify"
MY_SUB = "/api/v1/subscription/my-subscription"

PLACEHOLDER_KEY = "sk_test_placeholder_not_real"


# ---- provider layer: Paystack ------------------------------------------------------------


@pytest.fixture
def _paystack_cfg(monkeypatch):
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", PLACEHOLDER_KEY)
    monkeypatch.setattr(settings, "PAYSTACK_BASE_URL", "https://api.paystack.example")


def _ps(handler) -> PaystackProvider:
    return PaystackProvider(None, transport=httpx.MockTransport(handler))


def _recorder(response: httpx.Response, sent: list):
    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return response

    return handler


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("interval", "paystack_interval"), [("monthly", "monthly"), ("annual", "annually")]
)
async def test_paystack_create_plan_body(_paystack_cfg, interval, paystack_interval):
    sent: list = []
    ok = httpx.Response(200, json={"status": True, "data": {"plan_code": "PLN_abc123"}})
    plan = await _ps(_recorder(ok, sent)).create_plan(
        "luran-enterprise-NGN-25m-monthly-ab12cd34", 7_500_000, interval, "NGN"
    )
    assert plan == "PLN_abc123"
    (req,) = sent
    assert (req.method, req.url.path) == ("POST", "/plan")
    assert json.loads(req.content) == {
        "name": "luran-enterprise-NGN-25m-monthly-ab12cd34",
        "amount": 7_500_000,
        "interval": paystack_interval,
        "currency": "NGN",
    }
    assert req.headers["authorization"] == f"Bearer {PLACEHOLDER_KEY}"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("currency", "amount", "interval"),
    [
        ("USD", 7500, "monthly"),
        ("NGN", 0, "monthly"),
        ("NGN", -5, "monthly"),
        ("NGN", 100, "weekly"),
    ],
)
async def test_paystack_create_plan_refuses_bad_input_without_a_request(
    _paystack_cfg, currency, amount, interval
):
    sent: list = []
    with pytest.raises(ProviderError):
        await _ps(_recorder(httpx.Response(200, json={}), sent)).create_plan(
            "n", amount, interval, currency
        )
    assert sent == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [500, 502, 400, 401, 422])
async def test_paystack_create_plan_error_is_generic_and_never_echoes_the_body(
    _paystack_cfg, status
):
    leak = {"status": False, "message": f"secret detail {PLACEHOLDER_KEY}"}
    with pytest.raises(ProviderError) as exc:
        await _ps(_recorder(httpx.Response(status, json=leak), [])).create_plan(
            "n", 100, "monthly", "NGN"
        )
    assert PLACEHOLDER_KEY not in str(exc.value)
    assert "secret detail" not in str(exc.value)
    assert exc.value.status_code == status


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"status": True, "data": {}},
        {"status": False, "data": {"plan_code": "PLN_x"}},
        {"status": True, "data": {"plan_code": "bad code/with slash"}},
        {"status": True, "data": {"plan_code": ""}},
        ["not", "a", "dict"],
    ],
)
async def test_paystack_create_plan_unusable_response_is_a_provider_error(_paystack_cfg, body):
    with pytest.raises(ProviderError):
        await _ps(_recorder(httpx.Response(200, json=body), [])).create_plan(
            "n", 100, "monthly", "NGN"
        )


@pytest.mark.asyncio
async def test_paystack_create_plan_connection_failure_is_a_provider_error(_paystack_cfg):
    def boom(request):
        raise httpx.ConnectError("down")

    with pytest.raises(ProviderError):
        await _ps(boom).create_plan("n", 100, "monthly", "NGN")


def _ps_init(**over):
    kw = {
        "tenant_id": "11111111-2222-3333-4444-555555555555",
        "email": "owner@example.com",
        "tier": "enterprise",
        "billing_cycle": "annual",
        "currency": "NGN",
        "amount_minor": 75_000_000,
        "reference": "ignored",
        "callback_url": "https://app.example/cb",
        "plan_id": "PLN_abc123",
    }
    kw.update(over)
    return kw


@pytest.mark.asyncio
async def test_paystack_initialize_with_plan_id_posts_the_custom_plan(_paystack_cfg):
    sent: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        ref = json.loads(request.content)["reference"]
        return httpx.Response(
            200,
            json={
                "status": True,
                "data": {
                    "authorization_url": "https://checkout.paystack.example/abc",
                    "access_code": "AC_placeholder",
                    "reference": ref,
                },
            },
        )

    session = await _ps(handler).initialize_subscription(**_ps_init())
    (req,) = sent
    assert (req.method, req.url.path) == ("POST", "/transaction/initialize")
    body = json.loads(req.content)
    assert body["email"] == "owner@example.com"
    assert body["amount"] == 75_000_000
    assert body["plan"] == "PLN_abc123"
    assert body["reference"].startswith("luran_ent_")
    assert body["callback_url"] == "https://app.example/cb"
    assert body["metadata"]["tier"] == "enterprise"
    assert body["metadata"]["billing_cycle"] == "annual"
    assert body["metadata"]["tenant_id"] == "11111111-2222-3333-4444-555555555555"
    assert session.provider == "paystack"
    assert session.reference == body["reference"]
    assert (session.amount, session.currency) == (75_000_000, "NGN")
    assert session.access_code == "AC_placeholder"
    assert session.authorization_url == "https://checkout.paystack.example/abc"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "over",
    [
        {"amount_minor": None},
        {"amount_minor": 0},
        {"currency": "USD"},
        {"plan_id": "bad id/with slash"},
        {"plan_id": ""},
    ],
)
async def test_paystack_initialize_with_plan_id_refuses_bad_input(_paystack_cfg, over):
    sent: list = []
    with pytest.raises(ProviderError):
        await _ps(_recorder(httpx.Response(200, json={}), sent)).initialize_subscription(
            **_ps_init(**over)
        )
    assert sent == []


@pytest.mark.asyncio
async def test_paystack_initialize_with_plan_id_rejects_a_foreign_reference(_paystack_cfg):
    ok = httpx.Response(
        200,
        json={
            "status": True,
            "data": {"authorization_url": "https://x", "access_code": "a", "reference": "other"},
        },
    )
    with pytest.raises(ProviderError):
        await _ps(_recorder(ok, [])).initialize_subscription(**_ps_init())


@pytest.mark.asyncio
async def test_paystack_initialize_with_plan_id_failure_is_generic(_paystack_cfg):
    leak = httpx.Response(400, json={"message": f"secret {PLACEHOLDER_KEY}"})
    with pytest.raises(ProviderError) as exc:
        await _ps(_recorder(leak, [])).initialize_subscription(**_ps_init())
    assert PLACEHOLDER_KEY not in str(exc.value)


# ---- provider layer: Flutterwave ---------------------------------------------------------


@pytest.fixture
def _fw_cfg(monkeypatch):
    monkeypatch.setattr(settings, "FLUTTERWAVE_SECRET_KEY", "FLWSECK_TEST-placeholder")


def _fw(handler) -> FlutterwaveProvider:
    return FlutterwaveProvider(None, transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("interval", "fw_interval", "amount", "text"),
    [("monthly", "monthly", 7500, "75.00"), ("annual", "yearly", 75000, "750.00")],
)
async def test_flutterwave_create_plan_maps_interval_and_currency(
    _fw_cfg, interval, fw_interval, amount, text
):
    sent: list = []
    plan = await _fw(_recorder(httpx.Response(200, json={"data": {"id": 321}}), sent)).create_plan(
        "luran-enterprise-USD-25m", amount, interval, "USD"
    )
    assert plan == "321"
    (req,) = sent
    assert (req.method, req.url.path) == ("POST", "/v3/payment-plans")
    assert json.loads(req.content) == {
        "amount": text,
        "name": "luran-enterprise-USD-25m",
        "interval": fw_interval,
        "currency": "USD",
    }


@pytest.mark.asyncio
async def test_flutterwave_create_plan_refuses_ngn_without_a_request(_fw_cfg):
    sent: list = []
    with pytest.raises(ProviderError, match="USD"):
        await _fw(_recorder(httpx.Response(200, json={}), sent)).create_plan(
            "n", 7_500_000, "monthly", "NGN"
        )
    assert sent == []


def _fw_init(**over):
    kw = {
        "tenant_id": "t-1",
        "email": "owner@example.com",
        "tier": "enterprise",
        "billing_cycle": "annual",
        "currency": "USD",
        "amount_minor": 75000,
        "reference": "luran_usd_ref1",
        "callback_url": "https://app.example/cb",
        "plan_id": "321",
    }
    kw.update(over)
    return kw


@pytest.mark.asyncio
async def test_flutterwave_initialize_with_plan_id_uses_that_plan_not_the_tier_plan(_fw_cfg):
    sent: list = []
    ok = httpx.Response(200, json={"data": {"link": "https://checkout.example/pay/x"}})
    session = await _fw(_recorder(ok, sent)).initialize_subscription(**_fw_init())
    body = json.loads(sent[0].content)
    assert body["payment_plan"] == "321"
    assert body["amount"] == "750.00"
    assert body["currency"] == "USD"
    assert body["tx_ref"] == "luran_usd_ref1"
    assert body["meta"]["tier"] == "enterprise"
    assert (session.amount, session.currency, session.reference) == (75000, "USD", "luran_usd_ref1")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "over",
    [
        {"amount_minor": None},
        {"amount_minor": 0},
        {"plan_id": "12ab"},
        {"plan_id": ""},
        {"currency": "NGN"},
    ],
)
async def test_flutterwave_initialize_with_plan_id_refuses_bad_input(_fw_cfg, over):
    sent: list = []
    with pytest.raises(ProviderError):
        await _fw(_recorder(httpx.Response(200, json={}), sent)).initialize_subscription(
            **_fw_init(**over)
        )
    assert sent == []


# ---- shared fixtures and builders --------------------------------------------------------


def _capture(name: str, request: dict | None, resp) -> None:
    """Write a real request/response pair to $CAPTURE_DIR (used for the report / FE guide)."""
    out = os.environ.get("CAPTURE_DIR")
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        pair = {"status_code": resp.status_code, "request": request, "response": resp.json()}
        (Path(out) / f"{name}.json").write_text(json.dumps(pair, indent=2, default=str))


class Gateway:
    """Real Paystack/Flutterwave providers over mock transports; records every request.

    Flutterwave's ``verify`` / ``cancel`` / ``find_subscription_id`` are doubles (they answer from
    ``charge`` / ``new_subscription_id``); plan creation and checkout initialisation run the real
    provider code so the request bodies are the real ones.
    """

    def __init__(self, db):
        self.db = db
        self.sent: list[tuple[str, str, dict]] = []  # (provider, path, body)
        self.fail_plan_with: int | None = None
        self.charge: VerifiedCharge | None = None
        self.verified: list[str] = []
        self.cancelled: list[str] = []
        self.cancel_error: Exception | None = None
        self.find_calls: list[tuple] = []
        self.new_subscription_id: str | None = "9001"

    def _record(self, name: str, request: httpx.Request) -> dict:
        body = json.loads(request.content) if request.content else {}
        self.sent.append((name, request.url.path, body))
        return body

    def paystack_handler(self, request: httpx.Request) -> httpx.Response:
        body = self._record("paystack", request)
        if request.url.path == "/plan":
            if self.fail_plan_with:
                return httpx.Response(self.fail_plan_with, json={"message": "boom"})
            return httpx.Response(200, json={"status": True, "data": {"plan_code": "PLN_ent_1"}})
        if request.url.path == "/transaction/initialize":
            return httpx.Response(
                200,
                json={
                    "status": True,
                    "data": {
                        "authorization_url": "https://checkout.paystack.example/ent",
                        "access_code": "AC_placeholder",
                        "reference": body["reference"],
                    },
                },
            )
        return httpx.Response(404, json={})

    def flutterwave_handler(self, request: httpx.Request) -> httpx.Response:
        self._record("flutterwave", request)
        if request.url.path.endswith("/payment-plans"):
            if self.fail_plan_with:
                return httpx.Response(self.fail_plan_with, json={"message": "boom"})
            return httpx.Response(200, json={"status": "success", "data": {"id": 321}})
        if request.url.path.endswith("/payments"):
            return httpx.Response(
                200, json={"status": "success", "data": {"link": "https://checkout.example/ent"}}
            )
        return httpx.Response(404, json={})

    def plans(self, name: str) -> list[dict]:
        return [b for n, p, b in self.sent if n == name and p.endswith(("/plan", "/payment-plans"))]

    def initializations(self, name: str) -> list[dict]:
        return [
            b
            for n, p, b in self.sent
            if n == name and p.endswith(("/transaction/initialize", "/payments"))
        ]


class _FwDouble(FlutterwaveProvider):
    def __init__(self, db, gateway: Gateway):
        super().__init__(db, transport=httpx.MockTransport(gateway.flutterwave_handler))
        self.gw = gateway

    async def verify(self, transaction_ref):
        self.gw.verified.append(transaction_ref)
        return self.gw.charge

    async def cancel(self, subscription_id, *, email_token=None):
        if self.gw.cancel_error:
            raise self.gw.cancel_error
        self.gw.cancelled.append(subscription_id)

    async def find_subscription_id(self, email, plan_id):
        self.gw.find_calls.append((email, plan_id))
        return self.gw.new_subscription_id


@pytest.fixture(autouse=True)
def _cfg(monkeypatch):
    app.dependency_overrides[platform_admin_rate_limit] = lambda: None
    app.dependency_overrides[payment_rate_limit] = lambda: None
    monkeypatch.setattr(settings, "BILLING_PROVIDER_NGN", "paystack")
    monkeypatch.setattr(settings, "BILLING_PROVIDER_USD", "flutterwave")
    monkeypatch.setattr(settings, "FLUTTERWAVE_SECRET_KEY", "FLWSECK_TEST-placeholder")
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", PLACEHOLDER_KEY)
    monkeypatch.setattr(settings, "PAYSTACK_BASE_URL", "https://api.paystack.example")
    yield
    app.dependency_overrides.pop(platform_admin_rate_limit, None)
    app.dependency_overrides.pop(payment_rate_limit, None)


@pytest.fixture
def gw(db_session, monkeypatch):
    gateway = Gateway(db_session)

    def get_provider(name, db):
        if name == "flutterwave":
            return _FwDouble(db, gateway)
        return PaystackProvider(db, transport=httpx.MockTransport(gateway.paystack_handler))

    monkeypatch.setattr(registry, "get_provider", get_provider)
    return gateway


@pytest.fixture
def auth(super_admin_token):
    return {"Authorization": f"Bearer {super_admin_token}"}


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


def _tenant(db, currency="USD", **kw):
    kw.setdefault("subscription_tier", "trial")
    kw.setdefault("subscription_status", "trial_expired")
    tenant = Tenant(
        name=f"t-{uuid4().hex[:8]}",
        display_name="Enterprise Test",
        api_key_hash="dummy",
        billing_currency=currency,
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


def _make_offer(client, auth, tenant, members=25, cycle="monthly", reason="Signed 25 seat deal"):
    body = {"members": members, "billing_cycle": cycle, "reason": reason}
    return body, client.post(f"{SUBS}/{tenant.id}/enterprise-offer", json=body, headers=auth)


def _offers(db, tenant) -> list[EnterpriseOffer]:
    db.expire_all()
    return list(
        db.execute(
            select(EnterpriseOffer)
            .where(EnterpriseOffer.tenant_id == tenant.id)
            .order_by(EnterpriseOffer.created_at, EnterpriseOffer.id)
        ).scalars()
    )


def _fresh(db, tenant) -> Tenant:
    db.expire_all()
    return db.get(Tenant, tenant.id)


def _errors():
    messages: list[str] = []
    return messages, logger.add(lambda m: messages.append(str(m)), level="ERROR")


# ---- quotes ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("currency", "cycle", "per_member", "monthly", "total", "display"),
    [
        ("NGN", "monthly", 300_000, 7_500_000, 7_500_000, "₦75,000"),
        ("NGN", "annual", 300_000, 7_500_000, 75_000_000, "₦750,000"),
        ("USD", "monthly", 300, 7_500, 7_500, "$75"),
        ("USD", "annual", 300, 7_500, 75_000, "$750"),
    ],
)
def test_enterprise_quote_function(currency, cycle, per_member, monthly, total, display):
    assert enterprise.enterprise_quote(currency, 25, cycle) == {
        "currency": currency,
        "members": 25,
        "billing_cycle": cycle,
        "per_member_monthly": per_member,
        "monthly_total": monthly,
        "total": total,
        "total_display": display,
    }


def test_enterprise_quote_rejects_unknown_cycle_and_non_positive_members():
    with pytest.raises(ValueError):
        enterprise.enterprise_quote("USD", 25, "weekly")
    with pytest.raises(ValueError):
        enterprise.enterprise_quote("USD", 0, "monthly")


def test_rates_match_the_owner_decision():
    from app.services import plan_catalog

    assert plan_catalog.ENTERPRISE_NGN_KOBO_PER_MEMBER_MONTH == 300_000
    assert plan_catalog.ENTERPRISE_USD_CENTS_PER_MEMBER_MONTH == 300


@pytest.mark.parametrize(
    ("currency", "cycle", "total", "display"),
    [
        ("NGN", "monthly", 7_500_000, "₦75,000"),
        ("NGN", "annual", 75_000_000, "₦750,000"),
        ("USD", "monthly", 7_500, "$75"),
        ("USD", "annual", 75_000, "$750"),
    ],
)
def test_quote_endpoint(pg_client, auth, currency, cycle, total, display):
    body = {"members": 25, "billing_cycle": cycle, "currency": currency}
    resp = pg_client.post(f"{PRICING}/enterprise/calculate", json=body, headers=auth)
    assert resp.status_code == 200, resp.text
    _capture(f"quote_{currency.lower()}_{cycle}", body, resp)
    data = resp.json()
    assert data["total"] == total and data["total_display"] == display
    assert set(data) == {
        "currency",
        "members",
        "billing_cycle",
        "per_member_monthly",
        "monthly_total",
        "total",
        "total_display",
    }


@pytest.mark.parametrize(
    "body",
    [
        {"conversations": 50000},  # the retired body
        {"conversations": 50000, "members": 25, "billing_cycle": "monthly", "currency": "NGN"},
        {"members": 0, "billing_cycle": "monthly", "currency": "NGN"},
        {"members": 25, "billing_cycle": "weekly", "currency": "NGN"},
        {"members": 25, "billing_cycle": "monthly", "currency": "EUR"},
        {"members": 25, "billing_cycle": "monthly"},
        {"members": "many", "billing_cycle": "monthly", "currency": "USD"},
    ],
)
def test_quote_endpoint_rejects_the_old_and_malformed_bodies(pg_client, auth, body):
    resp = pg_client.post(f"{PRICING}/enterprise/calculate", json=body, headers=auth)
    assert resp.status_code == 422, resp.text


def test_quote_endpoint_needs_a_super_admin(pg_client, regular_user_token, staff_token):
    body = {"members": 25, "billing_cycle": "monthly", "currency": "USD"}
    url = f"{PRICING}/enterprise/calculate"
    assert pg_client.post(url, json=body).status_code == 401
    tenant_user = {"Authorization": f"Bearer {regular_user_token}"}
    assert pg_client.post(url, json=body, headers=tenant_user).status_code in (401, 403)
    assert (
        pg_client.post(
            url, json=body, headers={"Authorization": f"Bearer {staff_token}"}
        ).status_code
        == 403
    )


def test_legacy_enterprise_endpoints_are_untouched(pg_client, auth):
    assert pg_client.get(f"{PRICING}/enterprise/tiers", headers=auth).status_code == 200
    resp = pg_client.post(
        f"{PRICING}/enterprise/compare", json={"conversations": 40000}, headers=auth
    )
    assert resp.status_code == 200


# ---- offer creation ----------------------------------------------------------------------


def test_offer_usd_monthly_creates_a_flutterwave_plan(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    body, resp = _make_offer(pg_client, auth, tenant)
    assert resp.status_code == 200, resp.text
    _capture("offer_create_usd_200", body, resp)
    data = resp.json()
    offer = _offers(db_session, tenant)[0]
    assert data == {
        "offer_id": str(offer.id),
        "currency": "USD",
        "members": 25,
        "billing_cycle": "monthly",
        "amount": 7_500,
        "amount_display": "$75",
        "provider": "flutterwave",
        "status": "open",
    }
    (plan,) = gw.plans("flutterwave")
    assert plan["amount"] == "75.00" and plan["interval"] == "monthly"
    assert plan["currency"] == "USD"
    assert plan["name"] == f"luran-enterprise-USD-25m-monthly-{offer.id.hex[:8]}"
    assert (offer.provider, offer.provider_plan_id, offer.status) == ("flutterwave", "321", "open")
    assert (offer.amount_minor, offer.currency, offer.members) == (7_500, "USD", 25)
    assert offer.paid_reference is None and offer.created_by is not None


def test_offer_usd_annual_maps_to_a_yearly_plan_of_ten_months(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    _, resp = _make_offer(pg_client, auth, tenant, cycle="annual")
    assert resp.status_code == 200, resp.text
    (plan,) = gw.plans("flutterwave")
    assert plan["amount"] == "750.00" and plan["interval"] == "yearly"
    assert resp.json()["amount"] == 75_000 and resp.json()["amount_display"] == "$750"


def test_offer_ngn_monthly_creates_a_paystack_plan(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "NGN")
    body, resp = _make_offer(pg_client, auth, tenant)
    assert resp.status_code == 200, resp.text
    _capture("offer_create_ngn_200", body, resp)
    assert resp.json()["provider"] == "paystack"
    assert resp.json()["amount"] == 7_500_000 and resp.json()["amount_display"] == "₦75,000"
    (plan,) = gw.plans("paystack")
    assert plan["amount"] == 7_500_000 and plan["interval"] == "monthly"
    assert plan["currency"] == "NGN"
    assert plan["name"].startswith("luran-enterprise-NGN-25m-monthly-")
    assert _offers(db_session, tenant)[0].provider_plan_id == "PLN_ent_1"


def test_offer_ngn_annual_is_ten_months_and_annually(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "NGN")
    _, resp = _make_offer(pg_client, auth, tenant, cycle="annual")
    assert resp.status_code == 200, resp.text
    (plan,) = gw.plans("paystack")
    assert plan["amount"] == 75_000_000 and plan["interval"] == "annually"


def test_offer_for_a_legacy_null_currency_tenant_is_ngn(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, None)
    _, resp = _make_offer(pg_client, auth, tenant)
    assert resp.status_code == 200, resp.text
    assert (resp.json()["currency"], resp.json()["provider"]) == ("NGN", "paystack")


def test_offer_currency_comes_from_the_tenant_never_the_request(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    body = {"members": 5, "billing_cycle": "monthly", "reason": "five seats", "currency": "NGN"}
    resp = pg_client.post(f"{SUBS}/{tenant.id}/enterprise-offer", json=body, headers=auth)
    assert resp.status_code == 200, resp.text
    assert resp.json()["currency"] == "USD" and resp.json()["amount"] == 1_500
    body["amount"] = 1
    resp = pg_client.post(f"{SUBS}/{tenant.id}/enterprise-offer", json=body, headers=auth)
    assert resp.json()["amount"] == 1_500  # a client-supplied amount is ignored


def test_offer_writes_history_and_audit_with_ids_only(
    pg_client, db_session, gw, auth, super_admin_user
):
    tenant = _tenant(db_session, "USD")
    _, resp = _make_offer(pg_client, auth, tenant, reason="Annual deal signed by finance")
    assert resp.status_code == 200, resp.text
    offer = _offers(db_session, tenant)[0]
    db_session.expire_all()
    (history,) = db_session.execute(
        select(SubscriptionHistory).where(
            SubscriptionHistory.tenant_id == tenant.id,
            SubscriptionHistory.action == "enterprise_offer",
        )
    ).scalars()
    assert history.reason == "Annual deal signed by finance"
    assert history.changed_by_type == "platform_admin"
    assert history.changed_by_id == super_admin_user.id
    assert history.changed_by_name == super_admin_user.full_name
    meta = history.event_metadata
    assert meta["offer_id"] == str(offer.id)
    assert (meta["currency"], meta["members"], meta["billing_cycle"]) == ("USD", 25, "monthly")
    assert (meta["amount"], meta["provider"], meta["provider_plan_id"]) == (
        7_500,
        "flutterwave",
        "321",
    )
    audit = list(
        db_session.execute(
            select(AuditLog).where(
                AuditLog.resource_id == tenant.id, AuditLog.action == "enterprise_offer_created"
            )
        ).scalars()
    )
    assert len(audit) == 1
    blob = json.dumps(meta) + json.dumps(audit[0].changes, default=str)
    assert "@" not in blob and super_admin_user.email not in blob
    assert "FLWSECK" not in blob and PLACEHOLDER_KEY not in blob


def test_second_offer_voids_the_first(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    _, first = _make_offer(pg_client, auth, tenant, members=10)
    body, second = _make_offer(pg_client, auth, tenant, members=40, cycle="annual")
    assert first.status_code == second.status_code == 200
    _capture("offer_create_second_voids_first", body, second)
    rows = _offers(db_session, tenant)
    by_id = {str(r.id): r for r in rows}
    assert by_id[first.json()["offer_id"]].status == "void"
    assert by_id[second.json()["offer_id"]].status == "open"
    assert [r.status for r in rows].count("open") == 1
    got = pg_client.get(f"{SUBS}/{tenant.id}/enterprise-offer", headers=auth)
    assert got.json()["offer_id"] == second.json()["offer_id"]
    history = db_session.execute(
        select(SubscriptionHistory).where(
            SubscriptionHistory.tenant_id == tenant.id,
            SubscriptionHistory.action == "enterprise_offer",
        )
    ).scalars()
    voided = [h.event_metadata.get("voided_offer_ids") for h in history]
    assert [first.json()["offer_id"]] in voided


def test_one_open_offer_per_tenant_is_enforced_by_the_database(db_session):
    from sqlalchemy.exc import IntegrityError

    tenant = _tenant(db_session, "USD")
    for _ in range(2):
        db_session.add(
            EnterpriseOffer(
                tenant_id=tenant.id,
                currency="USD",
                members=1,
                billing_cycle="monthly",
                amount_minor=300,
                provider="flutterwave",
                provider_plan_id="1",
            )
        )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_offer_of_another_tenant_is_untouched_by_a_new_offer(pg_client, db_session, gw, auth):
    a, b = _tenant(db_session, "USD"), _tenant(db_session, "USD")
    _, ra = _make_offer(pg_client, auth, a)
    _, rb = _make_offer(pg_client, auth, b)
    assert [o.status for o in _offers(db_session, a)] == ["open"]
    assert [o.status for o in _offers(db_session, b)] == ["open"]
    got = pg_client.get(f"{SUBS}/{a.id}/enterprise-offer", headers=auth)
    assert got.json()["offer_id"] == ra.json()["offer_id"] != rb.json()["offer_id"]


@pytest.mark.parametrize("verb", ["post", "get"])
def test_offer_endpoints_need_a_super_admin(
    pg_client, db_session, gw, regular_user_token, staff_token, verb
):
    tenant = _tenant(db_session, "USD")
    url = f"{SUBS}/{tenant.id}/enterprise-offer"
    kwargs = {"json": {"members": 5, "billing_cycle": "monthly", "reason": "five seats"}}
    if verb == "get":
        kwargs = {}
    call = getattr(pg_client, verb)
    assert call(url, **kwargs).status_code == 401
    tenant_user = {"Authorization": f"Bearer {regular_user_token}"}
    assert call(url, headers=tenant_user, **kwargs).status_code in (401, 403)
    staff = {"Authorization": f"Bearer {staff_token}"}
    assert call(url, headers=staff, **kwargs).status_code == 403
    assert gw.sent == [] and _offers(db_session, tenant) == []


def test_the_tenants_own_admin_token_cannot_create_its_own_offer(
    pg_client, db_session, gw, regular_user_token
):
    tenant = _tenant(db_session, "USD")
    resp = pg_client.post(
        f"{SUBS}/{tenant.id}/enterprise-offer",
        json={"members": 5, "billing_cycle": "monthly", "reason": "five seats"},
        headers={"Authorization": f"Bearer {regular_user_token}"},
    )
    assert resp.status_code in (401, 403)
    _capture("offer_create_403_tenant_token", None, resp)
    assert gw.sent == [] and _offers(db_session, tenant) == []


def test_offer_routes_declare_the_admin_rate_limit_and_super_admin_dependency():
    from app.api.deps import get_current_super_admin

    seen = 0
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path.endswith("/{tenant_id}/enterprise-offer"):
            deps = [d.call for d in route.dependant.dependencies]
            assert platform_admin_rate_limit in deps and get_current_super_admin in deps
            seen += 1
    assert seen == 2


@pytest.mark.parametrize("verb", ["post", "get"])
def test_offer_unknown_tenant_is_404(pg_client, gw, auth, verb):
    url = f"{SUBS}/{uuid4()}/enterprise-offer"
    if verb == "post":
        resp = pg_client.post(
            url,
            json={"members": 5, "billing_cycle": "monthly", "reason": "five seats"},
            headers=auth,
        )
        assert resp.json()["detail"]["code"] == "tenant_not_found"
    else:
        resp = pg_client.get(url, headers=auth)
    assert resp.status_code == 404
    assert gw.sent == []


@pytest.mark.parametrize(
    "body",
    [
        {"members": 0, "billing_cycle": "monthly", "reason": "five seats"},
        {"members": -3, "billing_cycle": "monthly", "reason": "five seats"},
        {"members": 5, "billing_cycle": "weekly", "reason": "five seats"},
        {"members": 5, "billing_cycle": "monthly", "reason": "ab"},
        {"members": 5, "billing_cycle": "monthly", "reason": "   "},
        {"members": 5, "billing_cycle": "monthly", "reason": "x" * 501},
        {"members": 5, "billing_cycle": "monthly"},
        {"billing_cycle": "monthly", "reason": "five seats"},
    ],
)
def test_offer_validation_422_and_no_provider_call(pg_client, db_session, gw, auth, body):
    tenant = _tenant(db_session, "USD")
    resp = pg_client.post(f"{SUBS}/{tenant.id}/enterprise-offer", json=body, headers=auth)
    assert resp.status_code == 422, resp.text
    assert gw.sent == [] and _offers(db_session, tenant) == []


def test_offer_members_boundary_ngn_annual(pg_client, db_session, gw, auth):
    """NGN annual: 666 members is 1_998_000_000 kobo (accepted); 667 is 2_001_000_000 (422)."""
    tenant = _tenant(db_session, "NGN")
    ok_body, ok = _make_offer(pg_client, auth, tenant, members=666, cycle="annual")
    assert ok.status_code == 200, ok.text
    assert ok.json()["amount"] == 1_998_000_000
    gw.sent.clear()
    body, too_big = _make_offer(pg_client, auth, tenant, members=667, cycle="annual")
    assert too_big.status_code == 422
    _capture("offer_create_422_members_too_large", body, too_big)
    assert too_big.json()["detail"]["code"] == "members_too_large"
    assert gw.sent == []  # refused before any provider call
    open_offers = [o for o in _offers(db_session, tenant) if o.status == "open"]
    assert len(open_offers) == 1 and open_offers[0].members == 666  # the old offer survives


def test_offer_members_boundary_exactly_two_billion_is_accepted(pg_client, db_session, gw, auth):
    """USD monthly: 300 cents x 6_666_666 = 1_999_999_800 (ok); 6_666_667 = 2_000_000_100 (no)."""
    tenant = _tenant(db_session, "USD")
    assert _make_offer(pg_client, auth, tenant, members=6_666_666)[1].status_code == 200
    resp = _make_offer(pg_client, auth, tenant, members=6_666_667)[1]
    assert resp.status_code == 422 and resp.json()["detail"]["code"] == "members_too_large"
    assert enterprise.MAX_AMOUNT_MINOR == 2_000_000_000
    assert _offers(db_session, tenant)[0].amount_minor == 1_999_999_800  # BigInteger column


def test_offer_503_when_no_provider_is_configured(pg_client, db_session, gw, auth, monkeypatch):
    monkeypatch.setattr(settings, "BILLING_PROVIDER_USD", None)
    tenant = _tenant(db_session, "USD")
    body, resp = _make_offer(pg_client, auth, tenant)
    assert resp.status_code == 503
    _capture("offer_create_503_checkout_unavailable", body, resp)
    assert resp.json()["detail"]["code"] == "checkout_unavailable"
    assert gw.sent == [] and _offers(db_session, tenant) == []


def test_offer_503_when_the_configured_provider_cannot_take_the_currency(
    pg_client, db_session, gw, auth, monkeypatch
):
    monkeypatch.setattr(settings, "BILLING_PROVIDER_USD", "paystack")
    tenant = _tenant(db_session, "USD")
    resp = _make_offer(pg_client, auth, tenant)[1]
    assert resp.status_code == 503 and resp.json()["detail"]["code"] == "checkout_unavailable"
    assert gw.sent == [] and _offers(db_session, tenant) == []


@pytest.mark.parametrize("currency", ["USD", "NGN"])
@pytest.mark.parametrize("status", [500, 400])
def test_offer_provider_failure_is_502_and_nothing_is_stored(
    pg_client, db_session, gw, auth, currency, status
):
    gw.fail_plan_with = status
    tenant = _tenant(db_session, currency)
    # an existing open offer must survive a failed replacement
    gw.fail_plan_with = None
    _, first = _make_offer(pg_client, auth, tenant, members=3)
    gw.fail_plan_with = status
    resp = _make_offer(pg_client, auth, tenant, members=9)[1]
    assert resp.status_code == 502
    assert resp.json()["detail"] == {"code": "provider_error", "message": "Payment provider error"}
    assert "boom" not in resp.text
    rows = _offers(db_session, tenant)
    assert len(rows) == 1 and rows[0].status == "open" and rows[0].members == 3


def test_offer_commit_failure_after_the_plan_exists_is_500_ids_only_nothing_stored(
    pg_client, db_session, gw, auth, monkeypatch, savepoint_rollback
):
    tenant = _tenant(db_session, "USD")
    savepoint_rollback()

    def boom(self, **kwargs):
        raise RuntimeError("audit store down: owner@example.com")

    monkeypatch.setattr(EnhancedAuditService, "log_action", boom)
    messages, sink = _errors()
    try:
        resp = _make_offer(pg_client, auth, tenant)[1]
    finally:
        logger.remove(sink)
    assert resp.status_code == 500
    assert resp.json()["detail"]["code"] == "offer_not_recorded"
    assert _offers(db_session, tenant) == []
    log = "\n".join(messages)
    assert str(tenant.id) in log and "321" in log  # the orphaned provider plan, by id
    assert "owner@example.com" not in log and "@" not in resp.text
    assert gw.plans("flutterwave")  # the plan was created


def test_offer_tenant_currency_changed_during_the_provider_call_is_409(
    pg_client, db_session, gw, auth, monkeypatch
):
    tenant = _tenant(db_session, "USD")
    real = FlutterwaveProvider.create_plan

    async def flip(self, name, amount_minor, interval, currency="USD"):
        plan = await real(self, name, amount_minor, interval, currency)
        row = db_session.get(Tenant, tenant.id)
        row.billing_currency = "NGN"
        db_session.commit()
        return plan

    monkeypatch.setattr(_FwDouble, "create_plan", flip)
    resp = _make_offer(pg_client, auth, tenant)[1]
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "subscription_changed"
    assert _offers(db_session, tenant) == []


def test_get_offer_returns_the_open_offer(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    _, created = _make_offer(pg_client, auth, tenant)
    resp = pg_client.get(f"{SUBS}/{tenant.id}/enterprise-offer", headers=auth)
    assert resp.status_code == 200
    _capture("offer_get_200", None, resp)
    assert resp.json() == created.json()


def test_get_offer_404_when_none(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    resp = pg_client.get(f"{SUBS}/{tenant.id}/enterprise-offer", headers=auth)
    assert resp.status_code == 404
    _capture("offer_get_404", None, resp)
    assert resp.json()["detail"]["code"] == "offer_not_found"


@pytest.mark.parametrize("state", ["expired", "paid", "void"])
def test_get_offer_404_when_not_open(pg_client, db_session, gw, auth, state):
    tenant = _tenant(db_session, "USD")
    _make_offer(pg_client, auth, tenant)
    offer = _offers(db_session, tenant)[0]
    if state == "expired":
        offer.created_at = datetime.now(UTC) - timedelta(
            days=enterprise.ENTERPRISE_OFFER_TTL_DAYS + 1
        )
    else:
        offer.status = state
    db_session.commit()
    assert pg_client.get(f"{SUBS}/{tenant.id}/enterprise-offer", headers=auth).status_code == 404


def test_offer_ttl_is_fourteen_days_and_the_last_second_is_open():
    assert enterprise.ENTERPRISE_OFFER_TTL_DAYS == 14
    created = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)
    offer = EnterpriseOffer(status="open", created_at=created)
    edge = created + timedelta(days=14)
    assert enterprise.offer_is_open_at(offer, edge)
    assert not enterprise.offer_is_open_at(offer, edge + timedelta(seconds=1))
    assert not enterprise.offer_is_open_at(EnterpriseOffer(status="paid", created_at=created), edge)
    assert not enterprise.offer_is_open_at(EnterpriseOffer(status="void", created_at=created), edge)


# ---- my-subscription ---------------------------------------------------------------------


def test_my_subscription_enterprise_offer_null_without_an_offer(pg_client, db_session):
    tenant = _tenant(db_session, "USD")
    _login(tenant)
    resp = pg_client.get(MY_SUB)
    assert resp.status_code == 200, resp.text
    assert resp.json()["enterprise_offer"] is None


def test_my_subscription_shows_the_open_offer_without_provider_or_status(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "USD")
    _, created = _make_offer(pg_client, auth, tenant, members=25, cycle="annual")
    _login(tenant)
    resp = pg_client.get(MY_SUB)
    assert resp.status_code == 200, resp.text
    _capture("my_subscription_with_offer", None, resp)
    offer = resp.json()["enterprise_offer"]
    assert offer == {
        "offer_id": created.json()["offer_id"],
        "currency": "USD",
        "members": 25,
        "billing_cycle": "annual",
        "amount": 75_000,
        "amount_display": "$750",
    }


def test_my_subscription_other_fields_are_unchanged_by_an_offer(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    _login(tenant)
    before = pg_client.get(MY_SUB).json()
    _make_offer(pg_client, auth, tenant)
    after = pg_client.get(MY_SUB).json()
    before.pop("enterprise_offer")
    after.pop("enterprise_offer")
    assert before == after


def test_my_subscription_hides_an_expired_offer(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    _make_offer(pg_client, auth, tenant)
    offer = _offers(db_session, tenant)[0]
    offer.created_at = datetime.now(UTC) - timedelta(days=15)
    db_session.commit()
    _login(tenant)
    assert pg_client.get(MY_SUB).json()["enterprise_offer"] is None


def test_my_subscription_never_shows_another_tenants_offer(pg_client, db_session, gw, auth):
    a, b = _tenant(db_session, "USD"), _tenant(db_session, "USD")
    _make_offer(pg_client, auth, a)
    _login(b)
    assert pg_client.get(MY_SUB).json()["enterprise_offer"] is None
