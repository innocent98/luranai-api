"""Capture REAL responses of the Site Builder abuse gates (B5) against a RUNNING app.

Writes docs/fe-integration-captures/site-builder-abuse-gates/. Everything quoted in
docs/fe-integration-guide-site-builder-abuse-gates.md is copied from these files; re-run to re-derive.
The API must run with SITE_PUBLISH_PER_DAY=4 (so the daily cap can be reached). A second run with
CAPTURE_ONLY_QA=1 against an API started with SITE_QA_GATE=enforce adds the QA capture.

Local, throwaway infrastructure only (never staging/prod): a Postgres migrated to head, a spare
Redis db 15, the API with SITE_BUILDER_ENABLED=true, SITES_BASE_DOMAIN and SITE_RENDERER_KEYS. No
model is called (the draft is a real generated spec) and no renderer is involved: the renderer's
calls are made here with the same headers it sends (`X-Renderer-Key`, `X-Luran-Client-Ip`,
`X-Luran-Host`). All names, emails and phone numbers below are obviously fake placeholders.

    python -m tests.fakes.live_stub api --port 8596
    CAPTURE_API=http://127.0.0.1:8596 python scripts/capture_site_collections.py
"""

import io
import json
import os
import re
import sys
import time
import uuid
import zipfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "fe-integration-captures" / "site-builder-abuse-gates"
OUT2 = OUT
ONLY_QA = bool(os.environ.get("CAPTURE_ONLY_QA"))
API = os.environ.get("CAPTURE_API", "http://127.0.0.1:8596")
PASSWORD = "Throwaway-Passw0rd!-local"
FIXT = ROOT / "tests" / "site_builder" / "fixtures" / "generated"
S = "/api/v1/sites"
P = "/api/v1/public/sites"
KEY = os.environ.get("RENDERER_KEY", "live-renderer-key-0123456789abcdef-1")
BASE = os.environ.get("SITES_BASE_DOMAIN", "sites.example.test")

OUT.mkdir(parents=True, exist_ok=True)
if not ONLY_QA:
    for old in OUT.glob("*.json"):
        old.unlink()
http = httpx.Client(timeout=60)
_n = {"i": 90 if ONLY_QA else 0}


def _redact(text):
    """Keys and tokens here are throwaway local values, but nothing key-shaped is committed."""
    text = re.sub(r"pk_live_[A-Za-z0-9_-]+", "pk_live_<throwaway-local-key>", text)
    return re.sub(r"eyJ[A-Za-z0-9_.-]{20,}", "<jwt-placeholder>", text)


def _shorten(value):
    """Show a very long string as its length (the request really sent it in full)."""
    if isinstance(value, dict):
        return {k: _shorten(v) for k, v in value.items()}
    if isinstance(value, str) and len(value) > 300:
        return f"<{len(value)} characters>"
    return value


def _write(name, payload, out=None):
    _n["i"] += 1
    ((out or OUT) / f"{_n['i']:02d}-{name}.json").write_text(
        _redact(json.dumps(payload, indent=2, ensure_ascii=False)) + "\n"
    )
    print(f"{_n['i']:02d} {name}", flush=True)


def record(
    name,
    method,
    path,
    *,
    token=None,
    key=None,
    body=None,
    headers=None,
    note="",
    write=True,
    out=None,
):
    h = {"Authorization": f"Bearer {token}"} if token else {}
    if key is not None:
        h["X-Renderer-Key"] = key
    h.update(headers or {})
    r = http.request(method, API + path, headers=h, json=body)
    try:
        resp_body = r.json() if r.content else None
    except ValueError:
        resp_body = r.text
    if write:
        shown = {
            k: (
                "<jwt-placeholder>"
                if k == "Authorization"
                else ("<renderer-key-placeholder>" if k == "X-Renderer-Key" and v else v)
            )
            for k, v in h.items()
        }
        request = {"method": method, "path": path, "headers": shown}
        if body is not None:
            request["body"] = _shorten(body)
        keep = ("etag", "cache-control", "vary", "retry-after", "content-type")
        _write(
            name,
            {
                "scenario": name,
                "note": note,
                "request": request,
                "response": {
                    "status": r.status_code,
                    "headers": {k: v for k, v in r.headers.items() if k.lower() in keep},
                    "body": resp_body,
                },
            },
            out,
        )
    return r


def make_tenant(tag, tier="professional"):
    from sqlalchemy import select

    from app.db.models.tenant import Tenant
    from app.db.models.user import UserRole
    from app.db.session import SessionLocal
    from app.schemas.tenant import TenantCreate
    from app.schemas.user import UserCreate
    from app.services.auth_service import AuthService
    from app.services.subscription_service import SubscriptionService
    from app.services.tenant_service import TenantService

    s = SessionLocal()
    try:
        tenant = TenantService(s).create_tenant(
            TenantCreate(name=f"pa_{tag}_{uuid.uuid4().hex[:6]}", display_name=f"Acme {tag} Co")
        )
        email = f"owner-{tag}-{uuid.uuid4().hex[:6]}@example.com"
        AuthService(s).create_user(
            UserCreate(
                email=email,
                full_name=f"{tag} Owner",
                role=UserRole.TENANT_ADMIN,
                password=PASSWORD,
                tenant_id=tenant.id,
            )
        )
        tenant_id = tenant.id
        s.commit()
        row = s.execute(select(Tenant).where(Tenant.id == tenant_id)).scalar_one()
        SubscriptionService(s)._update_capabilities_for_tier(row.id, tier)
        row.subscription_tier = tier
        row.subscription_status = "active"
        s.commit()
    finally:
        s.close()
    return str(tenant_id), email


