"""Response schemas for the platform-admin visibility endpoints.

Conversation counts, per-tenant capability rollups and WhatsApp capacity for the
super-admin dashboard. WhatsApp phone numbers, HMACs and session keys are never part of
any shape here.
"""

from datetime import date, datetime

from pydantic import BaseModel

from app.schemas.tenant import TenantCapabilitiesResponse


class DailyCount(BaseModel):
    date: date
    count: int


class SourceCount(BaseModel):
    source: str
    count: int


class ConversationTotals(BaseModel):
    last_7d: int
    last_30d: int
    last_90d: int
    all_time: int


class TopTenantCount(BaseModel):
    tenant_id: str
    tenant_name: str
    count: int


class ConversationAnalyticsResponse(BaseModel):
    days: int
    generated_at: datetime
    total: int
    previous_period_total: int
    change_pct: float | None
    totals: ConversationTotals
    by_source: list[SourceCount]
    daily: list[DailyCount]
    top_tenants: list[TopTenantCount]


class WhatsAppCapacity(BaseModel):
    max_connections: int
    live: int
    connected: int
    utilization_pct: float
    alert_percent: int
    enabled: bool


class WhatsAppStatusCounts(BaseModel):
    connected: int = 0
    awaiting_pair: int = 0
    connecting: int = 0
    reconnecting: int = 0
    logged_out: int = 0
    failed: int = 0


class _WhatsAppConnectionBase(BaseModel):
    connection_id: str
    label: str | None
    status: str
    ai_enabled: bool
    last_connected_at: datetime | None
    last_disconnect_at: datetime | None
    last_disconnect_reason: str | None
    created_at: datetime


class WhatsAppConnectionItem(_WhatsAppConnectionBase):
    tenant_id: str
    tenant_name: str


class TenantWhatsAppConnectionItem(_WhatsAppConnectionBase):
    """Same as the platform item minus the tenant fields (the tenant is the URL)."""


class WhatsAppAnalyticsResponse(BaseModel):
    generated_at: datetime
    capacity: WhatsAppCapacity
    by_status: WhatsAppStatusCounts
    tenants_with_access: int
    tenants_connected: int
    connections: list[WhatsAppConnectionItem]


class TenantInsightRow(BaseModel):
    tenant_id: str
    conversations_7d: int
    conversations_30d: int
    conversations_90d: int
    conversations_total: int
    conversations_in_window: int
    last_conversation_at: datetime | None
    whatsapp_connected: int
    whatsapp_live: int
    whatsapp_total: int
    whatsapp_limit: int | None
    can_use_whatsapp: bool
    team_members: int
    knowledge_sources: int
    open_tickets: int
    capabilities: TenantCapabilitiesResponse | None
    override_fields: list[str]


class TenantActivityResponse(BaseModel):
    tenant_id: str
    days: int
    total: int
    daily: list[DailyCount]
    by_source: list[SourceCount]
    whatsapp_connections: list[TenantWhatsAppConnectionItem]
