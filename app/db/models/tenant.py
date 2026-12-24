"""Tenant models for multi-tenant architecture."""

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import JSON, Boolean, DateTime
from sqlalchemy import Enum as SQLEnum
from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from app.db.models.payment import PaymentTransaction
    from app.db.models.processing_job import ProcessingJob


class TenantStatus(str, enum.Enum):
    """Tenant status enum."""

    ACTIVE = "active"
    INACTIVE = "inactive"
    SUSPENDED = "suspended"


class Tenant(Base, UUIDMixin, TimestampMixin):
    """
    Core tenant/product entity representing a product using the AI support platform.

    Examples: weysure, aegiscribe, earn_hub
    """

    __tablename__ = "tenants"

    name: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        index=True,
        nullable=False,
        comment="Unique identifier name (e.g., 'weysure', 'aegiscribe')",
    )
    display_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        comment="Human-readable name (e.g., 'Weysure Insurance')",
    )
    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="Brief description of the product/tenant",
    )
    long_description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="Extended company and support description for hosted support pages",
    )
    support_headline: Mapped[str | None] = mapped_column(
        String(160),
        nullable=True,
        comment="Short hosted-support headline shown on the public support page",
    )
    support_subheadline: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="Supporting hosted-support subheadline shown on the public support page",
    )
    support_hours: Mapped[str | None] = mapped_column(
        String(120),
        nullable=True,
        comment="Business support hours shown on the public support page",
    )
    business_address: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="Street address the owner chose to publish; read by the website builder's map part",
    )
    support_response_time: Mapped[str | None] = mapped_column(
        String(120),
        nullable=True,
        comment="Typical support response-time note shown on the public support page",
    )
    support_footer_note: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="Small hosted-support footer note shown on the public support page",
    )
    is_publicly_listed: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="Whether this tenant should appear in the public business directory",
    )
    is_featured: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        index=True,
        comment="Featured businesses appear first in the public directory",
    )
    category: Mapped[str | None] = mapped_column(
        String(40),
        nullable=True,
        comment="Industry category for public directory filtering — validated against TenantCategory enum at API boundary",
    )
    country_code: Mapped[str | None] = mapped_column(
        String(2),
        nullable=True,
        comment="ISO 3166-1 alpha-2 country of the business, for the Explore location filter",
    )
    region_slug: Mapped[str | None] = mapped_column(
        String(40),
        nullable=True,
        comment="Slug of the business's region/state (catalogue-validated at the API boundary)",
    )
    city_slug: Mapped[str | None] = mapped_column(
        String(60),
        nullable=True,
        comment="Slug of the business's city (catalogue-validated at the API boundary)",
    )
    service_reach: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
        comment="Where the business serves customers: local | nationwide | worldwide (validated at the API boundary; NULL is treated as nationwide for ranking)",
    )
    public_slug: Mapped[str | None] = mapped_column(
        String(50),
        unique=True,
        index=True,
        nullable=True,
        comment="Public support slug used for hosted support pages",
    )
    status: Mapped[TenantStatus] = mapped_column(
        SQLEnum(TenantStatus, name="tenant_status"),
        default=TenantStatus.ACTIVE,
        nullable=False,
        index=True,
    )
    api_key_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        comment="Hashed API key for tenant authentication",
    )

    # Widget Configuration
    widget_primary_color: Mapped[str | None] = mapped_column(
        String(7),
        nullable=True,
        default="#2563eb",
        comment="Primary color for widget (hex format)",
    )
    widget_accent_color: Mapped[str | None] = mapped_column(
        String(7),
        nullable=True,
        default="#10b981",
        comment="Accent color for widget (hex format)",
    )
    widget_logo_url: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        comment="URL to company logo for widget",
    )
    widget_greeting_message: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        default="Hi! How can we help you today?",
        comment="Greeting message shown in widget",
    )
    widget_position: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        default="bottom-right",
        comment="Widget position: bottom-right, bottom-left, top-right, top-left",
    )
    widget_show_unread_badge: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        comment="Show unread message badge on widget button",
    )
    widget_allow_file_upload: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        comment="Allow file uploads in widget chat",
    )
    widget_allow_screen_recording: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        server_default="true",
        comment="Tenant's own on/off for customer screen recordings (grant: TenantCapabilities)",
    )

    # Widget install tracking (set when the public widget config is fetched; hostname only)
    widget_first_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="First time the embedded widget fetched its config from a customer site",
    )
    widget_last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="Last recorded widget config fetch (written at most once per 10 minutes)",
    )
    widget_last_seen_host: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="Hostname (no scheme, port, path or query) of the site that last loaded the widget",
    )

    # Subscription & Trial Tracking
    subscription_tier: Mapped[str] = mapped_column(
        String(50),
        default="trial",
        nullable=False,
        index=True,
        comment="Subscription tier: trial, lite, professional, enterprise",
    )
    subscription_status: Mapped[str] = mapped_column(
        String(50),
        default="trialing",
        nullable=False,
        index=True,
        comment="Status: trialing, active, past_due, canceled, trial_expired",
    )
    billing_cycle: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        comment="Billing cycle: monthly, annual (null for trial)",
    )
    trial_ends_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
        comment="When 30-day trial expires (set on signup)",
    )
    subscription_starts_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="When paid subscription started",
    )
    subscription_ends_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="When subscription ends (canceled or expired)",
    )
    # Dual-currency billing: NULL currency = legacy tenant, treated as NGN
    billing_currency: Mapped[str | None] = mapped_column(
        String(3), nullable=True, comment="NGN or USD; NULL = legacy (NGN)"
    )
    billing_currency_locked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, comment="When the currency became fixed"
    )
    billing_provider: Mapped[str | None] = mapped_column(
        String(20), nullable=True, comment="paystack or flutterwave"
    )
    provider_subscription_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True, comment="Provider-side subscription/plan reference"
    )

    # Relationships
    ai_config: Mapped[Optional["TenantAIConfig"]] = relationship(
        "TenantAIConfig",
        back_populates="tenant",
        uselist=False,
        cascade="all, delete-orphan",
    )
    capabilities: Mapped[Optional["TenantCapabilities"]] = relationship(
        "TenantCapabilities",
        back_populates="tenant",
        uselist=False,
        cascade="all, delete-orphan",
    )
    processing_jobs: Mapped[list["ProcessingJob"]] = relationship(
        "ProcessingJob",
        back_populates="tenant",
        cascade="all, delete-orphan",
    )
    payment_transactions: Mapped[list["PaymentTransaction"]] = relationship(
        "PaymentTransaction",
        back_populates="tenant",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Tenant(id={self.id}, name={self.name}, status={self.status})>"


class TenantAIConfig(Base, UUIDMixin, TimestampMixin):
    """
    AI behavior configuration for each tenant.

    Controls brand voice, allowed/blocked topics, escalation triggers,
    and response generation parameters.
    """

    __tablename__ = "tenant_ai_configs"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
        comment="One config per tenant",
    )

    # Brand Voice Configuration
    brand_voice: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        comment="JSON: {tone, greeting_style, emoji_usage, formality_level}",
    )

    # Topic Control
    allowed_topics: Mapped[list | None] = mapped_column(
        JSON,
        nullable=True,
        comment="Array of allowed topics (null = all topics allowed)",
    )
    blocked_topics: Mapped[list | None] = mapped_column(
        JSON,
        nullable=True,
        comment="Array of topics to avoid",
    )

    # Escalation Configuration
    escalation_keywords: Mapped[list] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        comment="Array of keywords that trigger human escalation",
    )
    # Response Generation Parameters
    max_response_tokens: Mapped[int] = mapped_column(
        Integer,
        default=450,
        nullable=False,
        comment="Maximum tokens for AI response",
    )
    grounding_requirement: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        comment="Whether AI must ground responses in knowledge base",
    )
    grounding_mode: Mapped[str] = mapped_column(
        String(20),
        default="balanced",
        nullable=False,
        comment="Grounding strictness: strict, balanced, flexible",
    )
    low_confidence_action: Mapped[str] = mapped_column(
        String(20),
        default="clarify",
        nullable=False,
        comment="Action when retrieval confidence is low: answer, clarify, escalate, refuse",
    )

    # Voice chat (in-widget). NOT `brand_voice` above — that is AI tone.
    # This is the tenant's own on/off for voice chat plus their chosen
    # ElevenLabs voice. Deliberately here and NOT on TenantCapabilities:
    # capabilities are what the PLATFORM GRANTS, and keeping preference on a
    # separate table means the tenant-facing write path has no reference to
    # the grant at all.
    voice_enabled: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default="true",
        nullable=False,
        comment="Tenant's own on/off for voice chat (grant is TenantCapabilities.can_use_voice)",
    )
    voice_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        comment="Chosen ElevenLabs voice id; null = platform default",
    )

    no_retrieval_action: Mapped[str] = mapped_column(
        String(20),
        default="clarify",
        nullable=False,
        comment="Action when no knowledge is retrieved: answer, clarify, escalate, refuse",
    )
    first_responder: Mapped[str] = mapped_column(
        String(20),
        default="ai",
        server_default="ai",
        nullable=False,
        comment="Who answers first: ai, ai_with_handoff, human (N3)",
    )
    require_email_before_escalation: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="Require capturing customer email before escalating to human support",
    )
    require_name_before_escalation: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="Require capturing customer name before escalating to human support",
    )
    collect_name_before_chat: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="Collect customer name before starting chat",
    )
    collect_email_before_chat: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="Collect customer email before starting chat",
    )

    # Custom Instructions
    custom_instructions: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="Additional prompt instructions specific to this tenant",
    )

    # Relationships
    tenant: Mapped["Tenant"] = relationship(
        "Tenant",
        back_populates="ai_config",
    )

    def __repr__(self) -> str:
        return f"<TenantAIConfig(tenant_id={self.tenant_id}, max_response_tokens={self.max_response_tokens})>"


