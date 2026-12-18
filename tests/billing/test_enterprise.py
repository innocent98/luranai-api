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
from fastapi.routing import iter_route_contexts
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
        # Paystack subscription doubles (get_subscription / cancel)
        self.ps_plan_counter = 0
        self.ps_subs: dict[str, dict] = {}
        self.ps_cancelled: list[tuple[str, str | None]] = []
        self.ps_get_calls: list[str] = []
        self.ps_cancel_error: Exception | None = None
        self.ps_get_error: Exception | None = None

    def _record(self, name: str, request: httpx.Request) -> dict:
        body = json.loads(request.content) if request.content else {}
        self.sent.append((name, request.url.path, body))
        return body

    def paystack_handler(self, request: httpx.Request) -> httpx.Response:
        body = self._record("paystack", request)
        if request.url.path == "/plan":
            if self.fail_plan_with:
                return httpx.Response(self.fail_plan_with, json={"message": "boom"})
            self.ps_plan_counter += 1
            code = f"PLN_ent_{self.ps_plan_counter}"
            return httpx.Response(200, json={"status": True, "data": {"plan_code": code}})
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


class _PsDouble(PaystackProvider):
    """Real plan creation / checkout over the mock transport; subscription calls are doubles."""

    def __init__(self, db, gateway: Gateway):
        super().__init__(db, transport=httpx.MockTransport(gateway.paystack_handler))
        self.gw = gateway

    async def get_subscription(self, subscription_id):
        self.gw.ps_get_calls.append(subscription_id)
        if self.gw.ps_get_error:
            raise self.gw.ps_get_error
        return dict(
            self.gw.ps_subs.get(
                subscription_id,
                {
                    "status": "active",
                    "email_token": "tok_placeholder",
                    "customer": {"customer_code": "CUS_old"},
                    "plan": {"plan_code": "PLN_old"},
                },
            )
        )

    async def cancel(self, subscription_id, *, email_token=None):
        if self.gw.ps_cancel_error:
            raise self.gw.ps_cancel_error
        self.gw.ps_cancelled.append((subscription_id, email_token))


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
        return _PsDouble(db, gateway)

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
    body = {"members": 5, "billing_cycle": "monthly", "reason": "five seats"}
    resp = pg_client.post(
        f"{SUBS}/{tenant.id}/enterprise-offer",
        json=body,
        headers={"Authorization": f"Bearer {regular_user_token}"},
    )
    assert resp.status_code in (401, 403)
    _capture("offer_create_403_tenant_token", body, resp)
    assert gw.sent == [] and _offers(db_session, tenant) == []


def test_offer_routes_declare_the_admin_rate_limit_and_super_admin_dependency():
    from app.api.deps import get_current_super_admin

    seen = 0
    # FastAPI >= 0.16x keeps included routers as one node in app.routes; iter_route_contexts
    # walks the effective (flattened) routes, with include-level dependencies applied.
    for route in iter_route_contexts(app.routes):
        if getattr(route, "dependant", None) is not None and route.path.endswith(
            "/{tenant_id}/enterprise-offer"
        ):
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


# ---- checkout: tier="enterprise" ---------------------------------------------------------


def _offer_for(client, auth, tenant, **kw):
    body, resp = _make_offer(client, auth, tenant, **kw)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _init(client, tier="enterprise", cycle="monthly", **extra):
    body = {"tier": tier, "billing_cycle": cycle, **extra}
    return body, client.post(INIT, json=body)


def _rows(db, tenant) -> list[PaymentTransaction]:
    db.expire_all()
    return list(
        db.execute(
            select(PaymentTransaction).where(PaymentTransaction.tenant_id == tenant.id)
        ).scalars()
    )


def test_enterprise_without_an_offer_is_400(pg_client, db_session, gw):
    tenant = _tenant(db_session, "USD")
    _login(tenant)
    body, resp = _init(pg_client)
    assert resp.status_code == 400
    _capture("initialize_enterprise_400_no_offer", body, resp)
    assert "offer" in resp.json()["detail"].lower()
    assert gw.sent == [] and _rows(db_session, tenant) == []


@pytest.mark.parametrize("state", ["expired", "paid", "void"])
def test_enterprise_with_an_unusable_offer_is_400(pg_client, db_session, gw, auth, state):
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    offer = _offers(db_session, tenant)[0]
    if state == "expired":
        offer.created_at = datetime.now(UTC) - timedelta(days=15)
    else:
        offer.status = state
    db_session.commit()
    gw.sent.clear()
    _login(tenant)
    resp = _init(pg_client)[1]
    assert resp.status_code == 400
    assert gw.sent == [] and _rows(db_session, tenant) == []


