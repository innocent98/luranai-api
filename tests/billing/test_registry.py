import pytest

from app.core.config import settings
from app.services.billing import registry
from app.services.billing.providers.flutterwave import FlutterwaveProvider
from app.services.billing.providers.paystack import PaystackProvider


@pytest.fixture(autouse=True)
def _reset_warning():
    registry._warned_missing_flutterwave_key = False


def test_ngn_default_is_paystack(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_PROVIDER_NGN", "paystack")
    assert isinstance(registry.provider_for_currency("NGN", None), PaystackProvider)


def test_usd_unset_is_none(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_PROVIDER_USD", None)
    assert registry.provider_for_currency("USD", None) is None


def test_usd_flutterwave_with_key(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_PROVIDER_USD", "flutterwave")
    monkeypatch.setattr(settings, "FLUTTERWAVE_SECRET_KEY", "FLWSECK_TEST-fake")
    assert isinstance(registry.provider_for_currency("USD", None), FlutterwaveProvider)


def test_usd_flutterwave_without_key_is_none_and_warns_once(monkeypatch):
    from loguru import logger

    monkeypatch.setattr(settings, "BILLING_PROVIDER_USD", "flutterwave")
    monkeypatch.setattr(settings, "FLUTTERWAVE_SECRET_KEY", "")
    msgs: list[str] = []
    sink = logger.add(lambda m: msgs.append(str(m)), level="WARNING")
    try:
        assert registry.provider_for_currency("USD", None) is None
        assert registry.provider_for_currency("USD", None) is None
    finally:
        logger.remove(sink)
    assert len([m for m in msgs if "FLUTTERWAVE_SECRET_KEY" in m]) == 1


def test_usd_paystack_allowed(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_PROVIDER_USD", "paystack")
    assert isinstance(registry.provider_for_currency("USD", None), PaystackProvider)


def test_get_provider_unknown():
    with pytest.raises(ValueError):
        registry.get_provider("stripe", None)


def test_get_provider_names():
    assert registry.get_provider("paystack", None).name == "paystack"
    assert registry.get_provider("flutterwave", None).name == "flutterwave"
