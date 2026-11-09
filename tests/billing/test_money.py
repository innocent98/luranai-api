from types import SimpleNamespace

import pytest

from app.services.billing.money import (
    SUPPORTED_CURRENCIES,
    format_money,
    normalize_currency,
    plan_price_minor,
    tenant_currency,
)


def test_format_money():
    assert format_money(1_500_000, "NGN") == "₦15,000"
    assert format_money(1500, "USD") == "$15"
    assert format_money(350, "USD") == "$3.50"
    assert format_money(1_500_050, "NGN") == "₦15,000.50"


def test_normalize_currency():
    assert normalize_currency(" usd ") == "USD"
    assert normalize_currency("ngn") == "NGN"
    assert normalize_currency("EUR") is None
    assert normalize_currency(None) is None
    assert normalize_currency(5) is None
    assert SUPPORTED_CURRENCIES == ("NGN", "USD")


def test_tenant_currency_null_is_ngn():
    assert tenant_currency(SimpleNamespace(billing_currency=None)) == "NGN"
    assert tenant_currency(SimpleNamespace(billing_currency="USD")) == "USD"
    assert tenant_currency(SimpleNamespace(billing_currency="junk")) == "NGN"


def test_plan_price_minor():
    plan = SimpleNamespace(
        monthly_price_kobo=100,
        annual_price_kobo=1000,
        monthly_price_usd_cents=15,
        annual_price_usd_cents=150,
    )
    assert plan_price_minor(plan, "NGN", "monthly") == 100
    assert plan_price_minor(plan, "NGN", "annual") == 1000
    assert plan_price_minor(plan, "USD", "monthly") == 15
    assert plan_price_minor(plan, "USD", "annual") == 150
    with pytest.raises(ValueError):
        plan_price_minor(plan, "USD", "weekly")