def test_enterprise_usd_checkout_charges_the_offers_custom_plan(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    offer = _offer_for(pg_client, auth, tenant, members=25, cycle="annual")
    gw.sent.clear()
    _login(tenant, email="owner@example.com")
    body, resp = _init(pg_client, cycle="annual")
    assert resp.status_code == 200, resp.text
    _capture("initialize_enterprise_200_usd", body, resp)
    data = resp.json()
    assert set(data) == {
        "authorization_url",
        "access_code",
        "reference",
        "amount",
        "currency",
        "provider",
    }
    assert (data["amount"], data["currency"], data["provider"]) == (75_000, "USD", "flutterwave")
    assert data["access_code"] is None and data["reference"].startswith("luran_usd_")
    (sent,) = gw.initializations("flutterwave")
    assert sent["payment_plan"] == "321"  # the offer's plan, not a tier plan
    assert sent["amount"] == "750.00" and sent["currency"] == "USD"
    assert sent["tx_ref"] == data["reference"] and sent["meta"]["tier"] == "enterprise"
    (row,) = _rows(db_session, tenant)
    assert (row.tier, row.billing_cycle, row.status) == ("enterprise", "annual", "pending")
    assert (row.amount, row.currency, row.provider) == (75_000, "USD", "flutterwave")
    assert row.billing_meta == {"offer_id": offer["offer_id"], "provider_plan_id": "321"}
    assert row.paystack_data == row.billing_meta  # non-PII rollback mirror (old code reads it)
    assert row.customer_email == "owner@example.com"


def test_enterprise_ngn_checkout_charges_the_offers_custom_plan_on_paystack(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "NGN")
    offer = _offer_for(pg_client, auth, tenant, members=25, cycle="monthly")
    gw.sent.clear()
    _login(tenant)
    body, resp = _init(pg_client)
    assert resp.status_code == 200, resp.text
    _capture("initialize_enterprise_200_ngn", body, resp)
    data = resp.json()
    assert (data["amount"], data["currency"], data["provider"]) == (7_500_000, "NGN", "paystack")
    assert data["access_code"] == "AC_placeholder" and data["reference"].startswith("luran_ent_")
    (sent,) = gw.initializations("paystack")
    assert sent["plan"] == "PLN_ent_1" and sent["amount"] == 7_500_000
    assert sent["reference"] == data["reference"] and sent["email"] == "owner@example.com"
    (row,) = _rows(db_session, tenant)
    assert (row.tier, row.amount, row.currency, row.provider) == (
        "enterprise",
        7_500_000,
        "NGN",
        "paystack",
    )
    assert row.billing_meta == {"offer_id": offer["offer_id"], "provider_plan_id": "PLN_ent_1"}


@pytest.mark.parametrize(
    ("currency", "country", "provider"),
    [("USD", "NG", "flutterwave"), ("NGN", "US", "paystack"), ("NGN", None, "paystack")],
)
def test_enterprise_currency_and_provider_come_from_the_offer_not_the_country(
    pg_client, db_session, gw, auth, currency, country, provider
):
    tenant = _tenant(db_session, currency)
    _offer_for(pg_client, auth, tenant)
    _login(tenant)
    extra = {"checkout_country": country} if country else {}
    resp = _init(pg_client, **extra)[1]
    assert resp.status_code == 200, resp.text
    assert (resp.json()["currency"], resp.json()["provider"]) == (currency, provider)


def test_enterprise_checkout_billing_cycle_must_match_the_offer(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant, cycle="annual")
    gw.sent.clear()
    _login(tenant)
    resp = _init(pg_client, cycle="monthly")[1]
    assert resp.status_code == 400
    assert gw.sent == [] and _rows(db_session, tenant) == []


@pytest.mark.parametrize("config", ["unset", "wrong_provider"])
def test_enterprise_checkout_503_when_provider_config_changed_since_the_offer(
    pg_client, db_session, gw, auth, monkeypatch, config
):
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    gw.sent.clear()
    monkeypatch.setattr(settings, "BILLING_PROVIDER_USD", None if config == "unset" else "paystack")
    _login(tenant)
    body, resp = _init(pg_client)
    assert resp.status_code == 503
    _capture(f"initialize_enterprise_503_{config}", body, resp)
    assert resp.json()["detail"]["code"] == "checkout_unavailable"
    assert gw.sent == [] and _rows(db_session, tenant) == []


def test_enterprise_checkout_refused_when_the_tenant_currency_changed_after_the_offer(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    gw.sent.clear()
    row = db_session.get(Tenant, tenant.id)
    row.billing_currency = "NGN"
    db_session.commit()
    _login(tenant)
    resp = _init(pg_client)[1]
    assert resp.status_code == 400
    assert gw.sent == [] and _rows(db_session, tenant) == []


def test_an_offer_of_tenant_a_is_unusable_by_tenant_b(pg_client, db_session, gw, auth):
    a, b = _tenant(db_session, "USD"), _tenant(db_session, "USD")
    offer_a = _offer_for(pg_client, auth, a)
    gw.sent.clear()
    _login(b)
    resp = _init(pg_client)[1]
    assert resp.status_code == 400
    assert gw.sent == [] and _rows(db_session, b) == []
    # and b cannot reach a's offer through any request field
    resp = pg_client.post(
        INIT,
        json={
            "tier": "enterprise",
            "billing_cycle": "monthly",
            "offer_id": offer_a["offer_id"],
            "amount": 1,
        },
    )
    assert resp.status_code == 400
    assert [o.status for o in _offers(db_session, a)] == ["open"]


def test_an_enterprise_tenant_can_buy_a_new_offer(pg_client, db_session, gw, auth):
    now = datetime.now(UTC)
    tenant = _tenant(
        db_session,
        "USD",
        subscription_tier="enterprise",
        subscription_status="active",
        billing_cycle="monthly",
        billing_provider="flutterwave",
        provider_subscription_id="4242",
        subscription_starts_at=now - timedelta(days=5),
        subscription_ends_at=now + timedelta(days=28),
    )
    _offer_for(pg_client, auth, tenant, members=40)
    _login(tenant)
    resp = _init(pg_client)[1]
    assert resp.status_code == 200, resp.text
    assert resp.json()["amount"] == 12_000


def test_enterprise_checkout_carries_no_upgrade_credit(pg_client, db_session, gw, auth):
    now = datetime.now(UTC)
    tenant = _tenant(
        db_session,
        "USD",
        subscription_tier="growth",
        subscription_status="active",
        billing_cycle="monthly",
        billing_provider="flutterwave",
        provider_subscription_id="4242",
        subscription_starts_at=now - timedelta(days=2),
        subscription_ends_at=now + timedelta(days=31),
    )
    _offer_for(pg_client, auth, tenant, members=25)
    _login(tenant)
    resp = _init(pg_client)[1]
    assert resp.status_code == 200, resp.text
    assert resp.json()["amount"] == 7_500  # the full offer, no credit
    (row,) = _rows(db_session, tenant)
    assert set(row.billing_meta) == {"offer_id", "provider_plan_id"}


def test_paid_tiers_are_unchanged_by_an_open_offer(pg_client, db_session, gw, auth, monkeypatch):
    monkeypatch.setattr(settings, "FLUTTERWAVE_PLAN_LITE_MONTHLY", "111")
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    _login(tenant)
    resp = _init(pg_client, tier="lite")[1]
    assert resp.status_code == 200, resp.text
    assert resp.json()["amount"] == 1_500
    (row,) = _rows(db_session, tenant)
    assert row.tier == "lite" and row.billing_meta is None


def test_unknown_tiers_are_still_refused(pg_client, db_session, gw):
    tenant = _tenant(db_session, "USD")
    _login(tenant)
    assert _init(pg_client, tier="platinum")[1].status_code == 400
    assert _init(pg_client, tier="trial")[1].status_code == 400


# ---- settlement: Flutterwave (redirect verify and webhook) -------------------------------

EMAIL = "owner@example.com"


def _checkout(client, db, tenant, cycle="monthly"):
    """Run a real enterprise /upgrade/initialize and return its pending row."""
    _login(tenant, email=EMAIL)
    body, resp = _init(client, cycle=cycle)
    assert resp.status_code == 200, resp.text
    return next(r for r in _rows(db, tenant) if r.reference == resp.json()["reference"])


def _charge(tx, **over):
    base = {
        "provider": "flutterwave",
        "transaction_id": "7001",
        "reference": tx.reference,
        "status": "success",
        "amount": tx.amount,
        "currency": tx.currency,
        "customer_email": EMAIL,
        "card_country": "US",
        "paid_at": datetime.now(UTC),
        "raw": {},
    }
    base.update(over)
    return VerifiedCharge(**base)


def _verify(client, tx, transaction_id="7001"):
    body = {"reference": tx.reference, "transaction_id": transaction_id}
    return body, client.post(VERIFY, json=body)


def _history(db, tenant, action="upgrade"):
    db.expire_all()
    return list(
        db.execute(
            select(SubscriptionHistory).where(
                SubscriptionHistory.tenant_id == tenant.id, SubscriptionHistory.action == action
            )
        ).scalars()
    )


MISMATCH_DETAIL = {
    "code": "payment_mismatch",
    "message": (
        "This payment does not match the checkout. You have not been upgraded; "
        "contact support if you were charged."
    ),
}


def test_flutterwave_verify_settles_the_offer_and_sets_the_tier(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    offer = _offer_for(pg_client, auth, tenant, members=25, cycle="annual")
    tx = _checkout(pg_client, db_session, tenant, "annual")
    gw.charge = _charge(tx)
    body, first = _verify(pg_client, tx)
    assert first.status_code == 200, first.text
    _capture("verify_enterprise_200_settled", body, first)
    assert first.json()["status"] == "success"
    assert (first.json()["tier"], first.json()["amount"]) == ("enterprise", 75_000)

    row = _fresh(db_session, tenant)
    assert (row.subscription_tier, row.subscription_status) == ("enterprise", "active")
    assert (row.billing_cycle, row.billing_provider) == ("annual", "flutterwave")
    assert row.provider_subscription_id == "9001"
    (stored,) = _offers(db_session, tenant)
    assert (stored.status, stored.paid_reference) == ("paid", tx.reference)
    assert str(stored.id) == offer["offer_id"]
    assert _history(db_session, tenant)[0].event_metadata["amount"] == 75_000
    # the new subscription is looked up by the OFFER's plan, never a tier plan
    assert gw.find_calls == [(EMAIL, "321")]

    # a replayed verify does not settle again
    again = _verify(pg_client, tx)[1]
    assert again.status_code == 200 and again.json()["status"] == "success"
    assert len(_history(db_session, tenant)) == 1
    assert gw.verified == ["7001"]


def test_flutterwave_settlement_swaps_out_the_old_subscription(pg_client, db_session, gw, auth):
    now = datetime.now(UTC)
    tenant = _tenant(
        db_session,
        "USD",
        subscription_tier="growth",
        subscription_status="active",
        billing_cycle="monthly",
        billing_provider="flutterwave",
        provider_subscription_id="4242",
        subscription_starts_at=now - timedelta(days=2),
        subscription_ends_at=now + timedelta(days=31),
    )
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    gw.charge = _charge(tx)
    assert _verify(pg_client, tx)[1].status_code == 200
    assert gw.cancelled == ["4242"]
    assert _fresh(db_session, tenant).provider_subscription_id == "9001"


def _refused(client, db, tenant, tx, offer_status="open"):
    _, resp = _verify(client, tx)
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == MISMATCH_DETAIL
    fresh = _fresh(db, tenant)
    assert fresh.subscription_tier == "trial"
    row = db.get(PaymentTransaction, tx.id)
    assert row.status == "failed" and row.error_message
    assert _history(db, tenant) == []
    assert all(o.status != "paid" for o in _offers(db, tenant))
    return resp


def test_flutterwave_expired_offer_at_payment_time_is_refused_and_cancels_the_new_sub(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    offer = _offers(db_session, tenant)[0]
    offer.created_at = datetime.now(UTC) - timedelta(days=15)
    db_session.commit()
    gw.charge = _charge(tx, paid_at=datetime.now(UTC))
    messages, sink = _errors()
    try:
        resp = _refused(pg_client, db_session, tenant, tx)
    finally:
        logger.remove(sink)
    _capture("verify_enterprise_409_payment_mismatch", {"reference": tx.reference}, resp)
    assert gw.cancelled == ["9001"]  # the NEW subscription, found by the offer's plan
    assert gw.find_calls == [(EMAIL, "321")]
    log = "\n".join(messages)
    assert str(tenant.id) in log and str(tx.id) in log and "7001" in log
    assert EMAIL not in log


def test_flutterwave_expiry_is_judged_when_the_customer_paid_not_when_we_verify(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    offer = _offers(db_session, tenant)[0]
    offer.created_at = datetime.now(UTC) - timedelta(days=15)  # expired now...
    db_session.commit()
    gw.charge = _charge(tx, paid_at=datetime.now(UTC) - timedelta(days=2))  # ...paid on day 13
    assert _verify(pg_client, tx)[1].status_code == 200
    assert _fresh(db_session, tenant).subscription_tier == "enterprise"
    assert _offers(db_session, tenant)[0].status == "paid"


def test_flutterwave_voided_offer_cannot_settle(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant, members=10)
    tx = _checkout(pg_client, db_session, tenant)
    _offer_for(pg_client, auth, tenant, members=11)  # voids the one tx was created for
    gw.charge = _charge(tx)
    _refused(pg_client, db_session, tenant, tx)
    statuses = sorted(o.status for o in _offers(db_session, tenant))
    assert statuses == ["open", "void"]  # the new open offer is untouched


def test_flutterwave_a_paid_offer_can_never_settle_twice(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    first = _checkout(pg_client, db_session, tenant)
    second = _checkout(pg_client, db_session, tenant)  # a second checkout of the same offer
    gw.charge = _charge(first)
    assert _verify(pg_client, first)[1].status_code == 200
    assert _offers(db_session, tenant)[0].paid_reference == first.reference

    gw.charge = _charge(second, transaction_id="7002")
    _, resp = _verify(pg_client, second, "7002")
    assert resp.status_code == 409 and resp.json()["detail"] == MISMATCH_DETAIL
    assert db_session.get(PaymentTransaction, second.id).status == "failed"
    assert len(_history(db_session, tenant)) == 1
    assert _offers(db_session, tenant)[0].paid_reference == first.reference


def test_flutterwave_row_referencing_another_tenants_offer_is_refused(
    pg_client, db_session, gw, auth
):
    a, b = _tenant(db_session, "USD"), _tenant(db_session, "USD")
    _offer_for(pg_client, auth, a)
    tx_a = _checkout(pg_client, db_session, a)
    # a forged pending row of tenant b pointing at a's offer
    forged = PaymentTransaction(
        tenant_id=b.id,
        reference=f"luran_usd_{uuid4().hex[:12]}",
        amount=tx_a.amount,
        currency="USD",
        provider="flutterwave",
        tier="enterprise",
        billing_cycle="monthly",
        status="pending",
        customer_email=EMAIL,
        billing_meta=dict(tx_a.billing_meta),
    )
    db_session.add(forged)
    db_session.commit()
    _login(b, email=EMAIL)
    gw.charge = _charge(forged)
    _, resp = _verify(pg_client, forged)
    assert resp.status_code == 409
    assert _fresh(db_session, b).subscription_tier == "trial"
    assert _offers(db_session, a)[0].status == "open"  # a's offer is untouched


def test_flutterwave_amount_that_differs_from_the_offer_is_refused_even_if_the_row_agrees(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    tx.amount = tx.amount - 1  # a tampered pending row that the charge then "matches"
    db_session.commit()
    gw.charge = _charge(tx)
    _refused(pg_client, db_session, tenant, tx)
    assert _offers(db_session, tenant)[0].status == "open"


@pytest.mark.parametrize("over", [{"amount": 7_499}, {"currency": "NGN"}])
def test_flutterwave_charge_that_differs_from_the_checkout_is_refused(
    pg_client, db_session, gw, auth, over
):
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    gw.charge = _charge(tx, **over)
    _refused(pg_client, db_session, tenant, tx)


def test_flutterwave_declined_attempt_answers_409_but_leaves_the_offer_checkout_payable(
    pg_client, db_session, gw, auth
):
    """Fix wave B / G2: a failed verify closes nothing; a later paid charge can still settle."""
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    gw.charge = _charge(tx, status="failed")
    _, resp = _verify(pg_client, tx)
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == MISMATCH_DETAIL
    assert _fresh(db_session, tenant).subscription_tier == "trial"
    row = db_session.get(PaymentTransaction, tx.id)
    assert (row.status, row.error_message) == ("pending", None)
    assert all(o.status != "paid" for o in _offers(db_session, tenant))


def test_flutterwave_refusal_never_cancels_the_tenants_current_subscription(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(
        db_session,
        "USD",
        subscription_tier="trial",
        billing_provider="flutterwave",
        provider_subscription_id="4242",
    )
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    gw.new_subscription_id = "4242"  # the lookup returns the tenant's own current id
    gw.charge = _charge(tx, amount=1)
    _refused(pg_client, db_session, tenant, tx)
    assert gw.cancelled == []


def test_flutterwave_refusal_never_cancels_a_subscription_another_tenant_holds(
    pg_client, db_session, gw, auth
):
    other = _tenant(db_session, "USD", provider_subscription_id="5151")
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    gw.new_subscription_id = "5151"
    gw.charge = _charge(tx, amount=1)
    _refused(pg_client, db_session, tenant, tx)
    assert gw.cancelled == []
    assert _fresh(db_session, other).provider_subscription_id == "5151"


def _webhook(client, body):
    return client.post(
        "/api/v1/webhooks/flutterwave",
        content=json.dumps(body),
        headers={"verif-hash": "placeholder-webhook-hash"},
    )


def test_flutterwave_webhook_settles_the_first_enterprise_charge_via_the_pending_row_once(
    pg_client, db_session, gw, auth, monkeypatch
):
    from app.utils.http_rate_limiter import webhook_rate_limit

    app.dependency_overrides[webhook_rate_limit] = lambda: None
    monkeypatch.setattr(settings, "FLUTTERWAVE_WEBHOOK_HASH", "placeholder-webhook-hash")
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    gw.charge = _charge(tx)
    event = {"event": "charge.completed", "data": {"id": 7001}}

    first = _webhook(pg_client, event)
    assert first.status_code == 200, first.text
    row = _fresh(db_session, tenant)
    assert row.subscription_tier == "enterprise"
    (offer,) = _offers(db_session, tenant)
    assert (offer.status, offer.paid_reference) == ("paid", tx.reference)
    rows = _rows(db_session, tenant)
    assert [r.status for r in rows] == ["success"]  # settled through the pending row, not a renewal
    assert not any(r.reference.startswith("flw_") for r in rows)

    second = _webhook(pg_client, event)  # duplicate delivery
    assert second.status_code == 200
    assert len(_history(db_session, tenant)) == 1
    assert len(_rows(db_session, tenant)) == 1

    # the redirect verify arriving after the webhook is also a no-op
    assert _verify(pg_client, tx)[1].status_code == 200
    assert len(_history(db_session, tenant)) == 1


def test_flutterwave_webhook_refuses_an_offer_mismatch_without_a_5xx(
    pg_client, db_session, gw, auth, monkeypatch
):
    from app.utils.http_rate_limiter import webhook_rate_limit

    app.dependency_overrides[webhook_rate_limit] = lambda: None
    monkeypatch.setattr(settings, "FLUTTERWAVE_WEBHOOK_HASH", "placeholder-webhook-hash")
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    offer = _offers(db_session, tenant)[0]
    offer.created_at = datetime.now(UTC) - timedelta(days=15)
    db_session.commit()
    gw.charge = _charge(tx)
    resp = _webhook(pg_client, {"event": "charge.completed", "data": {"id": 7001}})
    assert resp.status_code == 200  # a deterministic refusal must not make Flutterwave retry
    assert _fresh(db_session, tenant).subscription_tier == "trial"
    assert db_session.get(PaymentTransaction, tx.id).status == "failed"


# ---- settlement: Paystack charge.success webhook -----------------------------------------


def _paystack_event(tx, **over):
    data = {
        "reference": tx.reference,
        "amount": tx.amount,
        "currency": tx.currency,
        "channel": "card",
        "paid_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "customer": {"email": EMAIL, "customer_code": "CUS_placeholder"},
        "authorization": {"authorization_code": "AUTH_placeholder", "country_code": "NG"},
    }
    data.update(over)
    return data


def _handle(db, data):
    from app.services.webhook_handler_service import WebhookHandlerService

    return WebhookHandlerService(db).handle_event("charge.success", data)


def test_paystack_webhook_settles_the_offer_and_sets_the_tier(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "NGN")
    offer = _offer_for(pg_client, auth, tenant, members=25)
    tx = _checkout(pg_client, db_session, tenant)
    result = _handle(db_session, _paystack_event(tx))
    assert result["status"] == "success"
    row = _fresh(db_session, tenant)
    assert (row.subscription_tier, row.subscription_status) == ("enterprise", "active")
    assert (row.billing_provider, row.billing_currency) == ("paystack", "NGN")
    (stored,) = _offers(db_session, tenant)
    assert (stored.status, stored.paid_reference) == ("paid", tx.reference)
    assert str(stored.id) == offer["offer_id"]
    assert db_session.get(PaymentTransaction, tx.id).status == "success"
    assert len(_history(db_session, tenant)) == 1
    # a replayed delivery does nothing
    assert _handle(db_session, _paystack_event(tx))["status"] == "already_processed"
    assert len(_history(db_session, tenant)) == 1


def _paystack_refused(db, tenant, tx, data):
    messages, sink = _errors()
    try:
        result = _handle(db, data)
    finally:
        logger.remove(sink)
    assert result["status"] == "skipped"  # a 200 for Paystack: no retry storm
    assert _fresh(db, tenant).subscription_tier == "trial"
    row = db.get(PaymentTransaction, tx.id)
    assert row.status == "failed" and row.error_message
    assert _history(db, tenant) == []
    assert all(o.status != "paid" for o in _offers(db, tenant))
    log = "\n".join(messages)
    assert str(tenant.id) in log and str(tx.id) in log
    assert EMAIL not in log
    return log


def test_paystack_webhook_amount_mismatch_with_the_offer_is_refused(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    _paystack_refused(db_session, tenant, tx, _paystack_event(tx, amount=tx.amount - 1))
    assert _offers(db_session, tenant)[0].status == "open"


def test_paystack_webhook_missing_amount_is_refused_for_an_offer_row(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    data = _paystack_event(tx)
    del data["amount"]
    _paystack_refused(db_session, tenant, tx, data)


def test_paystack_webhook_row_that_disagrees_with_its_offer_is_refused(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    tx.amount = tx.amount - 1  # tampered row; the event "matches" it
    db_session.commit()
    _paystack_refused(db_session, tenant, tx, _paystack_event(tx))
    assert _offers(db_session, tenant)[0].status == "open"


def test_paystack_webhook_expiry_is_judged_at_the_payment_time(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    offer = _offers(db_session, tenant)[0]
    offer.created_at = datetime.now(UTC) - timedelta(days=15)
    db_session.commit()
    late = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    _paystack_refused(db_session, tenant, tx, _paystack_event(tx, paid_at=late))


def test_paystack_webhook_paid_before_expiry_still_settles(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    offer = _offers(db_session, tenant)[0]
    offer.created_at = datetime.now(UTC) - timedelta(days=15)
    db_session.commit()
    on_time = (datetime.now(UTC) - timedelta(days=2)).isoformat().replace("+00:00", "Z")
    assert _handle(db_session, _paystack_event(tx, paid_at=on_time))["status"] == "success"
    assert _fresh(db_session, tenant).subscription_tier == "enterprise"


def test_paystack_webhook_voided_offer_cannot_settle(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant, members=10)
    tx = _checkout(pg_client, db_session, tenant)
    _offer_for(pg_client, auth, tenant, members=11)
    _paystack_refused(db_session, tenant, tx, _paystack_event(tx))
    assert sorted(o.status for o in _offers(db_session, tenant)) == ["open", "void"]


def test_paystack_webhook_a_paid_offer_can_never_settle_twice(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant)
    first = _checkout(pg_client, db_session, tenant)
    second = _checkout(pg_client, db_session, tenant)
    assert _handle(db_session, _paystack_event(first))["status"] == "success"
    result = _handle(db_session, _paystack_event(second))
    assert result["status"] == "skipped"
    assert db_session.get(PaymentTransaction, second.id).status == "failed"
    assert _offers(db_session, tenant)[0].paid_reference == first.reference
    assert len(_history(db_session, tenant)) == 1


def test_paystack_webhook_row_referencing_another_tenants_offer_is_refused(
    pg_client, db_session, gw, auth
):
    a, b = _tenant(db_session, "NGN"), _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, a)
    tx_a = _checkout(pg_client, db_session, a)
    forged = PaymentTransaction(
        tenant_id=b.id,
        reference=f"luran_ent_{uuid4().hex[:12]}",
        amount=tx_a.amount,
        currency="NGN",
        provider="paystack",
        tier="enterprise",
        billing_cycle="monthly",
        status="pending",
        billing_meta=dict(tx_a.billing_meta),
    )
    db_session.add(forged)
    db_session.commit()
    result = _handle(db_session, _paystack_event(forged))
    assert result["status"] == "skipped"
    assert _fresh(db_session, b).subscription_tier == "trial"
    assert _offers(db_session, a)[0].status == "open"


def test_paystack_rows_without_an_offer_keep_todays_settlement(pg_client, db_session, gw):
    tenant = _tenant(db_session, "NGN", subscription_status="trialing")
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
    data = _paystack_event(tx)
    del data["amount"]  # today's handler never checked the amount of a non-offer row
    assert _handle(db_session, data)["status"] == "success"
    assert _fresh(db_session, tenant).subscription_tier == "lite"


# ---- fix round 1: provider id guard, shared timestamp parser -----------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_id", ["abc", "12/../x", "", "1 2", "9" * 21, None, True])
async def test_flutterwave_create_plan_validates_the_returned_plan_id(_fw_cfg, bad_id):
    """A returned id that is not digits would later go into a URL or a request body."""
    body = {"data": {"id": bad_id}}
    with pytest.raises(ProviderError):
        await _fw(_recorder(httpx.Response(200, json=body), [])).create_plan(
            "n", 7500, "monthly", "USD"
        )


@pytest.mark.asyncio
async def test_offer_with_an_invalid_flutterwave_plan_id_is_502_and_nothing_stored(
    pg_client, db_session, auth, monkeypatch
):
    def bad(self, request):
        return httpx.Response(200, json={"data": {"id": "../evil"}})

    def get_provider(name, db):
        return FlutterwaveProvider(db, transport=httpx.MockTransport(lambda r: bad(None, r)))

    monkeypatch.setattr(registry, "get_provider", get_provider)
    tenant = _tenant(db_session, "USD")
    resp = _make_offer(pg_client, auth, tenant)[1]
    assert resp.status_code == 502 and resp.json()["detail"]["code"] == "provider_error"
    assert _offers(db_session, tenant) == []


def test_provider_timestamp_parser_is_shared_and_lenient():
    from app.utils.datetime import parse_iso_datetime

    assert parse_iso_datetime("2026-11-08T12:00:00.000Z") == datetime(
        2026, 11, 8, 12, 0, tzinfo=UTC
    )
    assert parse_iso_datetime("2026-11-08T12:00:00").tzinfo is not None
    assert parse_iso_datetime("garbage") is None
    assert parse_iso_datetime(None) is None
    assert parse_iso_datetime("") is None


# ---- fix round 1 (I-3): a paying Enterprise tenant is "live" for the currency override ----


class _CancelFw:
    name = "flutterwave"

    def __init__(self):
        self.cancelled: list[str] = []

    async def get_subscription(self, subscription_id):
        return {"id": subscription_id, "status": "active"}

    async def cancel(self, subscription_id, *, email_token=None):
        self.cancelled.append(subscription_id)


@pytest.fixture
def cancel_fw(monkeypatch):
    fake = _CancelFw()
    monkeypatch.setattr(registry, "get_provider", lambda name, db: fake)
    return fake


def _override(client, auth, tenant, currency="NGN"):
    return client.post(
        f"{SUBS}/{tenant.id}/billing-currency",
        json={"currency": currency, "reason": "Customer moved to Nigeria"},
        headers=auth,
    )


def _paying(db, **kw):
    now = datetime.now(UTC)
    kw.setdefault("subscription_tier", "enterprise")
    kw.setdefault("subscription_status", "active")
    kw.setdefault("billing_cycle", "monthly")
    kw.setdefault("billing_provider", "flutterwave")
    kw.setdefault("provider_subscription_id", "4242")
    kw.setdefault("subscription_starts_at", now - timedelta(days=10))
    kw.setdefault("subscription_ends_at", now + timedelta(days=20))
    return _tenant(db, "USD", **kw)


@pytest.mark.parametrize("status", ["active", "past_due", "expiring"])
def test_override_cancels_a_live_enterprise_subscription_like_a_paid_tier(
    pg_client, db_session, auth, cancel_fw, status
):
    tenant = _paying(db_session, subscription_status=status)
    ends = tenant.subscription_ends_at
    resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200, resp.text
    assert resp.json()["cancelled_subscription"] is True
    assert cancel_fw.cancelled == ["4242"]
    fresh = _fresh(db_session, tenant)
    assert fresh.billing_currency == "NGN" and fresh.provider_subscription_id is None
    assert fresh.subscription_ends_at == ends  # access runs to the paid period's end


def test_override_treats_an_open_ended_active_enterprise_tenant_as_live(
    pg_client, db_session, auth, cancel_fw
):
    tenant = _paying(db_session, subscription_ends_at=None)
    assert _override(pg_client, auth, tenant).json()["cancelled_subscription"] is True
    assert cancel_fw.cancelled == ["4242"]


@pytest.mark.parametrize(
    "over",
    [
        {"subscription_status": "trial_expired"},
        {"subscription_status": "canceled"},
        {"subscription_status": "trialing"},
        {"subscription_ends_at": datetime.now(UTC) - timedelta(days=1)},
    ],
)
def test_override_does_not_cancel_a_lapsed_enterprise_tenant(
    pg_client, db_session, auth, cancel_fw, over
):
    tenant = _paying(db_session, **over)
    resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200, resp.text
    assert resp.json()["cancelled_subscription"] is False
    assert cancel_fw.cancelled == []
    assert _fresh(db_session, tenant).billing_currency == "NGN"


def test_override_for_a_paid_tier_is_unchanged(pg_client, db_session, auth, cancel_fw):
    tenant = _paying(db_session, subscription_tier="professional")
    assert _override(pg_client, auth, tenant).json()["cancelled_subscription"] is True
    assert cancel_fw.cancelled == ["4242"]


def test_the_locked_flag_and_the_soft_lock_rule_are_unchanged_for_enterprise(pg_client, db_session):
    from app.services.billing.currency import has_active_paid_subscription

    tenant = _paying(db_session)
    assert has_active_paid_subscription(tenant, datetime.now(UTC)) is False
    _login(tenant)
    assert pg_client.get(MY_SUB).json()["billing_currency_locked"] is False


# ---- fix round 1 (I-1): refused Paystack enterprise charge and void-offer subscriptions ---

REFUSED_FLAG = "enterprise_charge_refused"
NOT_DISABLED_FLAG = "enterprise_subscription_not_disabled"


def _flags(db, tenant, reason=None):
    from app.db.models.billing_flag import BillingReviewFlag

    db.expire_all()
    query = select(BillingReviewFlag).where(BillingReviewFlag.tenant_id == tenant.id)
    if reason:
        query = query.where(BillingReviewFlag.reason == reason)
    return list(db.execute(query).scalars())


async def _run_deferred(handler):
    await handler.run_deferred()


def _handler(db):
    from app.services.webhook_handler_service import WebhookHandlerService

    return WebhookHandlerService(db)


def test_refused_paystack_enterprise_charge_raises_a_review_flag_with_ids_only(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    _paystack_refused(db_session, tenant, tx, _paystack_event(tx, amount=tx.amount - 1))
    (flag,) = _flags(db_session, tenant, REFUSED_FLAG)
    assert (flag.status, flag.payment_id, flag.card_country) == ("open", tx.id, None)
    # the admin list shows the flag, the payment reference, and never the payer e-mail
    resp = pg_client.get(f"{SUBS}/billing-flags", headers=auth)
    assert resp.status_code == 200, resp.text
    mine = [f for f in resp.json() if f["tenant_id"] == str(tenant.id)]
    assert [f["reason"] for f in mine] == [REFUSED_FLAG]
    assert mine[0]["payment_reference"] == tx.reference
    assert EMAIL not in resp.text and "@" not in json.dumps(mine)


def test_a_second_refusal_for_the_same_tenant_does_not_break_the_webhook(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant)
    first = _checkout(pg_client, db_session, tenant)
    second = _checkout(pg_client, db_session, tenant)
    assert _handle(db_session, _paystack_event(first, amount=1))["status"] == "skipped"
    # the admin resolves it; a later refusal must reopen it (one flag per tenant and reason)
    (flag,) = _flags(db_session, tenant, REFUSED_FLAG)
    flag.status, flag.resolution = "resolved", "refunded by hand"
    db_session.commit()
    assert _handle(db_session, _paystack_event(second, amount=1))["status"] == "skipped"
    (flag,) = _flags(db_session, tenant, REFUSED_FLAG)
    assert flag.status == "open" and flag.payment_id == second.id


def test_a_non_offer_paystack_row_raises_no_flag(pg_client, db_session, gw):
    tenant = _tenant(db_session, "NGN", subscription_status="trialing")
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
    assert _handle(db_session, _paystack_event(tx))["status"] == "success"
    assert _flags(db_session, tenant) == []


def _sub_event(code="SUB_new1", plan="PLN_ent_1", token="tok_placeholder", customer="CUS_ent"):
    return {
        "subscription_code": code,
        "email_token": token,
        "customer": {"customer_code": customer},
        "plan": {"plan_code": plan},
    }


def _success_row(db, tenant, customer="CUS_ent", **kw):
    tx = PaymentTransaction(
        tenant_id=tenant.id,
        reference=f"luran_ent_{uuid4().hex[:12]}",
        amount=7_500_000,
        currency="NGN",
        provider="paystack",
        tier="enterprise",
        billing_cycle="monthly",
        status="success",
        customer_code=customer,
        **kw,
    )
    db.add(tx)
    db.commit()
    return tx


async def test_subscription_create_of_a_void_offers_plan_is_disabled_with_the_events_own_token(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant, members=10)
    _offer_for(pg_client, auth, tenant, members=11)  # voids the first (plan PLN_ent_1)
    row = _success_row(db_session, tenant)
    handler = _handler(db_session)
    result = handler.handle_event("subscription.create", _sub_event())
    assert result["status"] == "skipped"
    await handler.run_deferred()
    assert gw.ps_cancelled == [("SUB_new1", "tok_placeholder")]  # the EVENT's code and token
    assert gw.ps_get_calls == []  # no lookup: the provider-delivered values are used
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, row.id).subscription_code is None  # not attached
    assert _flags(db_session, tenant, NOT_DISABLED_FLAG) == []


@pytest.mark.parametrize("offer_state", ["open", "paid", "expired"])
async def test_subscription_create_of_a_live_offers_plan_is_attached_not_disabled(
    pg_client, db_session, gw, auth, offer_state
):
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant)
    offer = _offers(db_session, tenant)[0]
    if offer_state == "paid":
        offer.status = "paid"
    elif offer_state == "expired":
        offer.created_at = datetime.now(UTC) - timedelta(days=30)  # still "open", unsettled
    db_session.commit()
    row = _success_row(db_session, tenant)
    handler = _handler(db_session)
    assert handler.handle_event("subscription.create", _sub_event())["status"] != "skipped"
    await handler.run_deferred()
    assert gw.ps_cancelled == []
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, row.id).subscription_code == "SUB_new1"


async def test_subscription_create_of_an_unrelated_plan_is_untouched(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant)
    _offer_for(pg_client, auth, tenant, members=3)  # one void, one open
    row = _success_row(db_session, tenant)
    handler = _handler(db_session)
    handler.handle_event("subscription.create", _sub_event(plan="PLN_lite_monthly"))
    await handler.run_deferred()
    assert gw.ps_cancelled == []
    db_session.expire_all()
    assert db_session.get(PaymentTransaction, row.id).subscription_code == "SUB_new1"


@pytest.mark.parametrize("failure", ["provider_error", "no_token"])
async def test_void_offer_disable_failure_is_flagged_logged_and_never_raised(
    pg_client, db_session, gw, auth, failure
):
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant, members=10)
    _offer_for(pg_client, auth, tenant, members=11)
    _success_row(db_session, tenant)
    if failure == "provider_error":
        gw.ps_cancel_error = ProviderError("Payment provider error")
        event = _sub_event()
    else:
        event = _sub_event(token="")
    handler = _handler(db_session)
    messages, sink = _errors()
    try:
        handler.handle_event("subscription.create", event)
        await handler.run_deferred()  # must not raise
    finally:
        logger.remove(sink)
    (flag,) = _flags(db_session, tenant, NOT_DISABLED_FLAG)
    assert flag.status == "open"
    log = "\n".join(messages)
    assert str(tenant.id) in log and "SUB_new1" in log
    assert "tok_placeholder" not in log and EMAIL not in log


def _paystack_signed(client, body: dict):
    import hashlib
    import hmac

    raw = json.dumps(body).encode()
    sig = hmac.new(PLACEHOLDER_KEY.encode(), raw, hashlib.sha512).hexdigest()
    return client.post(
        "/api/v1/webhooks/paystack", content=raw, headers={"x-paystack-signature": sig}
    )


def test_the_paystack_route_runs_the_deferred_disable_and_answers_200(
    pg_client, db_session, gw, auth, monkeypatch
):
    from app.utils.http_rate_limiter import webhook_rate_limit

    app.dependency_overrides[webhook_rate_limit] = lambda: None
    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant, members=10)
    _offer_for(pg_client, auth, tenant, members=11)
    _success_row(db_session, tenant)
    resp = _paystack_signed(pg_client, {"event": "subscription.create", "data": _sub_event()})
    assert resp.status_code == 200
    assert gw.ps_cancelled == [("SUB_new1", "tok_placeholder")]
    # and a failing disable still answers 200 (a retry cannot fix it)
    gw.ps_cancel_error = ProviderError("Payment provider error")
    resp = _paystack_signed(
        pg_client, {"event": "subscription.create", "data": _sub_event(code="SUB_new2")}
    )
    assert resp.status_code == 200
    assert _flags(db_session, tenant, NOT_DISABLED_FLAG)


def test_paystack_settlement_locks_payment_then_tenant_then_offer(pg_client, db_session, gw, auth):
    from sqlalchemy import event as sa_event

    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    locks: list[str] = []

    def spy(conn, cursor, statement, params, context, executemany):
        if "FOR UPDATE" in statement:
            for table in ("payment_transactions", "tenants", "enterprise_offers"):
                if f"FROM {table}" in statement:
                    locks.append(table)

    engine = db_session.get_bind().engine
    sa_event.listen(engine, "before_cursor_execute", spy)
    try:
        assert _handle(db_session, _paystack_event(tx))["status"] == "success"
    finally:
        sa_event.remove(engine, "before_cursor_execute", spy)
    assert locks[:3] == ["payment_transactions", "tenants", "enterprise_offers"], locks


# ---- fix round 1 (I-2): the previous Paystack subscription is cancelled after enterprise ---

PREVIOUS_FLAG = "enterprise_previous_subscription_not_cancelled"


def _old_subscription(db, tenant, code="SUB_old", customer="CUS_old", **kw):
    """The tenant's earlier successful Paystack payment that carries its subscription code."""
    return _success_row(
        db,
        tenant,
        customer=customer,
        subscription_code=code,
        paid_at=datetime.now(UTC) - timedelta(days=10),
        **kw,
    )


def _ngn_buyer(db, **kw):
    now = datetime.now(UTC)
    kw.setdefault("subscription_tier", "professional")
    kw.setdefault("subscription_status", "active")
    kw.setdefault("billing_cycle", "monthly")
    kw.setdefault("billing_provider", "paystack")
    kw.setdefault("subscription_starts_at", now - timedelta(days=10))
    kw.setdefault("subscription_ends_at", None)
    return _tenant(db, "NGN", **kw)


async def _settle_paystack(client, db, auth, tenant, handler=None, tx=None):
    if tx is None:
        _offer_for(client, auth, tenant)
        tx = _checkout(client, db, tenant)
    handler = handler or _handler(db)
    result = handler.handle_event("charge.success", _paystack_event(tx))
    await handler.run_deferred()
    return tx, result


async def test_enterprise_settlement_cancels_the_previous_paystack_subscription_once(
    pg_client, db_session, gw, auth
):
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant)
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    handler = _handler(db_session)
    assert handler.handle_event("charge.success", _paystack_event(tx))["status"] == "success"
    await handler.run_deferred()
    assert gw.ps_get_calls == ["SUB_old"]
    assert gw.ps_cancelled == [("SUB_old", "tok_placeholder")]  # fetched from the provider
    assert _fresh(db_session, tenant).subscription_tier == "enterprise"
    assert _flags(db_session, tenant, PREVIOUS_FLAG) == []

    # a redelivery of the same event is a no-op: no second cancel
    again = _handler(db_session)
    assert (
        again.handle_event("charge.success", _paystack_event(tx))["status"] == "already_processed"
    )
    await again.run_deferred()
    assert gw.ps_cancelled == [("SUB_old", "tok_placeholder")]


async def test_stored_provider_subscription_id_wins_over_payment_rows(
    pg_client, db_session, gw, auth
):
    tenant = _ngn_buyer(db_session, provider_subscription_id="SUB_stored")
    _old_subscription(db_session, tenant)
    _old_subscription(db_session, tenant, code="SUB_stored")  # our row for it names the customer
    await _settle_paystack(pg_client, db_session, auth, tenant)
    assert [c for c, _ in gw.ps_cancelled] == ["SUB_stored"]


async def test_the_just_settled_row_and_its_new_subscription_are_never_the_old_one(
    pg_client, db_session, gw, auth
):
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant)
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    tx.subscription_code = "SUB_new1"  # the new subscription is already attached to the new row
    db_session.commit()
    await _settle_paystack(pg_client, db_session, auth, tenant, tx=tx)
    assert [c for c, _ in gw.ps_cancelled] == ["SUB_old"]  # not the more recent SUB_new1


async def test_a_previous_subscription_that_is_really_the_offers_plan_is_not_cancelled(
    pg_client, db_session, gw, auth
):
    """subscription.create can arrive before charge.success and be attached to the OLD row."""
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant, code="SUB_misattached")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    gw.ps_subs["SUB_misattached"] = {
        "status": "active",
        "email_token": "tok_placeholder",
        "customer": {"customer_code": "CUS_old"},
        "plan": {"plan_code": "PLN_ent_1"},  # the offer's own plan: this is the NEW subscription
    }
    await _settle_paystack(pg_client, db_session, auth, tenant, tx=tx)
    assert gw.ps_cancelled == []
    assert _flags(db_session, tenant, PREVIOUS_FLAG)
    assert _fresh(db_session, tenant).subscription_tier == "enterprise"


async def test_no_previous_subscription_means_no_call_and_no_flag(pg_client, db_session, gw, auth):
    tenant = _ngn_buyer(db_session, subscription_tier="trial", subscription_status="trial_expired")
    await _settle_paystack(pg_client, db_session, auth, tenant)
    assert gw.ps_get_calls == [] and gw.ps_cancelled == []
    assert _flags(db_session, tenant, PREVIOUS_FLAG) == []


async def test_a_code_another_tenant_holds_is_not_cancelled_and_is_flagged(
    pg_client, db_session, gw, auth
):
    other = _ngn_buyer(db_session)
    _old_subscription(db_session, other, code="SUB_shared", customer="CUS_other")
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant, code="SUB_shared", customer="CUS_mine")
    await _settle_paystack(pg_client, db_session, auth, tenant)
    assert gw.ps_cancelled == [] and gw.ps_get_calls == []
    assert _flags(db_session, tenant, PREVIOUS_FLAG)
    assert _fresh(db_session, tenant).subscription_tier == "enterprise"


async def test_a_code_stored_on_another_tenants_row_is_not_cancelled_and_is_flagged(
    pg_client, db_session, gw, auth
):
    _ngn_buyer(db_session, provider_subscription_id="SUB_held")
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant, code="SUB_held")
    await _settle_paystack(pg_client, db_session, auth, tenant)
    assert gw.ps_cancelled == []
    assert _flags(db_session, tenant, PREVIOUS_FLAG)


async def test_an_ambiguous_customer_is_not_cancelled_and_is_flagged(
    pg_client, db_session, gw, auth
):
    other = _ngn_buyer(db_session)
    _success_row(db_session, other, customer="CUS_both")
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant, code="SUB_old", customer="CUS_both")
    await _settle_paystack(pg_client, db_session, auth, tenant)
    assert gw.ps_cancelled == []
    assert _flags(db_session, tenant, PREVIOUS_FLAG)


async def test_a_stale_flutterwave_id_on_the_tenant_is_never_sent_to_paystack(
    pg_client, db_session, gw, auth
):
    """A USD -> NGN switch can leave a numeric Flutterwave id behind; Paystack never sees it."""
    tenant = _ngn_buyer(db_session, provider_subscription_id="4821937")
    _old_subscription(db_session, tenant)
    await _settle_paystack(pg_client, db_session, auth, tenant)
    assert gw.ps_get_calls == ["SUB_old"]  # fell back to the payment-row code
    assert [c for c, _ in gw.ps_cancelled] == ["SUB_old"]
    assert _flags(db_session, tenant, PREVIOUS_FLAG) == []


async def test_a_stale_flutterwave_id_without_a_payment_row_code_is_not_found(
    pg_client, db_session, gw, auth
):
    tenant = _ngn_buyer(db_session, provider_subscription_id="4821937")
    await _settle_paystack(pg_client, db_session, auth, tenant)
    assert gw.ps_get_calls == [] and gw.ps_cancelled == []
    assert _flags(db_session, tenant, PREVIOUS_FLAG) == []


@pytest.mark.parametrize(
    "code",
    ["SUB_", "SUB_old/../x", "sub_old", "SUB_old\nx", "SUB_o ld", "SUB_old?x=1", "PLN_old"],
)
def test_a_malformed_paystack_code_is_ignored_wherever_it_is_stored(db_session, code):
    from app.services.billing.currency import _stored_subscription_code

    tenant = _ngn_buyer(db_session, provider_subscription_id=code)
    _old_subscription(db_session, tenant, code=code)
    assert _stored_subscription_code(db_session, tenant, "paystack") is None
    # the Flutterwave path is unchanged: whatever id we stored is what it cancels
    assert _stored_subscription_code(db_session, tenant, "flutterwave") == code


async def test_a_malformed_code_is_refused_before_any_paystack_call(db_session, gw):
    from app.services.billing.currency import _cancel_at_provider

    tenant = _ngn_buyer(db_session)
    for code in ["4821937", "SUB_x/../y", "SUB_", "SUB_a b"]:
        with pytest.raises(ProviderError):
            await _cancel_at_provider(db_session, "paystack", code, tenant.id, "CUS_old")
    assert gw.ps_get_calls == [] and gw.ps_cancelled == []


async def test_a_payment_row_with_a_bad_code_falls_back_to_an_older_good_one(
    pg_client, db_session, gw, auth
):
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant, code="SUB_old")
    _success_row(db_session, tenant, customer="CUS_old", subscription_code="4821937")
    await _settle_paystack(pg_client, db_session, auth, tenant)
    assert gw.ps_get_calls == ["SUB_old"]


async def test_our_own_row_without_a_customer_code_is_refused_and_flagged(
    pg_client, db_session, gw, auth
):
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant, customer=None)
    await _settle_paystack(pg_client, db_session, auth, tenant)
    assert gw.ps_cancelled == []
    assert _flags(db_session, tenant, PREVIOUS_FLAG)
    assert _fresh(db_session, tenant).subscription_tier == "enterprise"


