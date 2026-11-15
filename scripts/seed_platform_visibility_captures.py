"""Seed a SCRATCH database with fixed fake ids for the platform-admin-visibility captures.

Usage: DATABASE_URL=postgresql://...localhost... python scripts/seed_platform_visibility_captures.py <dir>
Writes two platform-admin tokens (super.tok, plain.tok) into <dir>. Refuses any non-local database.
See docs/captures/platform-admin-visibility/README.md.
"""

import sys
from datetime import UTC, datetime, time, timedelta
from uuid import UUID, uuid4

sys.path.insert(0, ".")
from urllib.parse import urlparse

from app.core.config import settings

if urlparse(settings.DATABASE_URL).hostname not in {"localhost", "127.0.0.1", "::1"}:
    sys.exit("refusing to seed a non-local database")
from app.core.security import create_access_token, get_password_hash
from app.db.models.conversation import ConversationSession, Ticket, TicketStatus
from app.db.models.knowledge import KnowledgeSource, SourceStatus, SourceType
from app.db.models.platform_admin import PlatformAdmin, PlatformAdminRole
from app.db.models.tenant import Tenant, TenantAIConfig
from app.db.models.user import User, UserRole
from app.db.models.whatsapp import WhatsAppConnection
from app.db.session import SessionLocal
from app.services.entitlements import new_tenant_capabilities


def fid(n: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{n:012x}")


db = SessionLocal()
today = datetime.now(UTC).date()


def at(d, h=12):
    return datetime.combine(today - timedelta(days=d), time(h, 0), tzinfo=UTC)


def tenant(n, name, tier, caps=True, override_wa=None):
    t = Tenant(
        id=fid(0xA00 + n),
        name=f"example-{name.lower()}",
        display_name=f"Example Tenant {name}",
        api_key_hash=uuid4().hex,
        subscription_tier=tier,
        subscription_status="active" if tier != "trial" else "trialing",
    )
    db.add(t)
    db.flush()
    db.add(
        TenantAIConfig(
            id=fid(0xB00 + n),
            tenant_id=t.id,
            brand_voice={},
            escalation_keywords=[],
            max_response_tokens=250,
            grounding_requirement=True,
        )
    )
    if caps:
        c = new_tenant_capabilities(db, t.id, tier)
        c.id = fid(0xC00 + n)
        if override_wa is not None:
            c.can_use_whatsapp = override_wa
            c.override_flags = {"can_use_whatsapp": True}
        db.add(c)
    db.flush()
    return t


counter = [0]


def conv(t, d, src="widget"):
    counter[0] += 1
    c = ConversationSession(
        id=fid(0xD000 + counter[0]),
        tenant_id=t.id,
        user_identifier=f"visitor-{counter[0]}",
        source=src,
        created_at=at(d),
    )
    db.add(c)
    db.flush()
    return c


wa_n = [0]


def wa(t, status, mins, reason=None, label=None):
    wa_n[0] += 1
    n = wa_n[0]
    db.add(
        WhatsAppConnection(
            id=fid(0xE00 + n),
            tenant_id=t.id,
            status=status,
            label=label,
            phone_e164="2340000000000",
            phone_hmac=f"{n:064x}",
            session_key=f"fake-session-{n:04d}",
            consent_version="v1",
            consent_accepted_at=datetime.now(UTC),
            last_connected_at=(
                datetime.now(UTC) - timedelta(minutes=mins + 5)
                if status in ("connected", "logged_out")
                else None
            ),
            last_disconnect_at=datetime.now(UTC) - timedelta(minutes=mins) if reason else None,
            last_disconnect_reason=reason,
            created_at=datetime.now(UTC) - timedelta(minutes=mins),
        )
    )
    db.flush()


a = tenant(1, "Alpha", "growth")
b = tenant(2, "Bravo", "lite")
c = tenant(3, "Charlie", "lite", override_wa=False)
d = tenant(4, "Delta", "professional", caps=False)

for day, src in [
    (0, "widget"),
    (0, "whatsapp"),
    (1, "widget"),
    (2, "widget"),
    (2, "explore_browse"),
    (3, "whatsapp"),
    (5, "widget"),
    (9, None),
    (12, "widget"),
    (20, "explore_search"),
    (26, "widget"),
    (33, "widget"),
    (41, "whatsapp"),
    (48, "widget"),
    (75, "widget"),
]:
    conv(a, day, src)
first_b = conv(b, 1, "direct")
for day, src in [(4, "widget"), (15, "widget"), (37, "widget")]:
    conv(b, day, src)

wa(a, "connected", 600, label="Sales line")
wa(a, "connected", 500, label="Support line")
wa(a, "awaiting_pair", 20, label="Second shop")
wa(a, "failed", 10, reason="sidecar_error", label=None)
wa(b, "connected", 300, label="Main number")
wa(b, "logged_out", 120, reason="logged_out", label="Old number")

for i, role, active in [
    (1, UserRole.TENANT_ADMIN, True),
    (2, UserRole.SUPPORT_AGENT, True),
    (3, UserRole.VIEWER, False),
]:
    db.add(
        User(
            id=fid(0xF00 + i),
            email=f"user{i}@example.com",
            hashed_password=get_password_hash("x" * 12),
            full_name=f"Example User {i}",
            role=role,
            tenant_id=a.id,
            is_active=active,
        )
    )
for i, st in enumerate((SourceStatus.ACTIVE, SourceStatus.ACTIVE, SourceStatus.INACTIVE), 1):
    db.add(
        KnowledgeSource(
            id=fid(0x1100 + i),
            tenant_id=a.id,
            name=f"example-doc-{i}",
            source_type=SourceType.FAQ,
            content_hash=f"hash{i}",
            status=st,
        )
    )
sess = db.query(ConversationSession).filter_by(tenant_id=a.id).first()
for i, st in enumerate((TicketStatus.OPEN, TicketStatus.IN_PROGRESS, TicketStatus.RESOLVED), 1):
    db.add(
        Ticket(
            id=fid(0x1200 + i),
            tenant_id=a.id,
            session_id=sess.id,
            ticket_number=f"TKT-EXAMPLE-{i:04d}",
            status=st,
            summary="Example ticket",
        )
    )


def admin(n, role):
    p = PlatformAdmin(
        id=fid(0x1300 + n),
        email=f"admin{n}@example.com",
        hashed_password="x",
        full_name=f"Example Admin {n}",
        role=role,
        is_active=True,
    )
    db.add(p)
    db.flush()
    return create_access_token(
        subject=str(p.id), additional_claims={"role": role.value, "admin_type": "platform_admin"}
    )


open(sys.argv[1] + "/super.tok", "w").write(admin(1, PlatformAdminRole.SUPER_ADMIN))
open(sys.argv[1] + "/plain.tok", "w").write(admin(2, PlatformAdminRole.ADMIN))
db.commit()
print("seeded")
