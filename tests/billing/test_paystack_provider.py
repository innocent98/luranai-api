from datetime import UTC, datetime

import pytest
from fastapi import HTTPException

from app.services.billing.providers.base import (
    CheckoutSession,
    ProviderError,
    VerifiedCharge,
)
from app.services.billing.providers.paystack import PaystackProvider
from app.services.paystack_service import PaystackService


def _init_kwargs(**over):
    kw = {
        "tenant_id": "t-123",
        "email": "a@example.com",
        "tier": "lite",
        "billing_cycle": "monthly",
        "currency": "NGN",
        "amount_minor": None,
        "reference": "ignored",
        "callback_url": "https://x/cb",
    }
    kw.update(over)
    return kw


async def test_initialize_maps_session(monkeypatch):
    async def fake(self, email, tier, billing_cycle, tenant_id, callback_url=None):
        assert (email, tier, billing_cycle, tenant_id) == (
            "a@example.com",
            "lite",
            "monthly",
            "t-123",
        )
        assert callback_url == "https://x/cb"
        return {
            "authorization_url": "https://paystack/auth",
            "access_code": "ac_1",
            "reference": "luran_sub_ref",
            "amount": 1500000,
            "currency": "NGN",
            "plan_code": "PLN_x",
        }

    monkeypatch.setattr(PaystackService, "initialize_subscription", fake)
    s = await PaystackProvider(None).initialize_subscription(**_init_kwargs())
    assert s == CheckoutSession(
        provider="paystack",
        authorization_url="https://paystack/auth",
        reference="luran_sub_ref",
        amount=1500000,
        currency="NGN",
        access_code="ac_1",
    )


async def test_initialize_rejects_usd():
    with pytest.raises(ProviderError):
        await PaystackProvider(None).initialize_subscription(**_init_kwargs(currency="USD"))


async def test_initialize_rejects_custom_amount():
    with pytest.raises(ProviderError):
        await PaystackProvider(None).initialize_subscription(**_init_kwargs(amount_minor=100))


async def test_initialize_502_becomes_provider_error(monkeypatch):
    async def fake(self, *a, **k):
        raise HTTPException(status_code=502, detail="gateway said no")

    monkeypatch.setattr(PaystackService, "initialize_subscription", fake)
    with pytest.raises(ProviderError) as ei:
        await PaystackProvider(None).initialize_subscription(**_init_kwargs())
    assert "gateway said no" not in str(ei.value)
    assert ei.value.status_code == 502


async def test_initialize_other_http_exception_propagates(monkeypatch):
    async def fake(self, *a, **k):
        raise HTTPException(status_code=400, detail="bad")

    monkeypatch.setattr(PaystackService, "initialize_subscription", fake)
    with pytest.raises(HTTPException):
        await PaystackProvider(None).initialize_subscription(**_init_kwargs())


async def test_verify_maps_charge(monkeypatch):
    async def fake(self, reference):
        return {
            "status": "success",
            "reference": reference,
            "amount": 1500000,
            "currency": "NGN",
            "paid_at": "2026-11-08T10:00:00.000Z",
            "customer_email": "a@example.com",
            "metadata": {},
        }

    monkeypatch.setattr(PaystackService, "verify_transaction", fake)
    c = await PaystackProvider(None).verify("ref1")
    assert isinstance(c, VerifiedCharge)
    assert c.provider == "paystack"
    assert c.transaction_id == "ref1" and c.reference == "ref1"
    assert c.status == "success" and c.amount == 1500000 and c.currency == "NGN"
    assert c.customer_email == "a@example.com"
    assert c.card_country is None
    assert c.paid_at == datetime(2026, 11, 8, 10, 0, tzinfo=UTC)


async def test_verify_card_country_and_bad_paid_at(monkeypatch):
    async def fake(self, reference):
        return {
            "status": "failed",
            "reference": reference,
            "amount": 5,
            "currency": "NGN",
            "paid_at": "garbage",
            "authorization": {"country_code": "ng"},
        }

    monkeypatch.setattr(PaystackService, "verify_transaction", fake)
    c = await PaystackProvider(None).verify("r")
    assert c.paid_at is None and c.card_country == "NG" and c.customer_email is None