async def test_a_provider_response_without_a_customer_is_refused_and_flagged(
    pg_client, db_session, gw, auth
):
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant)
    gw.ps_subs["SUB_old"] = {
        "status": "active",
        "email_token": "tok_placeholder",
        "plan": {"plan_code": "PLN_old"},
    }
    await _settle_paystack(pg_client, db_session, auth, tenant)
    assert gw.ps_cancelled == []
    assert _flags(db_session, tenant, PREVIOUS_FLAG)


async def test_a_provider_response_with_a_different_customer_is_refused_and_flagged(
    pg_client, db_session, gw, auth
):
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant)
    gw.ps_subs["SUB_old"] = {
        "status": "active",
        "email_token": "tok_placeholder",
        "customer": {"customer_code": "CUS_somebody_else"},
        "plan": {"plan_code": "PLN_old"},
    }
    await _settle_paystack(pg_client, db_session, auth, tenant)
    assert gw.ps_cancelled == []
    assert _flags(db_session, tenant, PREVIOUS_FLAG)


async def test_a_provider_response_without_a_plan_code_is_refused_when_a_plan_is_forbidden(
    pg_client, db_session, gw, auth
):
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant)
    gw.ps_subs["SUB_old"] = {
        "status": "active",
        "email_token": "tok_placeholder",
        "customer": {"customer_code": "CUS_old"},
    }
    await _settle_paystack(pg_client, db_session, auth, tenant)
    assert gw.ps_cancelled == []
    assert _flags(db_session, tenant, PREVIOUS_FLAG)


