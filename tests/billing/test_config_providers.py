import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.fixture
def ci_env(monkeypatch):
    # Settings reads required fields from the environment; keep only what's set already.
    monkeypatch.delenv("BILLING_PROVIDER_USD", raising=False)
    monkeypatch.delenv("BILLING_PROVIDER_NGN", raising=False)


def make(**kw):
    return Settings(_env_file=None, **kw)


def test_defaults(ci_env):
    s = make()
    assert s.BILLING_PROVIDER_NGN == "paystack"
    assert s.BILLING_PROVIDER_USD is None
    assert s.FLUTTERWAVE_SECRET_KEY is None
    assert s.FLUTTERWAVE_WEBHOOK_HASH is None
    assert s.FLUTTERWAVE_BASE_URL == "https://api.flutterwave.com/v3"
    assert s.FLUTTERWAVE_PLAN_GROWTH_ANNUAL is None


def test_empty_usd_provider_is_none(ci_env):
    assert make(BILLING_PROVIDER_USD="").BILLING_PROVIDER_USD is None


def test_flutterwave_accepted(ci_env):
    assert make(BILLING_PROVIDER_USD="flutterwave").BILLING_PROVIDER_USD == "flutterwave"


def test_unknown_provider_rejected(ci_env):
    with pytest.raises(ValidationError):
        make(BILLING_PROVIDER_USD="stripe")
