"""The one definition of the subscription plan rows (prices, limits, flags, feature strings).

`scripts/seed_data.py` upserts these rows and the pricing/entitlements migration carries a frozen
copy of the same numbers. Nothing else writes plan values, so a staging re-seed cannot revert
them (2026-10-16 drift incident). The `features` strings are generated from the capability values,
so what the pricing page says is what the code enforces.

Matrix source: docs/superpowers/specs/2026-10-27-pricing-and-entitlements-design.md.
"""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

# Lowest to highest. The entitlements resolver and the "minimum tier" hints use this order.
TIER_ORDER: tuple[str, ...] = ("free", "trial", "lite", "professional", "growth", "enterprise")

# Rank of each tier (0 = Free, the floor). Every tier-rank map in the app is built from this, so
# none can drift from TIER_ORDER. Read-only: callers share it.
TIER_RANK: Mapping[str, int] = MappingProxyType({tier: i for i, tier in enumerate(TIER_ORDER)})

# Tiers that never hold a paid subscription: Free (permanent, ₦0) and the time-boxed Trial.
# Billing reads both alike: nothing to cancel or downgrade, no upgrade credit, no currency soft
# lock, never counted as a paying customer. Code about the trial's time box (expiry, reminders,
# extensions) checks "trial" on its own instead.
NO_PAID_SUBSCRIPTION_TIERS: frozenset[str] = frozenset({"free", "trial"})


def upgrade_tier_for(tier: str | None) -> str | None:
    """The next tier up that can be bought (Trial is skipped: it is not for sale), so Free points
    at "lite". None at the top tier or for a tier outside the catalog."""
    rank = TIER_RANK.get(str(tier or "").lower())
    if rank is None:
        return None
    return next(
        (t for t in TIER_ORDER[rank + 1 :] if t not in NO_PAID_SUBSCRIPTION_TIERS),
        None,
    )


def _plan(**kwargs: Any) -> dict[str, Any]:
    return kwargs


# Site Builder numbers (2026-12-18, owner decision O6): Free and Trial generate and preview one draft
# but cannot publish; Lite 1 site, Professional 3, Growth 8 (10 until 2026-12-23; the cap is checked
# only when a site is created, so a tenant already above it keeps every site).
# `can_export_site` is off everywhere until code export ships (Release 2).
# Chat-first builder: `max_site_credits_per_month` (a credit is one cent of model cost,
# SITE_CREDIT_USD; a build is about 9 credits, an edit about 6) and `max_site_ai_images_per_month`
# are the owner's numbers (2026-12-23), moved off sb27's provisional ones by migration
# `sb29_site_plan_allowances`. Changing them again needs a new migration.

