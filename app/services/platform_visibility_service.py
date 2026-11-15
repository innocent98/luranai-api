"""Platform-admin visibility: conversation volume, tenant rollups and WhatsApp capacity.

"A conversation" is one `ConversationSession` row, the same definition as
`PlatformAnalyticsService.get_usage_metrics`. Windows are whole UTC calendar days that end
today (inclusive): a 30-day window is today plus the 29 days before it, so
`totals.last_30d` equals `total` when `days=30` and the `daily` series sums to `total`.

Every list endpoint here runs a handful of GROUP BY queries, never one query per tenant.
"""

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import Date, Select, cast, func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.conversation import ConversationSession, Ticket, TicketStatus
from app.db.models.knowledge import KnowledgeSource, SourceStatus
from app.db.models.tenant import Tenant, TenantCapabilities
from app.db.models.user import User
from app.db.models.whatsapp import LIVE_STATUSES, WhatsAppConnection, WhatsAppStatus
from app.schemas.platform_visibility import (
    ConversationAnalyticsResponse,
    ConversationTotals,
    DailyCount,
    SourceCount,
    TenantActivityResponse,
    TenantInsightRow,
    TenantWhatsAppConnectionItem,
    TopTenantCount,
    WhatsAppAnalyticsResponse,
    WhatsAppCapacity,
    WhatsAppConnectionItem,
    WhatsAppStatusCounts,
)
from app.schemas.tenant import TenantCapabilitiesResponse

TOP_TENANTS_LIMIT = 10
MAX_CONNECTIONS_LISTED = 200
MAX_TENANTS_LISTED = 1000
UNKNOWN_SOURCE = "unknown"

# Tickets nobody has resolved or closed yet.
UNRESOLVED_TICKET_STATUSES = (TicketStatus.OPEN, TicketStatus.IN_PROGRESS, TicketStatus.MISSED)


class TenantNotFoundError(Exception):
    """The tenant id does not exist."""


class _Window:
    """UTC calendar-day windows anchored on `now`."""

    def __init__(self, now: datetime):
        self.now = now
        self.end = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=UTC)

    def start(self, days: int) -> datetime:
        return self.end - timedelta(days=days)


def _utc(value: datetime | None) -> datetime | None:
    """Always serialize instants in UTC, whatever offset the database session returned."""
    return value.astimezone(UTC) if value is not None else None


def _day(column):
    """The UTC calendar date of a timestamptz column."""
    return cast(func.timezone("UTC", column), Date)