async def test_an_upgrade_that_raised_queues_no_cancel_and_writes_the_flag(
    pg_client, db_session, gw, auth, monkeypatch
):
    """The payment is kept for a manual fix: cancelling the old subscription would strand them."""
    from app.services.subscription_service import SubscriptionService

    def boom(self, **kwargs):
        raise RuntimeError("upgrade exploded")

    monkeypatch.setattr(SubscriptionService, "upgrade_subscription", boom)
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant)
    tx, result = await _settle_paystack(pg_client, db_session, auth, tenant)
    assert result["status"] == "success"  # the payment is acknowledged and kept
    assert gw.ps_get_calls == [] and gw.ps_cancelled == []
    (flag,) = _flags(db_session, tenant, PREVIOUS_FLAG)
    assert flag.payment_id == tx.id
    assert _fresh(db_session, tenant).subscription_tier == "professional"  # tier was not moved


@pytest.mark.parametrize("failure", ["cancel", "get_subscription", "no_token"])
async def test_a_failed_previous_cancel_is_flagged_and_the_settlement_stands(
    pg_client, db_session, gw, auth, failure
):
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant)
    if failure == "cancel":
        gw.ps_cancel_error = ProviderError("Payment provider error")
    elif failure == "get_subscription":
        gw.ps_get_error = ProviderError("Payment provider error")
    else:
        gw.ps_subs["SUB_old"] = {
            "status": "active",
            "email_token": "",
            "customer": {"customer_code": "CUS_old"},
            "plan": {"plan_code": "PLN_old"},
        }
    messages, sink = _errors()
    try:
        tx, result = await _settle_paystack(pg_client, db_session, auth, tenant)
    finally:
        logger.remove(sink)
    assert result["status"] == "success"
    fresh = _fresh(db_session, tenant)
    assert fresh.subscription_tier == "enterprise"
    assert _offers(db_session, tenant)[0].status == "paid"
    assert db_session.get(PaymentTransaction, tx.id).status == "success"
    (flag,) = _flags(db_session, tenant, PREVIOUS_FLAG)
    assert flag.payment_id == tx.id
    log = "\n".join(messages)
    assert str(tenant.id) in log and "SUB_old" in log
    assert "tok_placeholder" not in log and EMAIL not in log


