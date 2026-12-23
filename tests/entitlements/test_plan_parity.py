"""One definition of the plans: subscription_plans, tenant_capabilities, schemas, seed and migration."""

import importlib.util
import os

from sqlalchemy import inspect

from app.db.models.subscription_plan import (
    PLAN_META_FIELDS,
    PLAN_ONLY_CAPABILITY_FIELDS,
    SubscriptionPlan,
)
from app.db.models.tenant import TENANT_ONLY_CAPABILITY_FIELDS, TenantCapabilities
from app.schemas.pricing import PricingPlanCapabilitiesResponse, PricingPlanCapabilitiesUpdate
from app.schemas.tenant import TenantCapabilitiesResponse, TenantCapabilitiesUpdate
from app.services.entitlements import plan_capability_fields
from app.services.plan_catalog import TIER_ORDER, build_feature_strings, build_plan_rows
from scripts.seed_data import create_subscription_plans
from tests.entitlements.helpers import TIERS

_MIGRATION = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "alembic",
    "versions",
    "ent10_plan_entitlements.py",
)
_WA_MIGRATION = _MIGRATION.replace("ent10_plan_entitlements.py", "wa30_whatsapp_default_on.py")
_CL_MIGRATION = _MIGRATION.replace(
    "ent10_plan_entitlements.py", "cl10_conversation_limit_numbers.py"
)
_OF_MIGRATION = _MIGRATION.replace("ent10_plan_entitlements.py", "of10_offerings.py")
_FR_MIGRATION = _MIGRATION.replace("ent10_plan_entitlements.py", "fr10_free_tier.py")
_SB_MIGRATION = _MIGRATION.replace(
    "ent10_plan_entitlements.py", "sb20_site_builder_entitlements.py"
)
_CHAT_MIGRATION = _MIGRATION.replace("ent10_plan_entitlements.py", "sb27_site_chat.py")
_ALLOWANCES_MIGRATION = _MIGRATION.replace(
    "ent10_plan_entitlements.py", "sb29_site_plan_allowances.py"
)
# Columns sb20 and sb27 added after fr10 froze the Free row.
_SITE_FIELDS = (
    "max_sites",
    "max_site_generations_per_month",
    "max_site_edits_per_month",
    "can_publish_site",
    "can_use_custom_domain",
    "can_export_site",
    "max_site_credits_per_month",
    "max_site_ai_images_per_month",
)


