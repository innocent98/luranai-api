from fastapi import APIRouter

from app.api.v1.endpoints import (
    account_deletion,
    agent_app,
    agent_ratings,
    analytics,
    api_keys,
    auditor,
    auth,
    automation,
    automation_sandbox,
    chat,
    chat_video,
    company_registration,
    customer_auth,
    customer_conversations,
    customer_engagement,
    customer_explore,
    flows,
    geo,
    health,
    jobs,
    knowledge,
    knowledge_writer,
    leads,
    marketer,
    marketer_auth,
    meetings,
    notifications,
    offerings,
    platform_admin_auth,
    public,
    public_auditor,
    public_channels,
    reviews,
    sales,
    site_accounts,
    site_customers,
    site_checkout,
    site_chat,
    site_collections,
    site_orders,
    site_payments,
    site_shop,
    site_export,
    site_domain_ask,
    site_domains,
    site_public,
    site_reports,
    sites,
    subscription,
    tenant,
    tenant_channels,
    ticket_ratings,
    tickets,
    users,
    voice,
    webhooks,
    websocket,
    whatsapp,
    widget,
)
from app.api.v1.endpoints.platform import analytics as platform_analytics
from app.api.v1.endpoints.platform import audit as platform_audit
from app.api.v1.endpoints.platform import emails as platform_emails
from app.api.v1.endpoints.platform import financials as platform_financials
from app.api.v1.endpoints.platform import health as platform_health
from app.api.v1.endpoints.platform import pricing as platform_pricing
from app.api.v1.endpoints.platform import promotional_grants as platform_promotional_grants
from app.api.v1.endpoints.platform import referrals as platform_referrals
from app.api.v1.endpoints.platform import reviews as platform_reviews
from app.api.v1.endpoints.platform import site_builder as platform_site_builder
from app.api.v1.endpoints.platform import subscriptions as platform_subscriptions
from app.api.v1.endpoints.platform import tenants as platform_tenants
from app.api.v1.endpoints.platform import test_fixtures as platform_test_fixtures
from app.api.v1.endpoints.platform import users as platform_users

api_router = APIRouter()

# Health check endpoint
api_router.include_router(health.router, prefix="/health", tags=["health"])

# Authentication endpoints
api_router.include_router(auth.router, prefix="/auth", tags=["authentication"])

# Platform admin authentication endpoints
api_router.include_router(
    platform_admin_auth.router,
    prefix="/platform/auth",
    tags=["platform-admin-auth"],
)

# Referral-program marketer authentication (separate identity; own cookies)
api_router.include_router(
    marketer_auth.router,
    prefix="/auth/marketer",
    tags=["marketer-auth"],
)

# Referral-program marketer dashboard API (marketer cookie only, read-only)
api_router.include_router(
    marketer.router,
    prefix="/marketer",
    tags=["marketer"],
)

# Company registration endpoints (self-service signup)
api_router.include_router(
    company_registration.router,
    prefix="/auth",
    tags=["registration"],
)

# Account-deletion request/verify/cancel/tenant endpoints (dual-mode: public
# + authed). No prefix — paths already start with /account/... under /api/v1.
api_router.include_router(
    account_deletion.router,
    tags=["account-deletion"],
)

# Customer-facing authentication endpoints
api_router.include_router(
    customer_auth.router,
    prefix="/customer/auth",
    tags=["customer-auth"],
)

# Customer-facing conversation endpoints
api_router.include_router(
    customer_conversations.router,
    prefix="/customer",
    tags=["customer-conversations"],
)

# Customer follow and channels endpoints
api_router.include_router(
    customer_engagement.router,
    prefix="/customer",
    tags=["customer-engagement"],
)

# Customer explore endpoints (personal businesses feed)
api_router.include_router(
    customer_explore.router,
    prefix="/customer/explore",
    tags=["customer-explore"],
)

# Public read-only geo taxonomy (countries, regions, cities)
api_router.include_router(geo.router, prefix="/geo", tags=["geo"])

# User management endpoints (team members)
api_router.include_router(
    users.router,
    prefix="/users",
    tags=["user-management"],
)