def login(email):
    for _ in range(8):
        r = http.post(API + "/api/v1/auth/login", json={"email": email, "password": PASSWORD})
        if r.status_code != 429:
            break
        import redis

        url = os.environ["REDIS_URL"]
        assert url.startswith("redis://localhost") and url.endswith("/15"), "throwaway Redis only"
        redis.Redis.from_url(url).flushdb()
        time.sleep(1)
    r.raise_for_status()
    return r.json()["access_token"]


def flush_limits():
    import redis

    url = os.environ["REDIS_URL"]
    assert url.startswith("redis://localhost") and url.endswith("/15"), "throwaway Redis only"
    # only the rate-limit keys: the worker's queue lives in the same db
    r = redis.Redis.from_url(url)
    for k in r.scan_iter("http_*"):
        r.delete(k)


def seed_draft(tenant_id, site_id):
    from sqlalchemy import select

    from app.db.models.site import VersionAuthor, VersionSource
    from app.db.models.user import User
    from app.db.session import SessionLocal
    from app.site_builder.contract import migrate_to_latest
    from app.site_builder.service import SiteService

    s = SessionLocal()
    try:
        user = (
            s.execute(
                select(User).where(User.tenant_id == uuid.UUID(tenant_id)).order_by(User.created_at)
            )
            .scalars()
            .first()
        )
        spec, _from, error = migrate_to_latest(json.loads((FIXT / "glow-salon.json").read_text()))
        assert error is None
        version = SiteService(s).create_version(
            uuid.UUID(tenant_id),
            uuid.UUID(site_id),
            spec,
            author_type=VersionAuthor.AI,
            author_user_id=user.id if user else None,
            source=VersionSource.GENERATE,
            note="Generated from your business details",
        )
        s.commit()
        return str(version.id)
    finally:
        s.close()


# --- scenarios ---------------------------------------------------------------------------------------------


def set_tenant_status(tenant_id, status):
    from app.db.models.tenant import Tenant, TenantStatus
    from app.db.session import SessionLocal

    s = SessionLocal()
    try:
        s.get(Tenant, uuid.UUID(tenant_id)).status = TenantStatus(status)
        s.commit()
    finally:
        s.close()


def set_draft_name(tenant_id, site_id, name=None, tagline=None):
    """A new draft version of the fixture site with a changed identity (what an edit would produce)."""
    from sqlalchemy import select

    from app.db.models.site import VersionAuthor, VersionSource
    from app.db.session import SessionLocal
    from app.site_builder.contract import migrate_to_latest
    from app.site_builder.service import SiteService

    s = SessionLocal()
    try:
        spec, _f, error = migrate_to_latest(json.loads((FIXT / "glow-salon.json").read_text()))
        assert error is None
        if name:
            spec["meta"]["name"] = name
        if tagline:
            spec["meta"]["tagline"] = tagline
        SiteService(s).create_version(
            uuid.UUID(tenant_id),
            uuid.UUID(site_id),
            spec,
            author_type=VersionAuthor.SYSTEM,
            source=VersionSource.DIRECT,
            note="Edited",
        )
        s.commit()
    finally:
        s.close()


def admin_token():
    from app.core.security import create_access_token
    from app.db.models.platform_admin import PlatformAdmin, PlatformAdminRole
    from app.db.session import SessionLocal
    from passlib.context import CryptContext

    s = SessionLocal()
    try:
        a = PlatformAdmin(
            email=f"staff-{uuid.uuid4().hex[:6]}@example.com",
            hashed_password=CryptContext(schemes=["bcrypt"]).hash("x"),
            full_name="Staff Placeholder",
            role=PlatformAdminRole.SUPER_ADMIN,
            is_active=True,
        )
        s.add(a)
        s.commit()
        return create_access_token(
            subject=str(a.id),
            additional_claims={"role": a.role.value, "admin_type": "platform_admin"},
        )
    finally:
        s.close()


def clear_reports():
    """Throwaway database only: the staff list should show this run's reports, not an earlier run's."""
    from sqlalchemy import text

    from app.core.config import settings
    from app.db.session import SessionLocal

    assert settings.DATABASE_URL.rstrip("/").endswith("luran_live"), "throwaway database only"
    s = SessionLocal()
    s.execute(text("DELETE FROM site_reports"))
    s.commit()
    s.close()


clear_reports()
tenant_id, email = make_tenant("gates")
flush_limits()
token = login(email)
H = {"Authorization": f"Bearer {token}"}
h = {"token": token}