# tenant_capabilities columns that are NOT copied from the plan: identity, tenant-only grants
# and bookkeeping. Every other column must exist, with the same type, on subscription_plans
# (tests/services/test_plan_capability_parity.py fails when the two tables drift).
TENANT_ONLY_CAPABILITY_FIELDS = frozenset(
    {
        "id",
        "created_at",
        "updated_at",
        "tenant_id",
        "can_create_tickets",
        "can_upload_knowledge",
        "can_use_voice",
        "max_voice_minutes_per_month",
        "override_flags",
    }
)


class TenantCapabilities(Base, UUIDMixin, TimestampMixin):
    """
    Feature flags and usage limits for each tenant.

    Controls what actions the tenant's AI agent can perform and resource limits.
    """

    __tablename__ = "tenant_capabilities"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
        comment="One set of capabilities per tenant",
    )

    # Feature Permissions
    can_create_tickets: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        comment="Can escalate to human support tickets",
    )
    can_access_analytics: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        comment="Can view analytics dashboard",
    )
    can_upload_knowledge: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        comment="Can upload knowledge base documents",
    )

    # Resource Limits
    max_knowledge_mb: Mapped[int | None] = mapped_column(
        Integer,
        default=100,
        nullable=True,
        comment="Maximum knowledge base storage in MB (null = unlimited)",
    )
    max_conversations_per_month: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Monthly conversation limit (null = unlimited)",
    )

    # Combined Knowledge Sources (Files + URLs)
    max_knowledge_sources: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Total knowledge sources: files + URLs combined (null = unlimited)",
    )
    can_use_url_sources: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="Can scrape webpage URLs as knowledge sources",
    )

    # Team Member Limits
    max_team_members: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Maximum team members allowed (null = unlimited)",
    )
    max_automation_actions: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Maximum automation actions allowed (null = unlimited)",
    )
    can_use_voice: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        server_default="false",
        comment="Can use in-widget voice chat",
    )
    can_use_screen_recording: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        server_default="false",
        comment="Customer screen recordings (plan-driven; copied from the plan on every tier sync)",
    )
    max_voice_minutes_per_month: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Monthly voice minutes cap (null = unlimited)",
    )
    max_automation_executions_per_month: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Maximum automation executions allowed per month (null = unlimited)",
    )
    can_use_whatsapp: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        server_default="false",
        comment="Can link WhatsApp numbers (plan-driven; a platform-admin edit is kept as an override)",
    )
    max_whatsapp_numbers: Mapped[int | None] = mapped_column(
        Integer,
        default=0,
        nullable=True,
        server_default="0",
        comment="WhatsApp numbers the tenant may link; plan-driven, null = unlimited "
        "(only usable while can_use_whatsapp is on)",
    )
    max_offerings: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Offerings catalog items the tenant may keep active; plan-driven, null = unlimited",
    )
    max_offering_images: Mapped[int] = mapped_column(
        Integer,
        default=4,
        nullable=False,
        server_default="4",
        comment="Photos per offering item; plan-driven",
    )
    can_use_sales_close: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        server_default="false",
        comment="Sales meeting booking and quotes (plan-driven)",
    )
    can_use_crm_notifications: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        server_default="false",
        comment="Slack and CRM webhook notifications (plan-driven)",
    )
    can_export_ratings: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        server_default="false",
        comment="Admin ratings breakdown and CSV export (plan-driven)",
    )
    can_use_ai_chat_automation: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="Can use automation actions directly from normal AI chat",
    )
    can_use_lookup_chains: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="Can use lookup-first automation chains in AI chat",
    )
    can_use_webhooks: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="Can use webhook/direct API call nodes in flows",
    )
    max_flows: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Maximum flows allowed (null = unlimited)",
    )
    max_webhooks_per_flow: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Maximum webhook nodes allowed per flow (null = unlimited)",
    )
    max_audit_pages_per_crawl: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Max pages an authed audit crawl may scan (null = unlimited)",
    )
    max_audits_per_month: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Max dashboard audits per calendar month (null = unlimited)",
    )
    max_kb_writer_turns_per_month: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Max Knowledge Writer turns per calendar month (null = unlimited)",
    )
    max_sites: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Sites the tenant may keep (any status); plan-driven, null = unlimited",
    )
    max_site_generations_per_month: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="AI site generations per calendar month; plan-driven, null = unlimited",
    )
    max_site_credits_per_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_site_ai_images_per_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_site_edits_per_month: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="AI site edits per calendar month; plan-driven, null = unlimited",
    )
    can_publish_site: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        server_default="false",
        comment="May publish a site to the public internet (plan-driven)",
    )
    can_use_custom_domain: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        server_default="false",
        comment="May attach a custom domain to a site (plan-driven)",
    )
    can_export_site: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        server_default="false",
        comment="May export a site as static code (plan-driven; Release 2)",
    )

    # Override Tracking
    override_flags: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
        default=dict,
        comment="Track manual capability overrides: {field_name: true} to persist through tier upgrades",
    )

    # Relationships
    tenant: Mapped["Tenant"] = relationship(
        "Tenant",
        back_populates="capabilities",
    )

    def __repr__(self) -> str:
        return f"<TenantCapabilities(tenant_id={self.tenant_id}, max_knowledge_mb={self.max_knowledge_mb})>"