# API key management endpoints
api_router.include_router(
    api_keys.router,
    prefix="/api-keys",
    tags=["api-keys"],
)

# Widget configuration endpoints
api_router.include_router(
    widget.router,
    prefix="/widget",
    tags=["widget"],
)

# Public support page and visitor bootstrap endpoints
api_router.include_router(
    public.router,
    prefix="/public",
    tags=["public"],
)

# Public auditor endpoints (no auth, rate-limited)
api_router.include_router(
    public_auditor.router,
    prefix="/public",
    tags=["public-auditor"],
)

# Public channel post permalink (no auth, listed tenants only, off by flag)
api_router.include_router(
    public_channels.router,
    prefix="/public",
    tags=["public-channels"],
)

# Platform admin tenant management endpoints
api_router.include_router(
    platform_tenants.router,
    prefix="/platform/tenants",
    tags=["platform-tenants"],
)

# Platform admin subscription management endpoints
api_router.include_router(
    platform_subscriptions.router,
    prefix="/platform/subscriptions",
    tags=["platform-subscriptions"],
)

# Platform admin analytics endpoints
api_router.include_router(
    platform_analytics.router,
    prefix="/platform/analytics",
    tags=["platform-analytics"],
)

# Platform admin system health endpoints
api_router.include_router(
    platform_health.router,
    prefix="/platform/health",
    tags=["platform-health"],
)

# Platform admin financial reporting endpoints
api_router.include_router(
    platform_financials.router,
    prefix="/platform/financials",
    tags=["platform-financials"],
)

# Platform admin audit log endpoints
api_router.include_router(
    platform_audit.router,
    prefix="/platform/audit",
    tags=["platform-audit"],
)

# Platform admin review & feedback endpoints
api_router.include_router(
    platform_reviews.router,
    prefix="/platform/reviews",
    tags=["platform-reviews"],
)

# Platform admin user management endpoints
api_router.include_router(
    platform_users.router,
    prefix="/platform/users",
    tags=["platform-users"],
)

# Platform admin email campaign endpoints
api_router.include_router(
    platform_emails.router,
    prefix="/platform/emails",
    tags=["platform-emails"],
)

# Platform admin pricing management endpoints
api_router.include_router(
    platform_pricing.router,
    prefix="/platform/pricing",
    tags=["platform-pricing"],
)

# Platform admin promotional grants endpoints
api_router.include_router(
    platform_promotional_grants.router,
    prefix="/platform/promotional-grants",
    tags=["platform: promotional grants"],
)

# Platform admin referral program (marketer onboarding)
api_router.include_router(
    platform_referrals.router,
    prefix="/platform/referrals",
    tags=["platform: referrals"],
)

# Test-only fixture endpoints (env-gated — 404 outside test/local)
api_router.include_router(
    platform_test_fixtures.router,
    prefix="/platform/test-fixtures",
    tags=["platform: test fixtures"],
)

# Tenant self-management endpoints
api_router.include_router(
    tenant.router,
    prefix="/tenant",
    tags=["tenant"],
)

# Tenant channel publishing endpoints
api_router.include_router(
    tenant_channels.router,
    prefix="/tenant/channels",
    tags=["tenant-channels"],
)

# Tenant automation endpoints
api_router.include_router(
    automation.router,
    prefix="/tenant/automation",
    tags=["tenant-automation"],
)

# Automation sandbox endpoints (for testing/demo action integrations)
api_router.include_router(
    automation_sandbox.router,
    prefix="/automation-sandbox",
    tags=["automation-sandbox"],
)

# Subscription management endpoints
api_router.include_router(
    subscription.router,
    prefix="/subscription",
    tags=["subscription"],
)

# Knowledge Writer (AI interview that drafts a knowledge document). Registered BEFORE the generic
# `/knowledge` router so `/knowledge/writer/...` is never matched by a `/knowledge/{...}` path.
api_router.include_router(
    knowledge_writer.router, prefix="/knowledge/writer", tags=["knowledge-writer"]
)

# Knowledge management endpoints
api_router.include_router(knowledge.router, prefix="/knowledge", tags=["knowledge"])