def _load(path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _plan_columns():
    return {c.key: c for c in SubscriptionPlan.__table__.columns}


def _caps_columns():
    return {c.key: c for c in TenantCapabilities.__table__.columns}


def test_every_plan_capability_exists_on_tenant_capabilities_and_back():
    plan_caps = set(_plan_columns()) - PLAN_META_FIELDS - PLAN_ONLY_CAPABILITY_FIELDS
    tenant_caps = set(_caps_columns()) - TENANT_ONLY_CAPABILITY_FIELDS
    assert plan_caps - tenant_caps == set(), (
        "plan columns missing on tenant_capabilities (add the column + migration, or list it in "
        f"PLAN_ONLY_CAPABILITY_FIELDS): {sorted(plan_caps - tenant_caps)}"
    )
    assert tenant_caps - plan_caps == set(), (
        "tenant_capabilities columns missing on subscription_plans (add the plan column, or list "
        f"it in TENANT_ONLY_CAPABILITY_FIELDS): {sorted(tenant_caps - plan_caps)}"
    )
    assert set(plan_capability_fields()) == plan_caps


def test_mirrored_columns_have_the_same_type_and_nullability():
    plan, caps = _plan_columns(), _caps_columns()
    for name in plan_capability_fields():
        assert type(plan[name].type) is type(caps[name].type), name
        assert plan[name].nullable == caps[name].nullable, name


def test_whatsapp_flag_is_a_mirrored_plan_column_not_a_tenant_only_grant():
    assert "can_use_whatsapp" not in TENANT_ONLY_CAPABILITY_FIELDS
    assert "can_use_whatsapp" in plan_capability_fields()
    for table in (_plan_columns(), _caps_columns()):
        column = table["can_use_whatsapp"]
        assert column.nullable is False
        assert str(column.server_default.arg).lower() == "false"
    assert "can_use_whatsapp" in PricingPlanCapabilitiesResponse.model_fields
    assert "can_use_whatsapp" in PricingPlanCapabilitiesUpdate.model_fields


def test_every_tier_includes_whatsapp_in_the_catalog():
    for row in build_plan_rows():
        assert row["can_use_whatsapp"] is True, row["tier"]
        assert not any("on request" in line for line in row["features"]), row["tier"]
    features = {r["tier"]: r["features"] for r in build_plan_rows()}
    assert "WhatsApp (beta): 1 number" in features["lite"]
    assert "WhatsApp (beta): 2 numbers" in features["professional"]
    assert "WhatsApp (beta): unlimited numbers" in features["enterprise"]


def test_new_gate_columns_default_to_off_in_the_database():
    for name in ("can_use_sales_close", "can_use_crm_notifications", "can_export_ratings"):
        for table in (_plan_columns(), _caps_columns()):
            assert str(table[name].server_default.arg).lower() in ("false", "0"), name
    assert str(_caps_columns()["can_use_screen_recording"].server_default.arg).lower() == "false"


def test_the_live_tables_have_the_same_columns_as_the_models(pg_engine):
    columns = {
        t: {c["name"] for c in inspect(pg_engine).get_columns(t)}
        for t in (
            "subscription_plans",
            "tenant_capabilities",
        )
    }
    assert set(plan_capability_fields()) <= columns["subscription_plans"]
    assert set(plan_capability_fields()) <= columns["tenant_capabilities"]


def test_schemas_expose_every_plan_capability():
    names = set(SubscriptionPlan.capability_columns())
    assert set(PricingPlanCapabilitiesResponse.model_fields) == names
    assert set(PricingPlanCapabilitiesUpdate.model_fields) == names
    mirrored = set(plan_capability_fields())
    assert mirrored <= set(TenantCapabilitiesResponse.model_fields)
    assert mirrored <= set(TenantCapabilitiesUpdate.model_fields)


def test_catalog_covers_every_tier_and_every_capability_column():
    rows = build_plan_rows()
    assert [r["tier"] for r in rows] == list(TIER_ORDER) == list(TIERS)
    wanted = set(SubscriptionPlan.capability_columns())
    for row in rows:
        assert wanted <= set(row), row["tier"]


def test_seeded_rows_equal_the_catalog(db_session):
    plans = {p.tier: p for p in db_session.query(SubscriptionPlan).all()}
    for row in build_plan_rows():
        plan = plans[row["tier"]]
        for key, value in row.items():
            assert getattr(plan, key) == value, f"{row['tier']}.{key}"


def test_reseeding_puts_the_approved_values_back(db_session):
    """The seed is the single writer: drifted staging rows are corrected, never reverted."""
    lite = db_session.query(SubscriptionPlan).filter_by(tier="lite").one()
    lite.monthly_price_kobo = 900_000
    lite.can_use_sales_close = True
    lite.max_automation_actions = 5
    db_session.commit()
    create_subscription_plans(db_session)
    db_session.expire_all()
    lite = db_session.query(SubscriptionPlan).filter_by(tier="lite").one()
    assert lite.monthly_price_kobo == 1_500_000 and lite.annual_price_kobo == 15_000_000
    assert lite.can_use_sales_close is False
    assert lite.max_automation_actions == 2


def test_lite_price_is_15000_naira_with_ten_months_annual():
    lite = next(r for r in build_plan_rows() if r["tier"] == "lite")
    assert lite["monthly_price_kobo"] == 1_500_000
    assert lite["annual_price_kobo"] == 15_000_000 == 10 * lite["monthly_price_kobo"]


def test_feature_strings_are_generated_from_the_capabilities(db_session):
    for plan in db_session.query(SubscriptionPlan).all():
        assert plan.features == build_feature_strings(plan.tier, plan.get_capabilities()), plan.tier


def test_feature_strings_only_promise_what_is_enforced(db_session):
    promised = {
        "Meeting booking and quotes": "can_use_sales_close",
        "Slack and CRM notifications": "can_use_crm_notifications",
        "Screen recording": "can_use_screen_recording",
        "Ratings breakdown and CSV export": "can_export_ratings",
        "Lookup chains": "can_use_lookup_chains",
        "Analytics dashboard": "can_access_analytics",
        "URL scraping": "can_use_url_sources",
        "AI chat automation": "can_use_ai_chat_automation",
    }
    for plan in db_session.query(SubscriptionPlan).all():
        for text, column in promised.items():
            assert (text in plan.features) is bool(getattr(plan, column)), (plan.tier, text)
        assert any("webhooks per flow" in f for f in plan.features) is plan.can_use_webhooks


def test_lite_marketing_matches_the_matrix():
    lite = next(r for r in build_plan_rows() if r["tier"] == "lite")["features"]
    assert "2 automation actions" in lite
    assert "Analytics dashboard" in lite
    for gated in (
        "Meeting booking and quotes",
        "Slack and CRM notifications",
        "Screen recording",
        "Ratings breakdown and CSV export",
        "Lookup chains",
    ):
        assert gated not in lite


def test_latest_plan_migration_froze_the_same_numbers_as_the_catalog():
    """If this fails you changed plan values: add a new migration and repoint this test.

    ent10 froze the matrix numbers; wa30 later swapped the WhatsApp feature line and added the
    flag, and cl10 swapped the conversations line, so ent10's strings are compared after those
    two swaps, and of10 added the one "Offerings" element, which is taken out of the catalog row
    here (its own frozen numbers are checked in tests/migrations/test_of10_offerings.py).
    The Free row did not exist before fr10, which froze the whole row (compared below).
    """
    mod = _load(_MIGRATION, "ent10")
    wa30 = _load(_WA_MIGRATION, "wa30")
    cl10 = _load(_CL_MIGRATION, "cl10")
    of10 = _load(_OF_MIGRATION, "of10")
    fr10 = _load(_FR_MIGRATION, "fr10")
    rows = {r["tier"]: r for r in build_plan_rows()}
    assert set(mod.GATES) | {"free"} == set(rows) == set(TIER_ORDER)
    assert fr10.FREE_PLAN == {k: v for k, v in rows["free"].items() if k not in _SITE_FIELDS}
    for tier, (sales, crm, recording, ratings, whatsapp) in mod.GATES.items():
        row = rows[tier]
        assert (
            row["can_use_sales_close"],
            row["can_use_crm_notifications"],
            row["can_use_screen_recording"],
            row["can_export_ratings"],
            row["max_whatsapp_numbers"],
        ) == (sales, crm, recording, ratings, whatsapp), tier
        old, new = wa30.WHATSAPP_FEATURE[tier]
        swaps = {old: new}
        if tier in cl10.LIMITS:
            old_limit, new_limit = cl10.LIMITS[tier]
            swaps[cl10._feature(old_limit)] = cl10._feature(new_limit)
            assert row["max_conversations_per_month"] == new_limit, tier
        else:  # Enterprise: unlimited; cl10 only moved its "25K+" copy to "10,001+"
            assert row["max_conversations_per_month"] is None, tier
            swaps[cl10.ENT_FEATURE[0]] = cl10.ENT_FEATURE[1]
            assert row["description"] == cl10.ENT_DESCRIPTION[1], tier
        without_offerings = [f for f in row["features"] if f != of10.OFFERINGS_FEATURE[tier]]
        assert len(without_offerings) == len(row["features"]) - 1, tier
        assert [swaps.get(f, f) for f in mod.NEW_FEATURES[tier]] == without_offerings, tier
    assert (
        rows["lite"]["monthly_price_kobo"],
        rows["lite"]["annual_price_kobo"],
    ) == mod.LITE_PRICE["new"]
    assert rows["lite"]["max_automation_actions"] == mod.LITE_ACTIONS["new"]


def _owners_over(frozen: dict[str, dict[str, int | None]]) -> dict[str, dict[str, int | None]]:
    """What the catalog must hold: a migration's frozen values with sb29 (the owner's numbers) on top.

    sb29 must start from exactly the value the earlier migration froze, so the chain is checked
    link by link instead of the old migrations being edited.
    """
    sb29 = _load(_ALLOWANCES_MIGRATION, "sb29")
    out = {tier: dict(values) for tier, values in frozen.items()}
    for tier, changes in sb29.CHANGES.items():
        for column, (provisional, owners) in changes.items():
            if column in out[tier]:
                assert out[tier][column] == provisional, (tier, column)
                out[tier][column] = owners
    return out


def test_sb20_froze_the_site_builder_numbers_of_the_catalog():
    """sb20 carries its own copy of the site numbers; sb29 moved the ones the owner changed."""
    sb20 = _load(_SB_MIGRATION, "sb20")
    rows = {r["tier"]: r for r in build_plan_rows()}
    assert set(sb20.LIMITS) == set(rows)
    frozen = {tier: {"max_sites": values[0]} for tier, values in sb20.LIMITS.items()}
    expected_sites = _owners_over(frozen)
    for tier, (sites, gens, edits, publish, domain) in sb20.LIMITS.items():
        row = rows[tier]
        assert (
            row["max_sites"],
            row["max_site_generations_per_month"],
            row["max_site_edits_per_month"],
            row["can_publish_site"],
            row["can_use_custom_domain"],
        ) == (expected_sites[tier]["max_sites"], gens, edits, publish, domain), tier
        assert row["can_export_site"] is False, tier  # export is a later release, off everywhere


def test_sb27_froze_the_site_chat_allowances_of_the_catalog():
    """sb27 carries its own copy of the (provisional) credit and picture numbers; sb29 replaced them."""
    sb27 = _load(_CHAT_MIGRATION, "sb27")
    rows = {r["tier"]: r for r in build_plan_rows()}
    assert set(sb27.LIMITS) == set(rows)
    frozen = {
        tier: {"max_site_credits_per_month": c, "max_site_ai_images_per_month": i}
        for tier, (c, i) in sb27.LIMITS.items()
    }
    expected = _owners_over(frozen)
    for tier in sb27.LIMITS:
        assert (
            rows[tier]["max_site_credits_per_month"],
            rows[tier]["max_site_ai_images_per_month"],
        ) == (
            expected[tier]["max_site_credits_per_month"],
            expected[tier]["max_site_ai_images_per_month"],
        ), tier


def test_sb29_changes_name_only_real_columns_and_move_every_value():
    sb29 = _load(_ALLOWANCES_MIGRATION, "sb29")
    assert set(sb29.CHANGES) == {
        "free",
        "trial",
        "lite",
        "professional",
        "growth",
    }  # enterprise (unlimited): same
    for tier, changes in sb29.CHANGES.items():
        for column, (provisional, owners) in changes.items():
            assert column in _SITE_FIELDS, (tier, column)
            assert provisional != owners, (tier, column)


def test_wa30_froze_the_whatsapp_flag_and_feature_lines_of_the_catalog():
    wa30 = _load(_WA_MIGRATION, "wa30")
    fr10 = _load(_FR_MIGRATION, "fr10")
    rows = {r["tier"]: r for r in build_plan_rows()}
    # wa30 predates Free: it covers every tier but "free", and fr10 froze Free's flag and line.
    frozen = {
        **{tier: (True, new) for tier, (_, new) in wa30.WHATSAPP_FEATURE.items()},
        "free": (fr10.FREE_PLAN["can_use_whatsapp"], "WhatsApp (beta): 1 number"),
    }
    assert set(wa30.TIERS) == set(wa30.WHATSAPP_FEATURE)
    assert set(wa30.TIERS) | {"free"} == set(rows) == set(frozen)
    for tier, row in rows.items():
        flag, line = frozen[tier]
        assert flag is True, tier
        assert row["can_use_whatsapp"] is flag, tier
        assert line in row["features"], tier
        assert not any("on request" in f for f in row["features"]), tier
    assert "WhatsApp (beta): 1 number" in fr10.FREE_PLAN["features"]
    for tier, (old, new) in wa30.WHATSAPP_FEATURE.items():
        assert old == new.replace("(beta)", "(beta, on request)"), tier