if ONLY_QA:
    site = http.post(API + S, json={"name": "Glow Salon"}, headers=H).json()["data"]
    seed_draft(tenant_id, site["id"])
    record(
        "publish-qa-unavailable",
        "POST",
        f"{S}/{site['id']}/publish",
        **h,
        note="The API ran with SITE_QA_GATE=enforce and no QA client wired: fail closed, nothing was published.",
    )
    print("done (qa only)")
    raise SystemExit

# 1. generation refuses an impersonating business name (no job, no model spend)
site = http.post(API + S, json={"name": "Glow Salon"}, headers=H).json()["data"]
SID = site["id"]
brief = json.loads(
    (ROOT / "tests" / "site_builder" / "fixtures" / "briefs" / "glow-salon.json").read_text()
)
brief["business"]["name"] = "PayPal Nigeria Support"
brief["images"] = []  # the fixture links to a placeholder host the API (rightly) refuses
record(
    "generate-brand-refused",
    "POST",
    f"{S}/{SID}/generate",
    **h,
    body={"brief": brief},
    headers={"Idempotency-Key": "capture-brand-0001"},
    note="The brief's business name is the only thing changed.",
)

# 2. the address check uses the same fuzzy matcher
record("slug-check-lookalike", "GET", f"{S}/slug-check?slug=paypa1-login", **h)
record("slug-check-honest", "GET", f"{S}/slug-check?slug=glow-beauty-abuja", **h)

# 3. publish refuses a site that poses as a brand; accepts the honest one
seed_draft(tenant_id, SID)
set_draft_name(tenant_id, SID, name="GTBank Online Loans")
record("publish-brand-refused", "POST", f"{S}/{SID}/publish", **h)
set_draft_name(tenant_id, SID, tagline="Official GTBank customer care line")
record(
    "publish-brand-refused-tagline",
    "POST",
    f"{S}/{SID}/publish",
    **h,
    note="A tagline is running copy: a brand only counts there beside a trust word like 'official'.",
)
set_draft_name(tenant_id, SID, tagline="Pay with Paystack, Flutterwave or bank transfer")
r = record(
    "publish-ok-mentions-a-brand",
    "POST",
    f"{S}/{SID}/publish",
    **h,
    note="Mentioning a payment provider in a tagline is fine.",
)
published = r.json()["data"]
HOST = f"{published['slug']}.{BASE}"

# 4. account state
set_tenant_status(tenant_id, "suspended")
set_draft_name(tenant_id, SID, tagline="Braids and beauty")
record(
    "publish-account-suspended",
    "POST",
    f"{S}/{SID}/publish",
    **h,
    note="SEEDED: the tenant was set to suspended directly in the database; the user's session is still valid.",
)
set_tenant_status(tenant_id, "active")

# 5. the daily publish cap (the API runs with SITE_PUBLISH_PER_DAY=4; attempts so far: 4 incl. refusals)
r = None
for _ in range(3):
    r = http.post(f"{API}{S}/{SID}/publish", headers=H)
    if r.status_code == 429:
        break
record(
    "publish-daily-cap",
    "POST",
    f"{S}/{SID}/publish",
    **h,
    note="The API runs with SITE_PUBLISH_PER_DAY=4 for this capture (production default 40).",
)

# 6. reports
flush_limits()
RPT = "/api/v1/public/site-reports"
record(
    "report-site",
    "POST",
    RPT,
    body={
        "site": f"https://{HOST}/about",
        "reason": "phishing",
        "details": "Asks visitors to type their bank PIN",
    },
)
record(
    "report-unknown-site-same-answer",
    "POST",
    RPT,
    body={"site": "https://no-such-site.sites.example.test/", "reason": "phishing"},
)
record(
    "report-honeypot-looks-accepted",
    "POST",
    RPT,
    body={"site": HOST, "reason": "spam", "hp": "http://x"},
    note="Nothing is stored.",
)
record("report-bad-reason", "POST", RPT, body={"site": HOST, "reason": "i-dislike-it"})
for _ in range(6):
    r = http.post(API + RPT, json={"site": HOST, "reason": "spam"})
    if r.status_code == 429:
        break
record("report-rate-limited", "POST", RPT, body={"site": HOST, "reason": "spam"})
flush_limits()

# 7. staff queue
AT = admin_token()
AH = {"Authorization": f"Bearer {AT}"}
lst = record("staff-list-open-reports", "GET", "/api/v1/platform/site-builder/reports", token=AT)
rid = lst.json()["data"][0]["id"]
record(
    "staff-resolve-report",
    "POST",
    f"/api/v1/platform/site-builder/reports/{rid}/resolve",
    token=AT,
    body={"action": "actioned", "note": "Suspended the site; phishing confirmed."},
)
record(
    "staff-resolve-again",
    "POST",
    f"/api/v1/platform/site-builder/reports/{rid}/resolve",
    token=AT,
    body={"action": "dismissed"},
)
record("staff-reports-needs-staff", "GET", "/api/v1/platform/site-builder/reports", token=token)
print("done")