async def test_a_non_enterprise_ngn_upgrade_does_not_cancel_anything(pg_client, db_session, gw):
    tenant = _ngn_buyer(db_session, subscription_tier="lite")
    _old_subscription(db_session, tenant)
    tx = PaymentTransaction(
        tenant_id=tenant.id,
        reference=f"luran_sub_{uuid4().hex[:8]}",
        amount=4_000_000,
        currency="NGN",
        provider="paystack",
        tier="professional",
        billing_cycle="monthly",
        status="pending",
    )
    db_session.add(tx)
    db_session.commit()
    handler = _handler(db_session)
    assert handler.handle_event("charge.success", _paystack_event(tx))["status"] == "success"
    await handler.run_deferred()
    assert gw.ps_get_calls == [] and gw.ps_cancelled == []
    assert _flags(db_session, tenant) == []


def test_the_paystack_route_cancels_the_previous_subscription_after_settlement(
    pg_client, db_session, gw, auth
):
    from app.utils.http_rate_limiter import webhook_rate_limit

    app.dependency_overrides[webhook_rate_limit] = lambda: None
    tenant = _ngn_buyer(db_session)
    _old_subscription(db_session, tenant)
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    resp = _paystack_signed(pg_client, {"event": "charge.success", "data": _paystack_event(tx)})
    assert resp.status_code == 200
    assert [c for c, _ in gw.ps_cancelled] == ["SUB_old"]


