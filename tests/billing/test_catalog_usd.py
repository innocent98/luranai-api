from app.services import plan_catalog
from app.services.plan_catalog import build_plan_rows


def test_usd_prices_in_catalog():
    rows = {r["tier"]: r for r in build_plan_rows()}
    assert (rows["lite"]["monthly_price_usd_cents"], rows["lite"]["annual_price_usd_cents"]) == (
        1500,
        15000,
    )
    assert (
        rows["professional"]["monthly_price_usd_cents"],
        rows["professional"]["annual_price_usd_cents"],
    ) == (4000, 40000)
    assert (
        rows["growth"]["monthly_price_usd_cents"],
        rows["growth"]["annual_price_usd_cents"],
    ) == (7000, 70000)
    for tier in ("trial", "enterprise"):
        assert rows[tier]["monthly_price_usd_cents"] == 0
        assert rows[tier]["annual_price_usd_cents"] == 0
    assert rows["growth"]["monthly_price_kobo"] == 8_000_000
    assert plan_catalog.ENTERPRISE_USD_CENTS_PER_MEMBER_MONTH == 300