async def test_cancel_and_get_delegate(monkeypatch):
    calls = {}

    async def fake_cancel(self, code, token):
        calls["cancel"] = (code, token)
        return {}

    async def fake_get(self, code):
        calls["get"] = code
        return {"x": 1}

    monkeypatch.setattr(PaystackService, "cancel_subscription", fake_cancel)
    monkeypatch.setattr(PaystackService, "get_subscription", fake_get)
    p = PaystackProvider(None)
    await p.cancel("SUB_1", email_token="tok")
    assert calls["cancel"] == ("SUB_1", "tok")
    assert await p.get_subscription("SUB_1") == {"x": 1}
    with pytest.raises(ProviderError):
        await p.cancel("SUB_1")


def test_verify_webhook(monkeypatch):
    seen = {}

    def fake(self, payload, signature):
        seen["a"] = (payload, signature)
        return True

    monkeypatch.setattr(PaystackService, "verify_webhook_signature", fake)
    p = PaystackProvider(None)
    assert p.verify_webhook(b"{}", {"x-paystack-signature": "sig"}) is True
    assert seen["a"] == (b"{}", "sig")
    p.verify_webhook(b"{}", {})
    assert seen["a"] == (b"{}", "")


async def test_5xx_translated_for_all_methods(monkeypatch):
    async def boom(self, *a, **k):
        raise HTTPException(status_code=500, detail="Failed: secret-ish raw text")

    for name in (
        "initialize_subscription",
        "verify_transaction",
        "get_subscription",
        "cancel_subscription",
    ):
        monkeypatch.setattr(PaystackService, name, boom)
    p = PaystackProvider(None)
    calls = [
        p.initialize_subscription(**_init_kwargs()),
        p.verify("r"),
        p.get_subscription("S"),
        p.cancel("S", email_token="t"),
    ]
    for coro in calls:
        with pytest.raises(ProviderError) as ei:
            await coro
        assert "raw text" not in str(ei.value)
        assert ei.value.status_code == 500


# ---- fix wave B / G8: Paystack's documented disable answer has no `data` -------------------

DISABLE_OK = {"status": True, "message": "Subscription disabled successfully"}


def _paystack_http(monkeypatch, answers: dict):
    """Route PaystackService's httpx calls to canned answers keyed by (METHOD, path suffix)."""
    import httpx

    from app.services import paystack_service

    sent: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append((request.method, request.url.path))
        for (method, suffix), body in answers.items():
            if request.method == method and request.url.path.endswith(suffix):
                return httpx.Response(200, json=body)
        return httpx.Response(404, json={"status": False, "message": "unexpected"})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        paystack_service.httpx,
        "AsyncClient",
        lambda *a, **k: real(*a, transport=httpx.MockTransport(handler), **k),
    )
    return sent


async def test_cancel_subscription_accepts_the_documented_answer_without_data(monkeypatch):
    sent = _paystack_http(monkeypatch, {("POST", "/subscription/disable"): DISABLE_OK})
    result = await PaystackService(None).cancel_subscription("SUB_abc", "tok_placeholder")
    assert result == {}
    assert sent == [("POST", "/subscription/disable")]


async def test_cancel_subscription_still_returns_data_when_present(monkeypatch):
    body = {**DISABLE_OK, "data": {"status": "cancelled"}}
    _paystack_http(monkeypatch, {("POST", "/subscription/disable"): body})
    result = await PaystackService(None).cancel_subscription("SUB_abc", "tok_placeholder")
    assert result == {"status": "cancelled"}


async def test_cancel_subscription_status_false_still_raises(monkeypatch):
    body = {"status": False, "message": "Subscription not found"}
    _paystack_http(monkeypatch, {("POST", "/subscription/disable"): body})
    with pytest.raises(HTTPException):
        await PaystackService(None).cancel_subscription("SUB_abc", "tok_placeholder")


async def test_override_and_enterprise_cancel_work_against_the_documented_answer(monkeypatch):
    """Both go through ``_cancel_at_provider``: fetch the token, disable, no ``data`` back."""
    from uuid import uuid4

    from app.services.billing import registry
    from app.services.billing.currency import _cancel_at_provider

    fetched = {
        "status": True,
        "data": {"status": "active", "email_token": "tok_placeholder", "next_payment_date": None},
    }
    sent = _paystack_http(
        monkeypatch,
        {
            ("GET", "/subscription/SUB_abc"): fetched,
            ("POST", "/subscription/disable"): DISABLE_OK,
        },
    )
    monkeypatch.setattr(registry, "get_provider", lambda name, db: PaystackProvider(None))
    await _cancel_at_provider(None, "paystack", "SUB_abc", uuid4())
    assert ("POST", "/subscription/disable") in sent