# ---- fix round 1 (minors 1 and 4) --------------------------------------------------------


def test_flutterwave_offer_already_paid_by_another_reference_cancels_nothing_and_flags(
    pg_client, db_session, gw, auth
):
    """The lookup could return the LEGITIMATELY paid subscription, so fail closed."""
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    first = _checkout(pg_client, db_session, tenant)
    second = _checkout(pg_client, db_session, tenant)
    gw.charge = _charge(first)
    assert _verify(pg_client, first)[1].status_code == 200
    row = db_session.get(Tenant, tenant.id)
    row.provider_subscription_id = None  # e.g. the bind after the first settlement failed
    db_session.commit()
    gw.cancelled.clear()
    gw.find_calls.clear()
    gw.charge = _charge(second, transaction_id="7002")
    messages, sink = _errors()
    try:
        _, resp = _verify(pg_client, second, "7002")
    finally:
        logger.remove(sink)
    assert resp.status_code == 409 and resp.json()["detail"] == MISMATCH_DETAIL
    assert gw.cancelled == [] and gw.find_calls == []  # nothing looked up, nothing cancelled
    (flag,) = _flags(db_session, tenant, REFUSED_FLAG)
    assert flag.payment_id == second.id
    log = "\n".join(messages)
    assert str(tenant.id) in log and str(second.id) in log and "7002" in log
    assert EMAIL not in log


