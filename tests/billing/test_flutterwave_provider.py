import json
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import settings
from app.services.billing.providers.base import ProviderError
from app.services.billing.providers.flutterwave import FlutterwaveProvider
from app.services.plan_service import PlanService

KEY = "FLWSECK_TEST-supersecretkey"


@pytest.fixture(autouse=True)
def _cfg(monkeypatch):
    monkeypatch.setattr(settings, "FLUTTERWAVE_SECRET_KEY", KEY)
    monkeypatch.setattr(settings, "FLUTTERWAVE_WEBHOOK_HASH", "hash-123")
    monkeypatch.setattr(settings, "FLUTTERWAVE_PLAN_LITE_MONTHLY", "111")
    monkeypatch.setattr(
        PlanService,
        "get_plan",
        lambda self, tier: SimpleNamespace(
            monthly_price_usd_cents=1500, annual_price_usd_cents=15000
        ),
    )


def _provider(handler):
    return FlutterwaveProvider(None, transport=httpx.MockTransport(handler))


def _kw(**over):
    kw = {
        "tenant_id": "t-1",
        "email": "a@example.com",
        "tier": "lite",
        "billing_cycle": "monthly",
        "currency": "USD",
        "amount_minor": None,
        "reference": "ref-1",
        "callback_url": "https://x/cb",
    }
    kw.update(over)
    return kw


def _capture(response_json, store):
    def handler(request):
        store.append(request)
        return httpx.Response(200, json=response_json)

    return handler


LINK = {"status": "success", "data": {"link": "https://checkout.example/abc"}}


async def test_initialize_posts_plan_and_returns_link():
    reqs = []
    res = await _provider(_capture(LINK, reqs)).initialize_subscription(**_kw())
    body = json.loads(reqs[0].content)
    assert reqs[0].url.path == "/v3/payments"
    assert reqs[0].headers["authorization"] == f"Bearer {KEY}"
    assert body["payment_plan"] == "111"
    assert body["currency"] == "USD"
    assert body["amount"] == "15.00"
    assert body["tx_ref"] == "ref-1"
    assert body["payment_options"] == "card"
    assert body["meta"] == {"tenant_id": "t-1", "tier": "lite", "billing_cycle": "monthly"}
    assert res.authorization_url == "https://checkout.example/abc"
    assert (res.provider, res.reference, res.amount, res.currency) == (
        "flutterwave",
        "ref-1",
        1500,
        "USD",
    )


async def test_initialize_custom_first_amount():
    reqs = []
    res = await _provider(_capture(LINK, reqs)).initialize_subscription(**_kw(amount_minor=1234))
    assert json.loads(reqs[0].content)["amount"] == "12.34"
    assert res.amount == 1234


async def test_initialize_rejects_non_usd_and_missing_plan(monkeypatch):
    p = _provider(_capture(LINK, []))
    with pytest.raises(ProviderError):
        await p.initialize_subscription(**_kw(currency="NGN"))
    monkeypatch.setattr(settings, "FLUTTERWAVE_PLAN_LITE_MONTHLY", None)
    with pytest.raises(ProviderError, match="checkout_unavailable"):
        await p.initialize_subscription(**_kw())


async def test_post_payments_is_never_retried():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503, json={})

    with pytest.raises(ProviderError) as ei:
        await _provider(handler).initialize_subscription(**_kw())
    assert len(calls) == 1
    assert ei.value.status_code == 503


def _verify_payload(**over):
    data = {
        "id": 285959875,
        "tx_ref": "ref-1",
        "amount": 40,
        "currency": "USD",
        "status": "successful",
        "created_at": "2026-11-08T10:00:00.000Z",
        "card": {"country": "UNITED STATES US"},
        "customer": {"email": "a@example.com"},
    }
    data.update(over)
    return {"status": "success", "data": data}


