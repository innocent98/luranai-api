"""dc10: revision wiring and frozen USD literals match the plan catalog."""

import importlib.util
import os

from app.services.plan_catalog import build_plan_rows

_MIGRATION = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "alembic",
    "versions",
    "dc10_dual_currency_billing.py",
)


def _load():
    spec = importlib.util.spec_from_file_location("dc10_dual_currency_billing", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_revision_chain():
    mod = _load()
    assert mod.revision == "dc10_dual_currency_billing"
    assert mod.down_revision == "of10offerings"


def test_frozen_usd_prices_match_catalog():
    mod = _load()
    rows = {r["tier"]: r for r in build_plan_rows()}
    assert set(mod.USD_PRICES) == {"lite", "professional", "growth"}
    for tier, (monthly, annual) in mod.USD_PRICES.items():
        assert rows[tier]["monthly_price_usd_cents"] == monthly
        assert rows[tier]["annual_price_usd_cents"] == annual