@pytest.mark.parametrize("reason_setup", ["expired", "void"])
def test_flutterwave_other_refusals_still_cancel_the_new_subscription(
    pg_client, db_session, gw, auth, reason_setup
):
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant, members=10)
    tx = _checkout(pg_client, db_session, tenant)
    if reason_setup == "expired":
        offer = _offers(db_session, tenant)[0]
        offer.created_at = datetime.now(UTC) - timedelta(days=15)
        db_session.commit()
    else:
        _offer_for(pg_client, auth, tenant, members=11)
    gw.charge = _charge(tx)
    _verify(pg_client, tx)
    assert gw.cancelled == ["9001"]


def test_verify_reports_a_refused_paystack_offer_row_as_failed_not_live_success(
    pg_client, db_session, gw, auth, monkeypatch
):
    from app.services.paystack_service import PaystackService

    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    _paystack_refused(db_session, tenant, tx, _paystack_event(tx, amount=tx.amount - 1))

    async def live_success(self, reference):
        return {
            "status": "success",
            "reference": reference,
            "amount": tx.amount - 1,
            "currency": "NGN",
            "paid_at": "2026-11-09T10:00:00.000Z",
            "channel": "card",
            "customer_email": EMAIL,
        }

    monkeypatch.setattr(PaystackService, "verify_transaction", live_success)
    _login(tenant)
    body = {"reference": tx.reference}
    resp = pg_client.post(VERIFY, json=body)
    assert resp.status_code == 409
    assert resp.json()["detail"] == MISMATCH_DETAIL
    _capture("verify_enterprise_paystack_refused_409", body, resp)