async def test_verify_maps_success_and_card_country():
    reqs = []
    ch = await _provider(_capture(_verify_payload(), reqs)).verify("285959875")
    assert reqs[0].url.path == "/v3/transactions/285959875/verify"
    assert (ch.amount, ch.card_country, ch.status) == (4000, "US", "success")
    assert (ch.transaction_id, ch.reference, ch.currency) == ("285959875", "ref-1", "USD")
    assert ch.customer_email == "a@example.com"
    assert ch.paid_at is not None and ch.paid_at.tzinfo is not None


async def test_verify_statuses_and_card_country_edge():
    ch = await _provider(_capture(_verify_payload(status="failed"), [])).verify("1")
    assert ch.status == "failed"
    ch = await _provider(
        _capture(_verify_payload(status="pending", card={"country": "NIGERIA NG"}), [])
    ).verify("1")
    assert (ch.status, ch.card_country) == ("pending", "NG")
    ch = await _provider(_capture(_verify_payload(card=None), [])).verify("1")
    assert ch.card_country is None


async def test_verify_rejects_fractional_cents():
    with pytest.raises(ProviderError):
        await _provider(_capture(_verify_payload(amount=40.005), [])).verify("1")


async def test_verify_retries_get_once_on_5xx():
    seq = [httpx.Response(502, json={}), httpx.Response(200, json=_verify_payload())]
    ch = await _provider(lambda r: seq.pop(0)).verify("1")
    assert ch.status == "success"


def test_verify_webhook_constant_time_and_unset_hash(monkeypatch):
    p = _provider(lambda r: httpx.Response(200))
    assert p.verify_webhook(b"", {"verif-hash": "hash-123"}) is True
    assert p.verify_webhook(b"", {"Verif-Hash": "hash-123"}) is True
    assert p.verify_webhook(b"", {"verif-hash": "nope"}) is False
    assert p.verify_webhook(b"", {}) is False
    monkeypatch.setattr(settings, "FLUTTERWAVE_WEBHOOK_HASH", None)
    assert p.verify_webhook(b"", {"verif-hash": ""}) is False
    monkeypatch.setattr(settings, "FLUTTERWAVE_WEBHOOK_HASH", "")
    assert p.verify_webhook(b"", {"verif-hash": ""}) is False


async def test_error_message_never_contains_secret():
    def handler(request):
        return httpx.Response(401, json={"message": f"bad key {KEY}"})

    with pytest.raises(ProviderError) as ei:
        await _provider(handler).verify("1")
    assert KEY not in str(ei.value)
    assert str(ei.value) == "Payment provider error"
    assert ei.value.status_code == 401


async def test_find_subscription_id_picks_matching_plan():
    reqs = []
    payload = {
        "data": [
            {"id": 1, "plan": 222, "created_at": "2026-01-01T00:00:00Z"},
            {"id": 2, "plan": 111, "created_at": "2026-02-01T00:00:00Z"},
            {"id": 3, "plan": 111, "created_at": "2026-03-01T00:00:00Z"},
        ]
    }
    p = _provider(_capture(payload, reqs))
    assert await p.find_subscription_id("a@example.com", "111") == "3"
    assert reqs[0].url.params["email"] == "a@example.com"
    assert reqs[0].url.params["status"] == "active"
    assert await p.find_subscription_id("a@example.com", "999") is None


async def test_cancel_puts():
    reqs = []
    await _provider(_capture({"status": "success"}, reqs)).cancel("77")
    assert (reqs[0].method, reqs[0].url.path) == ("PUT", "/v3/subscriptions/77/cancel")


async def test_create_plan_and_list_plans_paginates():
    reqs = []
    await _provider(_capture({"data": {"id": 9}}, reqs)).create_plan("Lite", 1500, "annual")
    assert json.loads(reqs[0].content) == {
        "amount": "15.00",
        "name": "Lite",
        "interval": "yearly",
        "currency": "USD",
    }
    pages = {
        "1": {"data": [{"id": 1}], "meta": {"page_info": {"total_pages": 2}}},
        "2": {"data": [{"id": 2}], "meta": {"page_info": {"total_pages": 2}}},
    }
    p = _provider(lambda r: httpx.Response(200, json=pages[r.url.params["page"]]))
    assert [x["id"] for x in await p.list_plans()] == [1, 2]