# Capability values only. Marketing fields (display name, price, extras) follow in PLAN_CATALOG.
_CAPABILITIES: dict[str, dict[str, Any]] = {
    # Free (spec 2026-12-07-free-tier-design.md §1): Trial minus the Sales Agent and the premium
    # gates, with conversations halved. Answer quality (tokens) stays the same as Trial.
    "free": _plan(
        can_access_analytics=False,
        max_knowledge_sources=2,
        can_use_url_sources=False,
        max_knowledge_mb=10,
        max_conversations_per_month=50,
        max_team_members=1,
        max_response_tokens=450,
        max_automation_actions=0,
        max_automation_executions_per_month=0,
        can_use_ai_chat_automation=False,
        can_use_lookup_chains=False,
        can_use_sales_close=False,
        can_use_crm_notifications=False,
        can_use_screen_recording=False,
        can_export_ratings=False,
        can_use_whatsapp=True,
        max_whatsapp_numbers=1,
        max_offerings=10,
        max_offering_images=4,
        max_flows=0,
        max_nodes_per_flow=0,
        can_use_webhooks=False,
        max_webhooks_per_flow=0,
        max_audit_pages_per_crawl=10,
        max_audits_per_month=1,
        max_kb_writer_turns_per_month=20,
        max_sites=1,
        max_site_generations_per_month=3,
        max_site_edits_per_month=30,
        max_site_credits_per_month=50,
        max_site_ai_images_per_month=0,
        can_publish_site=False,
        can_use_custom_domain=False,
        can_export_site=False,
    ),
    "trial": _plan(
        can_access_analytics=False,
        max_knowledge_sources=2,
        can_use_url_sources=False,
        max_knowledge_mb=10,
        max_conversations_per_month=100,
        max_team_members=1,
        max_response_tokens=450,
        max_automation_actions=2,
        max_automation_executions_per_month=100,
        can_use_ai_chat_automation=True,
        can_use_lookup_chains=False,
        can_use_sales_close=True,
        can_use_crm_notifications=True,
        can_use_screen_recording=True,
        can_export_ratings=True,
        can_use_whatsapp=True,
        max_whatsapp_numbers=1,
        max_offerings=25,
        max_offering_images=4,
        max_flows=1,
        max_nodes_per_flow=0,
        can_use_webhooks=False,
        max_webhooks_per_flow=0,
        max_audit_pages_per_crawl=20,
        max_audits_per_month=2,
        max_kb_writer_turns_per_month=40,
        max_sites=1,
        max_site_generations_per_month=5,
        max_site_edits_per_month=60,
        max_site_credits_per_month=100,
        max_site_ai_images_per_month=2,
        can_publish_site=False,
        can_use_custom_domain=False,
        can_export_site=False,
    ),
    "lite": _plan(
        can_access_analytics=True,
        max_knowledge_sources=20,
        can_use_url_sources=True,
        max_knowledge_mb=50,
        max_conversations_per_month=1000,
        max_team_members=3,
        max_response_tokens=800,
        max_automation_actions=2,
        max_automation_executions_per_month=500,
        can_use_ai_chat_automation=True,
        can_use_lookup_chains=False,
        can_use_sales_close=False,
        can_use_crm_notifications=False,
        can_use_screen_recording=False,
        can_export_ratings=False,
        can_use_whatsapp=True,
        max_whatsapp_numbers=1,
        max_offerings=100,
        max_offering_images=4,
        max_flows=3,
        max_nodes_per_flow=20,
        can_use_webhooks=False,
        max_webhooks_per_flow=0,
        max_audit_pages_per_crawl=100,
        max_audits_per_month=5,
        max_kb_writer_turns_per_month=100,
        max_sites=1,
        max_site_generations_per_month=10,
        max_site_edits_per_month=300,
        max_site_credits_per_month=500,
        max_site_ai_images_per_month=10,
        can_publish_site=True,
        can_use_custom_domain=False,
        can_export_site=False,
    ),
    "professional": _plan(
        can_access_analytics=True,
        max_knowledge_sources=50,
        can_use_url_sources=True,
        max_knowledge_mb=200,
        max_conversations_per_month=5000,
        max_team_members=10,
        max_response_tokens=1200,
        max_automation_actions=15,
        max_automation_executions_per_month=5000,
        can_use_ai_chat_automation=True,
        can_use_lookup_chains=True,
        can_use_sales_close=True,
        can_use_crm_notifications=True,
        can_use_screen_recording=True,
        can_export_ratings=True,
        can_use_whatsapp=True,
        max_whatsapp_numbers=2,
        max_offerings=500,
        max_offering_images=8,
        max_flows=10,
        max_nodes_per_flow=50,
        can_use_webhooks=True,
        max_webhooks_per_flow=3,
        max_audit_pages_per_crawl=500,
        max_audits_per_month=15,
        max_kb_writer_turns_per_month=300,
        max_sites=3,
        max_site_generations_per_month=30,
        max_site_edits_per_month=1000,
        max_site_credits_per_month=1500,
        max_site_ai_images_per_month=50,
        can_publish_site=True,
        can_use_custom_domain=True,
        can_export_site=False,
    ),
    "growth": _plan(
        can_access_analytics=True,
        max_knowledge_sources=100,
        can_use_url_sources=True,
        max_knowledge_mb=500,
        max_conversations_per_month=10000,
        max_team_members=20,
        max_response_tokens=1400,
        max_automation_actions=40,
        max_automation_executions_per_month=25000,
        can_use_ai_chat_automation=True,
        can_use_lookup_chains=True,
        can_use_sales_close=True,
        can_use_crm_notifications=True,
        can_use_screen_recording=True,
        can_export_ratings=True,
        can_use_whatsapp=True,
        max_whatsapp_numbers=5,
        max_offerings=2000,
        max_offering_images=8,
        max_flows=25,
        max_nodes_per_flow=100,
        can_use_webhooks=True,
        max_webhooks_per_flow=10,
        max_audit_pages_per_crawl=500,
        max_audits_per_month=30,
        max_kb_writer_turns_per_month=600,
        max_sites=8,
        max_site_generations_per_month=100,
        max_site_edits_per_month=3000,
        max_site_credits_per_month=3000,
        max_site_ai_images_per_month=80,
        can_publish_site=True,
        can_use_custom_domain=True,
        can_export_site=False,
    ),
    "enterprise": _plan(
        can_access_analytics=True,
        max_knowledge_sources=None,
        can_use_url_sources=True,
        max_knowledge_mb=None,
        max_conversations_per_month=None,
        max_team_members=None,
        max_response_tokens=1600,
        max_automation_actions=None,
        max_automation_executions_per_month=None,
        can_use_ai_chat_automation=True,
        can_use_lookup_chains=True,
        can_use_sales_close=True,
        can_use_crm_notifications=True,
        can_use_screen_recording=True,
        can_export_ratings=True,
        can_use_whatsapp=True,
        max_whatsapp_numbers=None,
        max_offerings=None,
        max_offering_images=8,
        max_flows=None,
        max_nodes_per_flow=None,
        can_use_webhooks=True,
        max_webhooks_per_flow=None,
        max_audit_pages_per_crawl=None,
        max_audits_per_month=None,
        max_kb_writer_turns_per_month=None,
        max_sites=None,
        max_site_generations_per_month=None,
        max_site_edits_per_month=None,
        max_site_credits_per_month=None,
        max_site_ai_images_per_month=None,
        can_publish_site=True,
        can_use_custom_domain=True,
        can_export_site=False,
    ),
}