def test_verify_still_shows_paystack_live_status_for_other_rows(
    pg_client, db_session, gw, auth, monkeypatch
):
    from app.services.paystack_service import PaystackService

    tenant = _tenant(db_session, "NGN")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)  # pending offer row: unchanged behaviour

    async def live(self, reference):
        return {
            "status": "success",
            "reference": reference,
            "amount": tx.amount,
            "currency": "NGN",
            "paid_at": "2026-11-09T10:00:00.000Z",
            "channel": "card",
            "customer_email": EMAIL,
        }

    monkeypatch.setattr(PaystackService, "verify_transaction", live)
    _login(tenant)
    resp = pg_client.post(VERIFY, json={"reference": tx.reference})
    assert resp.status_code == 200 and resp.json()["status"] == "success"


def test_my_subscription_after_settlement_is_enterprise_with_no_open_offer(
    pg_client, db_session, gw, auth
):
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    gw.charge = _charge(tx)
    assert _verify(pg_client, tx)[1].status_code == 200
    body = pg_client.get(MY_SUB).json()
    assert body["subscription_tier"] == "enterprise" and body["enterprise_offer"] is None


# ---- fix wave B / G7: a currency override voids the open offer and cannot be undone ---------


def test_override_voids_the_open_offer_and_records_its_id(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    created = _offer_for(pg_client, auth, tenant)
    resp = _override(pg_client, auth, tenant)
    assert resp.status_code == 200, resp.text
    assert [o.status for o in _offers(db_session, tenant)] == ["void"]

    _login(tenant)
    assert pg_client.get(MY_SUB).json()["enterprise_offer"] is None
    got = pg_client.get(f"{SUBS}/{tenant.id}/enterprise-offer", headers=auth)
    assert got.status_code == 404

    history = _history(db_session, tenant, "currency_override")
    assert len(history) == 1
    assert history[0].event_metadata["voided_offer_ids"] == [created["offer_id"]]
    audit = db_session.execute(
        select(AuditLog).where(
            AuditLog.resource_id == tenant.id, AuditLog.action == "billing_currency_override"
        )
    ).scalar_one()
    assert audit.changes["metadata"]["voided_offer_ids"] == [created["offer_id"]]


def test_override_without_an_offer_records_no_voided_ids(pg_client, db_session, gw, auth):
    tenant = _tenant(db_session, "USD")
    assert _override(pg_client, auth, tenant).status_code == 200
    meta = _history(db_session, tenant, "currency_override")[0].event_metadata
    assert "voided_offer_ids" not in meta


def test_pending_enterprise_checkout_from_before_an_override_is_refused(
    pg_client, db_session, gw, auth
):
    """The checkout was started in USD; the admin then moves the tenant to NGN: paying it must
    neither settle nor silently undo the override (and the offer is void by then)."""
    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    assert _override(pg_client, auth, tenant).status_code == 200
    gw.charge = _charge(tx)
    _refused(pg_client, db_session, tenant, tx)
    assert _fresh(db_session, tenant).billing_currency == "NGN"


def test_enterprise_settlement_refuses_when_the_tenant_currency_no_longer_matches_the_offer(
    pg_client, db_session, gw, auth
):
    """Independent of the offer's status: the settle-time currency check on its own."""
    from app.db.models.billing_flag import BillingReviewFlag

    tenant = _tenant(db_session, "USD")
    _offer_for(pg_client, auth, tenant)
    tx = _checkout(pg_client, db_session, tenant)
    fresh = _fresh(db_session, tenant)
    fresh.billing_currency = "NGN"  # changed behind the open offer's back
    db_session.commit()
    gw.charge = _charge(tx)
    messages, sink = _errors()
    try:
        _refused(pg_client, db_session, tenant, tx)
    finally:
        logger.remove(sink)
    assert _fresh(db_session, tenant).billing_currency == "NGN"
    assert gw.cancelled == ["9001"]  # the subscription this refused charge enrolled
    flags = db_session.execute(
        select(BillingReviewFlag).where(BillingReviewFlag.tenant_id == tenant.id)
    ).scalars()
    assert [f.reason for f in flags] == [enterprise.REFUSED_CHARGE_FLAG]
