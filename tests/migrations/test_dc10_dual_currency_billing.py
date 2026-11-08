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


def test_enterprise_offers_table_matches_the_model():
    """The (unreleased) migration creates the columns and indexes the model declares, guarded."""
    from app.db.models.enterprise_offer import EnterpriseOffer

    source = open(_MIGRATION).read()
    block = source.split("def _create_offers_table", 1)[1].split("def upgrade", 1)[0]
    assert "has_table(OFFERS_TABLE)" in block  # guarded: a second run changes nothing
    for column in EnterpriseOffer.__table__.columns:
        assert f'"{column.name}"' in block, column.name
    assert "sa.BigInteger()" in block  # amount_minor: the payments column is 32-bit, this is not
    model_indexes = {i.name for i in EnterpriseOffer.__table__.indexes}
    assert model_indexes == {
        "ix_enterprise_offers_id",
        "ix_enterprise_offers_tenant_status",
        "ux_enterprise_offers_one_open",
    }
    for name in model_indexes:
        assert name in block, name
    assert _load().OFFERS_TABLE == "enterprise_offers"


def test_enterprise_offers_is_dropped_first_on_downgrade_and_imports_no_app_code():
    source = open(_MIGRATION).read()
    downgrade = source.split("def downgrade", 1)[1]
    assert downgrade.index("OFFERS_TABLE") < downgrade.index("FLAGS_TABLE")
    assert "from app" not in source and "import app" not in source  # frozen literals