# Chat/conversation endpoints
api_router.include_router(chat.router, prefix="/chat", tags=["chat"])
api_router.include_router(chat_video.router, prefix="/chat", tags=["chat"])

# Voice chat endpoints (ElevenLabs Agents integration)
api_router.include_router(voice.router, prefix="/voice", tags=["voice"])

# Ticket management endpoints
api_router.include_router(tickets.router, prefix="/tickets", tags=["tickets"])
api_router.include_router(ticket_ratings.router, prefix="/tickets", tags=["tickets"])

# Agent Caller mobile app endpoints
api_router.include_router(agent_app.router, prefix="/agent", tags=["agent-app"])
api_router.include_router(agent_ratings.router, prefix="/agent", tags=["agent-app"])

# Flow management endpoints
api_router.include_router(flows.router, prefix="/flows", tags=["flows"])

# Analytics endpoints
api_router.include_router(analytics.router, prefix="/analytics", tags=["analytics"])

# Review and rating endpoints
api_router.include_router(reviews.router, prefix="/reviews", tags=["reviews"])

# Webhook endpoints (Paystack, etc.)
api_router.include_router(webhooks.router, prefix="/webhooks", tags=["webhooks"])

# Job management endpoints (background processing)
api_router.include_router(jobs.router, tags=["jobs"])

# WebSocket endpoints (real-time chat)
api_router.include_router(websocket.router, prefix="/ws", tags=["websocket"])

# Authenticated tenant-dashboard auditor endpoints
api_router.include_router(auditor.router, tags=["auditor"])

# Leads pipeline endpoints
api_router.include_router(leads.router, prefix="/leads", tags=["leads"])

# Sales agent configuration endpoints
api_router.include_router(sales.router, prefix="/sales", tags=["sales"])

# Offerings catalog (products and services the AI sells from)
api_router.include_router(offerings.router, prefix="/offerings", tags=["offerings"])

# Site Builder (tenant API; ships dark behind SITE_BUILDER_ENABLED)
api_router.include_router(sites.router, prefix="/sites", tags=["sites"])
api_router.include_router(sites.buyer_router, prefix="/sites", tags=["sites"])
api_router.include_router(site_chat.router, tags=["site-chat"])
api_router.include_router(site_collections.router, prefix="/sites", tags=["site-collections"])
api_router.include_router(site_payments.router, prefix="/site-payments", tags=["site-payments"])
api_router.include_router(site_shop.router, prefix="/site-payments", tags=["site-payments"])
api_router.include_router(site_orders.router, prefix="/site-orders", tags=["site-orders"])
api_router.include_router(site_customers.router, prefix="/site-customers", tags=["site-customers"])
api_router.include_router(site_export.router, prefix="/sites", tags=["site-export"])
api_router.include_router(site_domains.router, prefix="/sites", tags=["site-domains"])
api_router.include_router(
    site_domain_ask.router, prefix="/internal/site-domains", tags=["site-domains-internal"]
)
# The renderer's read API. Declared with the other `/public` routers; paths never overlap
# (`/public/sites/...`).
api_router.include_router(site_public.router, prefix="/public/sites", tags=["site-builder-public"])
api_router.include_router(
    site_checkout.router, prefix="/public/sites", tags=["site-builder-public"]
)
api_router.include_router(
    site_accounts.router, prefix="/public/sites", tags=["site-builder-public"]
)
api_router.include_router(
    site_checkout.webhook_router, prefix="/public/site-checkout", tags=["site-builder-public"]
)
api_router.include_router(
    site_reports.router, prefix="/public/site-reports", tags=["site-builder-public"]
)
api_router.include_router(
    platform_site_builder.router,
    prefix="/platform/site-builder",
    tags=["platform-site-builder"],
)

# In-app notifications read API (Stage 3 Slice 5c)
api_router.include_router(notifications.router, prefix="/notifications", tags=["notifications"])

# Public widget meeting booking endpoints (Stage 3 Slice 3)
api_router.include_router(meetings.router, prefix="/chat", tags=["meetings"])

# WhatsApp channel (linked-device sidecar) dashboard API
api_router.include_router(whatsapp.router, prefix="/whatsapp", tags=["whatsapp"])