# Marketing copy that is not derived from a capability value.
_EXTRAS: dict[str, dict[str, Any]] = {
    "free": {"support": ["AI support widget", "Community support"]},
    "trial": {"support": ["AI support widget", "Email support"]},
    "lite": {"support": ["Full support"]},
    "professional": {"support": ["Full support"]},
    "growth": {"support": ["Full support"]},
    "enterprise": {
        "support": [
            "Custom pricing for 10,001+ conversations/month",
            "Dedicated account manager",
            "Custom integrations",
            "SLA guarantees",
            "24/7 premium support",
        ]
    },
}


def _limit(value: int | None, singular: str, plural: str | None = None, unit: str = "") -> str:
    plural = plural or singular
    if value is None:
        return f"Unlimited {plural}"
    return f"{value:,}{unit} {singular if value == 1 else plural}"


def build_feature_strings(tier: str, caps: dict[str, Any]) -> list[str]:
    """Display strings for a plan, generated from its capability values.

    A count of 0 is left out rather than advertised ("0 flows" reads as a defect on a pricing
    page); the plan simply does not list that allowance. None still reads "Unlimited ...".
    """
    # (value, line) pairs: a line is listed only when its allowance is not 0.
    counts: list[tuple[int | None, str]] = [
        (
            caps["max_knowledge_sources"],
            _limit(caps["max_knowledge_sources"], "knowledge source", "knowledge sources"),
        ),
        (
            caps["max_knowledge_mb"],
            (
                "Unlimited storage"
                if caps["max_knowledge_mb"] is None
                else f"{caps['max_knowledge_mb']}MB storage"
            ),
        ),
        (
            caps["max_conversations_per_month"],
            (
                "Unlimited conversations/month"
                if caps["max_conversations_per_month"] is None
                else f"{caps['max_conversations_per_month']:,} conversations/month"
            ),
        ),
        (caps["max_team_members"], _limit(caps["max_team_members"], "team member", "team members")),
        (caps["max_flows"], _limit(caps["max_flows"], "flow", "flows")),
        (
            caps["max_automation_actions"],
            _limit(caps["max_automation_actions"], "automation action", "automation actions"),
        ),
        (
            caps["max_automation_executions_per_month"],
            (
                "Unlimited automation executions/month"
                if caps["max_automation_executions_per_month"] is None
                else f"{caps['max_automation_executions_per_month']:,} automation executions/month"
            ),
        ),
    ]
    features = [line for value, line in counts if value != 0]
    if caps["can_use_ai_chat_automation"]:
        features.append("AI chat automation")
    if caps["can_use_lookup_chains"]:
        features.append("Lookup chains")
    if caps["can_use_webhooks"]:
        per_flow = caps["max_webhooks_per_flow"]
        features.append(
            "Unlimited webhooks per flow"
            if per_flow is None
            else f"Up to {per_flow} webhooks per flow"
        )
    if caps["can_use_url_sources"]:
        features.append("URL scraping")
    if caps["can_access_analytics"]:
        features.append("Analytics dashboard")
    if caps["can_use_sales_close"]:
        features.append("Meeting booking and quotes")
    if caps["can_use_crm_notifications"]:
        features.append("Slack and CRM notifications")
    if caps["can_use_screen_recording"]:
        features.append("Screen recording")
    if caps["can_export_ratings"]:
        features.append("Ratings breakdown and CSV export")
    whatsapp = caps["max_whatsapp_numbers"]
    features.append(
        "WhatsApp (beta): unlimited numbers"
        if whatsapp is None
        else f"WhatsApp (beta): {whatsapp} number{'' if whatsapp == 1 else 's'}"
    )
    features.append(
        "Offerings: unlimited items"
        if caps["max_offerings"] is None
        else f"Offerings: up to {caps['max_offerings']:,} items"
    )
    features.extend(_EXTRAS[tier]["support"])
    return features


