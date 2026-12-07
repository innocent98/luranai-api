"""The Free plan row (spec docs/superpowers/specs/2026-12-07-free-tier-design.md §1-§2).

The expected values are written out by hand from the spec table, so a wrong catalog row cannot
hide behind a test that reads the same catalog.
"""

import pytest
from fastapi import HTTPException

from app.api.v1.endpoints import flows as flows_endpoint
from app.schemas.platform_subscription import TenantSubscriptionOverrideRequest
from app.services.entitlements import (
    _TIER_NAMES,
    FeatureNotInPlan,
    _gate_message,
    get_entitlements,
    is_lapsed,
    require_feature,
)
from app.services.flow_template_service import FlowTemplateService
from app.services.plan_catalog import TIER_ORDER, _EXTRAS, build_feature_strings, build_plan_rows
from tests.entitlements.helpers import make_tenant

FREE = {
    "monthly_price_kobo": 0,
    "annual_price_kobo": 0,
    "monthly_price_usd_cents": 0,
    "annual_price_usd_cents": 0,
    "max_conversations_per_month": 50,
    "max_response_tokens": 450,
    "max_knowledge_sources": 2,
    "max_knowledge_mb": 10,
    "can_use_url_sources": False,
    "can_access_analytics": False,
    "max_automation_actions": 0,
    "max_automation_executions_per_month": 0,
    "can_use_ai_chat_automation": False,
    "can_use_lookup_chains": False,
    "can_use_sales_close": False,
    "can_use_crm_notifications": False,
    "can_use_screen_recording": False,
    "can_export_ratings": False,
    "can_use_whatsapp": True,
    "max_whatsapp_numbers": 1,
    "max_offerings": 10,
    "max_offering_images": 4,
    "max_flows": 0,
    "max_nodes_per_flow": 0,
    "can_use_webhooks": False,
    "max_webhooks_per_flow": 0,
    "max_audit_pages_per_crawl": 10,
    "max_audits_per_month": 1,
    "max_kb_writer_turns_per_month": 20,
    "max_team_members": 1,
}


def _free_row():
    return next(r for r in build_plan_rows() if r["tier"] == "free")


def test_free_is_the_lowest_tier():
    assert TIER_ORDER == ("free", "trial", "lite", "professional", "growth", "enterprise")


def test_free_row_has_the_spec_values():
    row = _free_row()
    for key, value in FREE.items():
        assert row[key] == value, key
    assert row["display_name"] == "Free"
    assert row["is_active"] is True
    assert row["sort_order"] == -1


def test_free_sorts_before_trial():
    rows = {r["tier"]: r for r in build_plan_rows()}
    assert rows["free"]["sort_order"] < rows["trial"]["sort_order"]


def test_free_feature_strings_are_generated_from_its_values():
    row = _free_row()
    features = build_feature_strings("free", row)
    assert row["features"] == features
    assert "50 conversations/month" in features
    assert "2 knowledge sources" in features
    assert "0 automation actions" in features
    assert "WhatsApp (beta): 1 number" in features
    assert "Offerings: up to 10 items" in features
    for gated in (
        "AI chat automation",
        "Lookup chains",
        "URL scraping",
        "Analytics dashboard",
        "Meeting booking and quotes",
        "Slack and CRM notifications",
        "Screen recording",
        "Ratings breakdown and CSV export",
    ):
        assert gated not in features, gated
    assert features[-2:] == ["AI support widget", "Community support"]


def test_free_support_copy():
    assert _EXTRAS["free"] == {"support": ["AI support widget", "Community support"]}


def test_resolver_names_the_free_tier():
    assert _TIER_NAMES["free"] == "Free"


# --- The resolver (spec §2): a Free tenant resolves to the Free row and is not lapsed. ---


def test_a_free_tenant_resolves_to_the_free_plan(db_session):
    tenant = make_tenant(db_session, "free")
    assert tenant.subscription_status == "active"
    ent = get_entitlements(tenant, db_session)
    assert ent.tier == "free"
    assert ent.lapsed is False
    assert ent.enabled("sales_close") is False
    assert ent.min_tier("sales_close") == "professional"  # the lowest tier from which it stays on
    assert ent.enabled("whatsapp") is True and ent.limit("whatsapp") == 1
    assert ent.enabled("analytics") is False
    assert ent.limit("ai_actions") == 0 and ent.enabled("ai_actions") is False
    assert ent.enabled("offerings") is True and ent.limit("offerings") == 10
    assert ent.value("max_conversations_per_month") == 50


def test_free_with_no_end_dates_is_not_lapsed():
    # Free never expires: no trial end, no subscription end.
    assert is_lapsed("active", None, None) is False


def test_free_gated_feature_names_the_real_upgrade_tier(db_session):
    tenant = make_tenant(db_session, "free")
    with pytest.raises(FeatureNotInPlan) as caught:
        require_feature(db_session, tenant.id, "sales_close")
    body = caught.value.body()
    assert body["min_tier"] == "professional"
    assert body["message"] == (
        "Your plan does not include meeting booking and quotes. Upgrade to Professional to use it."
    )


# --- Gate copy: never tell a user to "upgrade to Free". ---


def test_gate_message_never_says_upgrade_to_free():
    assert _gate_message("whatsapp", "free") == "Your account does not include WhatsApp."


def test_an_admin_override_off_on_free_keeps_min_tier_free_without_upgrade_copy(db_session):
    tenant = make_tenant(db_session, "free", whatsapp_override=False)
    with pytest.raises(FeatureNotInPlan) as caught:
        require_feature(db_session, tenant.id, "whatsapp")
    body = caught.value.body()
    assert set(body) == {"code", "feature", "min_tier", "message"}
    assert body["code"] == "feature_not_in_plan" and body["feature"] == "whatsapp"
    assert body["min_tier"] == "free"  # the value is unchanged; only the copy is
    assert "Upgrade" not in body["message"]
    assert body["message"] == "Your account does not include WhatsApp."


# --- Hard-coded tier lists outside billing know Free, as the lowest rank. ---


def test_flow_endpoint_tier_order_ranks_free_lowest():
    order = flows_endpoint.TIER_ORDER
    assert sorted(order, key=order.get) == list(TIER_ORDER)
    assert order["free"] < order["trial"]


def test_flow_endpoint_template_gate_blocks_free_below_trial():
    flows_endpoint._enforce_template_min_tier("free", "free")
    with pytest.raises(HTTPException) as caught:
        flows_endpoint._enforce_template_min_tier("free", "trial")
    assert caught.value.status_code == 402


def test_flow_template_service_tier_order_ranks_free_lowest():
    order = FlowTemplateService.TIER_ORDER
    assert sorted(order, key=order.get) == list(TIER_ORDER)
    assert order["free"] < order["trial"]


def test_flow_template_service_blocks_free_below_trial():
    service = FlowTemplateService(db=None)
    service._validate_tier_requirement("free", "free")
    with pytest.raises(ValueError, match="requires trial tier or higher"):
        service._validate_tier_requirement("free", "trial")


def test_platform_admin_can_set_a_tenant_to_free():
    request = TenantSubscriptionOverrideRequest(
        tier="free", reason="Moving tenant to the Free plan"
    )
    assert request.tier == "free"