class PlatformVisibilityService:
    def __init__(self, db: Session, now: datetime | None = None):
        self.db = db
        self._window = _Window(now or datetime.now(UTC))

    # ------------------------------------------------------------------ conversations

    def conversation_analytics(self, days: int) -> ConversationAnalyticsResponse:
        w = self._window
        cs = ConversationSession
        start, prev_start = w.start(days), w.start(days * 2)

        def in_range(lo: datetime):
            return (cs.created_at >= lo) & (cs.created_at < w.end)

        row = self.db.execute(
            select(
                func.count(cs.id).filter(in_range(w.start(7))),
                func.count(cs.id).filter(in_range(w.start(30))),
                func.count(cs.id).filter(in_range(w.start(90))),
                func.count(cs.id),
                func.count(cs.id).filter(in_range(start)),
                func.count(cs.id).filter((cs.created_at >= prev_start) & (cs.created_at < start)),
            )
        ).one()
        last_7d, last_30d, last_90d, all_time, total, previous = (int(v) for v in row)

        change_pct = round((total - previous) * 100 / previous, 1) if previous else None

        top_rows = self.db.execute(
            select(
                cs.tenant_id,
                func.coalesce(Tenant.display_name, Tenant.name),
                func.count(cs.id).label("n"),
            )
            .join(Tenant, Tenant.id == cs.tenant_id)
            .where(in_range(start))
            .group_by(cs.tenant_id, Tenant.display_name, Tenant.name)
            .order_by(func.count(cs.id).desc(), Tenant.name)
            .limit(TOP_TENANTS_LIMIT)
        ).all()

        return ConversationAnalyticsResponse(
            days=days,
            generated_at=w.now,
            total=total,
            previous_period_total=previous,
            change_pct=change_pct,
            totals=ConversationTotals(
                last_7d=last_7d, last_30d=last_30d, last_90d=last_90d, all_time=all_time
            ),
            by_source=self._by_source(in_range(start)),
            daily=self._daily(in_range(start), days),
            top_tenants=[
                TopTenantCount(tenant_id=str(tid), tenant_name=name, count=int(n))
                for tid, name, n in top_rows
            ],
        )

    def _by_source(self, *conditions) -> list[SourceCount]:
        source = func.coalesce(ConversationSession.source, UNKNOWN_SOURCE)
        rows = self.db.execute(
            select(source, func.count(ConversationSession.id))
            .where(*conditions)
            .group_by(source)
            .order_by(func.count(ConversationSession.id).desc(), source)
        ).all()
        return [SourceCount(source=s, count=int(n)) for s, n in rows]

    def _daily(self, condition, days: int) -> list[DailyCount]:
        """One entry per UTC day in the window, oldest first, zero-filled."""
        day = _day(ConversationSession.created_at)
        counts: dict[date, int] = {
            d: int(n)
            for d, n in self.db.execute(
                select(day, func.count(ConversationSession.id)).where(condition).group_by(day)
            ).all()
        }
        first = self._window.start(days).date()
        return [
            DailyCount(
                date=first + timedelta(days=i), count=counts.get(first + timedelta(days=i), 0)
            )
            for i in range(days)
        ]

    # --------------------------------------------------------------------- whatsapp

    def whatsapp_analytics(self) -> WhatsAppAnalyticsResponse:
        by_status = self._whatsapp_status_counts()
        live = sum(getattr(by_status, s) for s in LIVE_STATUSES)
        limit = settings.WHATSAPP_MAX_CONNECTIONS

        with_access = self.db.execute(
            select(func.count(TenantCapabilities.id)).where(
                TenantCapabilities.can_use_whatsapp.is_(True)
            )
        ).scalar_one()
        tenants_connected = self.db.execute(
            select(func.count(func.distinct(WhatsAppConnection.tenant_id))).where(
                WhatsAppConnection.status == WhatsAppStatus.CONNECTED.value
            )
        ).scalar_one()

        rows = self.db.execute(
            select(WhatsAppConnection, func.coalesce(Tenant.display_name, Tenant.name))
            .join(Tenant, Tenant.id == WhatsAppConnection.tenant_id)
            .order_by(WhatsAppConnection.created_at.desc(), WhatsAppConnection.id)
            .limit(MAX_CONNECTIONS_LISTED)
        ).all()

        return WhatsAppAnalyticsResponse(
            generated_at=self._window.now,
            capacity=WhatsAppCapacity(
                max_connections=limit,
                live=live,
                connected=by_status.connected,
                utilization_pct=round(live * 100 / limit, 1) if limit > 0 else 0.0,
                alert_percent=settings.WHATSAPP_CAPACITY_ALERT_PERCENT,
                enabled=settings.WHATSAPP_ENABLED,
            ),
            by_status=by_status,
            tenants_with_access=int(with_access),
            tenants_connected=int(tenants_connected),
            connections=[
                WhatsAppConnectionItem(
                    **_connection_fields(conn), tenant_id=str(conn.tenant_id), tenant_name=name
                )
                for conn, name in rows
            ],
        )

    def _whatsapp_status_counts(self) -> WhatsAppStatusCounts:
        rows = self.db.execute(
            select(WhatsAppConnection.status, func.count(WhatsAppConnection.id)).group_by(
                WhatsAppConnection.status
            )
        ).all()
        known = {s.value for s in WhatsAppStatus}
        return WhatsAppStatusCounts(**{s: int(n) for s, n in rows if s in known})

    # ---------------------------------------------------------------------- tenants

    def tenant_insights(self, days: int) -> list[TenantInsightRow]:
        w = self._window
        cs = ConversationSession
        start = w.start(days)

        def in_range(lo: datetime):
            return (cs.created_at >= lo) & (cs.created_at < w.end)

        tenant_rows = self.db.execute(
            select(Tenant.id, TenantCapabilities)
            .outerjoin(TenantCapabilities, TenantCapabilities.tenant_id == Tenant.id)
            .order_by(Tenant.created_at.desc(), Tenant.id)
            .limit(MAX_TENANTS_LISTED)
        ).all()
        ids = [tid for tid, _ in tenant_rows]
        if not ids:
            return []

        conv = {
            tid: (c7, c30, c90, total, in_window, last)
            for tid, c7, c30, c90, total, in_window, last in self.db.execute(
                select(
                    cs.tenant_id,
                    func.count(cs.id).filter(in_range(w.start(7))),
                    func.count(cs.id).filter(in_range(w.start(30))),
                    func.count(cs.id).filter(in_range(w.start(90))),
                    func.count(cs.id),
                    func.count(cs.id).filter(in_range(start)),
                    func.max(cs.created_at),
                )
                .where(cs.tenant_id.in_(ids))
                .group_by(cs.tenant_id)
            ).all()
        }

        wa: dict[UUID, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for tid, status, n in self.db.execute(
            select(
                WhatsAppConnection.tenant_id,
                WhatsAppConnection.status,
                func.count(WhatsAppConnection.id),
            )
            .where(WhatsAppConnection.tenant_id.in_(ids))
            .group_by(WhatsAppConnection.tenant_id, WhatsAppConnection.status)
        ).all():
            wa[tid][status] = int(n)

        team = self._count_by_tenant(
            select(User.tenant_id, func.count(User.id))
            .where(User.tenant_id.in_(ids), User.is_active.is_(True))
            .group_by(User.tenant_id)
        )
        knowledge = self._count_by_tenant(
            select(KnowledgeSource.tenant_id, func.count(KnowledgeSource.id))
            .where(
                KnowledgeSource.tenant_id.in_(ids), KnowledgeSource.status == SourceStatus.ACTIVE
            )
            .group_by(KnowledgeSource.tenant_id)
        )
        tickets = self._count_by_tenant(
            select(Ticket.tenant_id, func.count(Ticket.id))
            .where(Ticket.tenant_id.in_(ids), Ticket.status.in_(UNRESOLVED_TICKET_STATUSES))
            .group_by(Ticket.tenant_id)
        )

        result: list[TenantInsightRow] = []
        for tid, caps in tenant_rows:
            c7, c30, c90, total, in_window, last = conv.get(tid, (0, 0, 0, 0, 0, None))
            statuses = wa.get(tid, {})
            result.append(
                TenantInsightRow(
                    tenant_id=str(tid),
                    conversations_7d=int(c7),
                    conversations_30d=int(c30),
                    conversations_90d=int(c90),
                    conversations_total=int(total),
                    conversations_in_window=int(in_window),
                    last_conversation_at=_utc(last),
                    whatsapp_connected=statuses.get(WhatsAppStatus.CONNECTED.value, 0),
                    whatsapp_live=sum(statuses.get(s, 0) for s in LIVE_STATUSES),
                    whatsapp_total=sum(statuses.values()),
                    whatsapp_limit=caps.max_whatsapp_numbers if caps else None,
                    can_use_whatsapp=bool(caps and caps.can_use_whatsapp),
                    team_members=team.get(tid, 0),
                    knowledge_sources=knowledge.get(tid, 0),
                    open_tickets=tickets.get(tid, 0),
                    capabilities=(
                        TenantCapabilitiesResponse.model_validate(caps) if caps else None
                    ),
                    override_fields=(
                        sorted(k for k, v in (caps.override_flags or {}).items() if v)
                        if caps
                        else []
                    ),
                )
            )
        return result

    def _count_by_tenant(self, query: Select) -> dict[UUID, int]:
        return {tid: int(n) for tid, n in self.db.execute(query).all()}

    def tenant_activity(self, tenant_id: UUID, days: int) -> TenantActivityResponse:
        if self.db.execute(select(Tenant.id).where(Tenant.id == tenant_id)).first() is None:
            raise TenantNotFoundError(str(tenant_id))

        w = self._window
        cs = ConversationSession
        in_window = (
            (cs.tenant_id == tenant_id) & (cs.created_at >= w.start(days)) & (cs.created_at < w.end)
        )
        total = self.db.execute(select(func.count(cs.id)).where(in_window)).scalar_one()
        conns = (
            self.db.execute(
                select(WhatsAppConnection)
                .where(WhatsAppConnection.tenant_id == tenant_id)
                .order_by(WhatsAppConnection.created_at.desc(), WhatsAppConnection.id)
                .limit(MAX_CONNECTIONS_LISTED)
            )
            .scalars()
            .all()
        )
        return TenantActivityResponse(
            tenant_id=str(tenant_id),
            days=days,
            total=int(total),
            daily=self._daily(in_window, days),
            by_source=self._by_source(in_window),
            whatsapp_connections=[
                TenantWhatsAppConnectionItem(**_connection_fields(c)) for c in conns
            ],
        )


def _connection_fields(conn: WhatsAppConnection) -> dict:
    """The only WhatsApp columns an admin may see: never the phone, HMACs or session key."""
    return {
        "connection_id": str(conn.id),
        "label": conn.label,
        "status": conn.status,
        "ai_enabled": conn.ai_enabled,
        "last_connected_at": _utc(conn.last_connected_at),
        "last_disconnect_at": _utc(conn.last_disconnect_at),
        "last_disconnect_reason": conn.last_disconnect_reason,
        "created_at": _utc(conn.created_at),
    }