# Enterprise pricing per team member per month, in minor units (annual = 10 x monthly), both
# paid by card through a custom provider plan (owner decision 2026-11-08, spec §16).
ENTERPRISE_NGN_KOBO_PER_MEMBER_MONTH = 300_000
ENTERPRISE_USD_CENTS_PER_MEMBER_MONTH = 300

_IDENTITY: dict[str, dict[str, Any]] = {
    "free": {
        "display_name": "Free",
        "description": "Free forever: core AI support on your website and WhatsApp.",
        "monthly_price_kobo": 0,
        "annual_price_kobo": 0,
        "monthly_price_usd_cents": 0,
        "annual_price_usd_cents": 0,
        "sort_order": -1,  # below Trial (0) without renumbering the existing rows
    },
    "trial": {
        "display_name": "Trial",
        "description": "Try Luran with core AI support and starter limits.",
        "monthly_price_kobo": 0,
        "annual_price_kobo": 0,
        "monthly_price_usd_cents": 0,
        "annual_price_usd_cents": 0,
        "sort_order": 0,
    },
    "lite": {
        "display_name": "Lite",
        "description": "For small teams getting started.",
        "monthly_price_kobo": 1_500_000,  # 15,000 naira/month
        "annual_price_kobo": 15_000_000,  # 150,000 naira/year (10 months of monthly)
        "monthly_price_usd_cents": 1500,
        "annual_price_usd_cents": 15000,
        "sort_order": 1,
    },
    "professional": {
        "display_name": "Professional",
        "description": "Advanced features for growing teams",
        "monthly_price_kobo": 4_000_000,  # 40,000 naira/month
        "annual_price_kobo": 40_000_000,  # 400,000 naira/year
        "monthly_price_usd_cents": 4000,
        "annual_price_usd_cents": 40000,
        "sort_order": 2,
    },
    "growth": {
        "display_name": "Growth",
        "description": "Perfect for scaling businesses with growing customer support needs",
        "monthly_price_kobo": 8_000_000,  # 80,000 naira/month
        "annual_price_kobo": 80_000_000,  # 800,000 naira/year
        "monthly_price_usd_cents": 7000,
        "annual_price_usd_cents": 70000,
        "sort_order": 3,
    },
    "enterprise": {
        "display_name": "Enterprise",
        "description": "Custom pricing for high-scale operations (10,001+ conversations a month)",
        "monthly_price_kobo": 0,  # Contact for pricing
        "annual_price_kobo": 0,  # Contact for pricing
        "monthly_price_usd_cents": 0,
        "annual_price_usd_cents": 0,
        "sort_order": 4,
    },
}


def plan_capabilities(tier: str) -> dict[str, Any]:
    """Capability values of a tier (a copy)."""
    return dict(_CAPABILITIES[tier])


def build_plan_rows() -> list[dict[str, Any]]:
    """Every plan row, ready for `SubscriptionPlan(**row)`, in tier order."""
    rows = []
    for tier in TIER_ORDER:
        caps = _CAPABILITIES[tier]
        rows.append(
            {
                "tier": tier,
                **_IDENTITY[tier],
                **caps,
                "features": build_feature_strings(tier, caps),
                "is_active": True,
            }
        )
    return rows
