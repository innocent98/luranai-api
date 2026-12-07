"""The Free plan row (spec docs/superpowers/specs/2026-12-07-free-tier-design.md §1-§2).

The expected values are written out by hand from the spec table, so a wrong catalog row cannot
hide behind a test that reads the same catalog.
"""

from app.services.entitlements import _TIER_NAMES
from app.services.plan_catalog import TIER_ORDER, _EXTRAS, build_feature_strings, build_plan_rows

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
