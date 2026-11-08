"""Enterprise by member count: quotes, on-demand custom provider plan, card checkout, settlement.

Money path. Postgres (`pg_client`): row locks, the offer lifecycle and the settlement transaction
are part of what is under test. Providers are fakes or ``httpx.MockTransport``; nothing touches
the network. Amounts are integer minor units.
"""

import json

import httpx
import pytest

from app.core.config import settings
from app.services.billing.providers.base import ProviderError
from app.services.billing.providers.flutterwave import FlutterwaveProvider
from app.services.billing.providers.paystack import PaystackProvider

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
