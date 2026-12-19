"""Capture REAL responses of the Site Builder collections API (B5) against a RUNNING app.

Writes docs/fe-integration-captures/site-builder-collections/. Everything quoted in
docs/fe-integration-guide-site-builder-collections.md is copied from these files; re-run to re-derive.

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
OUT = ROOT / "docs" / "fe-integration-captures" / "site-builder-collections"
OUT2 = ROOT / "docs" / "fe-integration-captures" / "site-builder-content-export"
API = os.environ.get("CAPTURE_API", "http://127.0.0.1:8596")
PASSWORD = "Throwaway-Passw0rd!-local"
FIXT = ROOT / "tests" / "site_builder" / "fixtures" / "generated"
S = "/api/v1/sites"
P = "/api/v1/public/sites"
KEY = os.environ.get("RENDERER_KEY", "live-renderer-key-0123456789abcdef-1")
BASE = os.environ.get("SITES_BASE_DOMAIN", "sites.example.test")

for d in (OUT, OUT2):
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("*.json"):
        old.unlink()
http = httpx.Client(timeout=60)
_n = {"i": 0}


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

tenant_id, email = make_tenant("forms")
other_tenant, other_email = make_tenant("other")
flush_limits()
token = login(email)
other_token = login(other_email)

site = http.post(
    API + S, json={"name": "Glow Salon"}, headers={"Authorization": f"Bearer {token}"}
).json()["data"]
seed_draft(tenant_id, site["id"])
published = http.post(
    f"{API}{S}/{site['id']}/publish", headers={"Authorization": f"Bearer {token}"}
).json()["data"]
HOST = f"{published['slug']}.{BASE}"
SID = site["id"]
VISITOR = {"X-Luran-Client-Ip": "203.0.113.50", "X-Luran-Host": HOST}


def submit(name, fields, *, ip="203.0.113.50", key=KEY, host=HOST, note="", body_extra=None, **kw):
    body = {"fields": fields, "startedAt": "2026-12-18T10:14:12Z", "page": "/contact"}
    body.update(body_extra or {})
    hdrs = {"X-Luran-Client-Ip": ip}
    if host:
        hdrs["X-Luran-Host"] = host
    return record(
        name,
        "POST",
        f"{P}/{SID}/collections/enquiry/entries",
        key=key,
        body=body,
        headers=hdrs,
        note=note,
        **kw,
    )


record(
    "templates",
    "GET",
    f"{S}/{SID}/collections/templates",
    token=token,
    note="The ready-made forms to start from.",
)
record(
    "create-form-from-template",
    "POST",
    f"{S}/{SID}/collections",
    token=token,
    body={"template": "enquiry"},
    note="Creates the form `enquiry` with the template's fields.",
)
record(
    "create-form-duplicate-key",
    "POST",
    f"{S}/{SID}/collections",
    token=token,
    body={"template": "enquiry"},
    note="A key is unique per site.",
)
record(
    "create-form-bad-field",
    "POST",
    f"{S}/{SID}/collections",
    token=token,
    body={"key": "bad", "fields": [{"name": "Name", "type": "text", "label": "x"}]},
    note="Field names are lowercase identifiers.",
)
record(
    "create-order-form",
    "POST",
    f"{S}/{SID}/collections",
    token=token,
    body={"template": "order", "retention_days": 90},
    note="An order sheet, kept 90 days.",
)
record(
    "by-host-serves-the-forms",
    "GET",
    f"{P}/by-host?host={HOST}",
    key=KEY,
    note="`bound.collections` is what the renderer builds the form blocks from.",
)
submit(
    "submit-accepted",
    {"name": "Ada Example", "email": "ada@example.com", "message": "Do you do weddings?"},
    note="The only success shape. The entry is stored encrypted.",
)
submit(
    "submit-validation-failed",
    {"name": "", "email": "nope", "extra": "x"},
    note="Codes per field; submitted values are never echoed back.",
)
submit(
    "submit-honeypot-looks-accepted",
    {"name": "Bot", "message": "hi"},
    body_extra={"hp": "http://spam.example"},
    note="Same 202 and body as a real submission; nothing is stored.",
)
submit(
    "submit-unknown-field-at-top-level",
    {"name": "A", "message": "m"},
    body_extra={"surprise": 1},
    note="Unknown request keys are 422.",
)
submit(
    "submit-wrong-host",
    {"name": "A", "message": "m"},
    host="evil.example.com",
    note="The host must be one of the site's hosts.",
)
submit(
    "submit-missing-host",
    {"name": "A", "message": "m"},
    host=None,
    note="X-Luran-Host is required.",
)
submit("submit-bad-renderer-key", {"name": "A", "message": "m"}, key="x" * 40)
record(
    "submit-unknown-form",
    "POST",
    f"{P}/{SID}/collections/missing/entries",
    key=KEY,
    body={"fields": {"name": "A"}},
    headers=VISITOR,
)
big = {"name": "A", "message": "x" * 20000}
submit("submit-too-large", big, note="The body limit is 16 KiB.")
r = http.post(
    f"{API}{P}/{SID}/collections/enquiry/entries",
    content="fields=1",
    headers={"X-Renderer-Key": KEY, **VISITOR},
)
_write(
    "submit-wrong-media-type",
    {
        "scenario": "submit-wrong-media-type",
        "note": "Must be application/json.",
        "request": {
            "method": "POST",
            "path": f"{P}/{SID}/collections/enquiry/entries",
            "headers": {"Content-Type": "application/x-www-form-urlencoded"},
        },
        "response": {"status": r.status_code, "headers": {}, "body": r.json()},
    },
)
for i in range(6):
    last = submit(
        "submit-rate-limited",
        {"name": f"Visitor {i}", "message": "hello there"},
        ip="203.0.113.99",
        write=False,
    )
submit(
    "submit-rate-limited",
    {"name": "Visitor 6", "message": "hello there"},
    ip="203.0.113.99",
    note="The 6th submission in a minute from one visitor (limit 5 a minute).",
)

h = {"token": token}
lst = record("inbox-list", "GET", f"{S}/{SID}/entries", **h, note="Newest first.")
record("inbox-page-1", "GET", f"{S}/{SID}/entries?limit=2", **h, note="limit=2.")
cursor = http.get(
    f"{API}{S}/{SID}/entries?limit=2", headers={"Authorization": f"Bearer {token}"}
).json()["next_cursor"]
record(
    "inbox-page-2",
    "GET",
    f"{S}/{SID}/entries?limit=2&cursor={cursor}",
    **h,
    note="The cursor from page 1.",
)
first = lst.json()["data"][-1]["id"]
record("inbox-get-entry", "GET", f"{S}/{SID}/entries/{first}", **h)
record(
    "inbox-update-status",
    "PATCH",
    f"{S}/{SID}/entries/{first}",
    **h,
    body={"status": "in_progress", "note": "Called her, quote sent"},
)
record("inbox-filter-by-status", "GET", f"{S}/{SID}/entries?status=in_progress", **h)
record(
    "inbox-record-whatsapp-order",
    "POST",
    f"{S}/{SID}/collections/order/entries",
    **h,
    body={
        "fields": {
            "name": "Tunde Example",
            "phone": "+234 800 000 0000",
            "items": "2 trays of puff-puff",
        },
        "source": "whatsapp",
        "note": "Paid by transfer",
    },
    note="An order the owner took on WhatsApp.",
)
record(
    "inbox-record-order-invalid",
    "POST",
    f"{S}/{SID}/collections/order/entries",
    **h,
    body={"fields": {"name": "T"}},
)
record("collections-with-counts", "GET", f"{S}/{SID}/collections", **h)
r = http.get(
    f"{API}{S}/{SID}/collections/enquiry/export", headers={"Authorization": f"Bearer {token}"}
)
_write(
    "export-csv",
    {
        "scenario": "export-csv",
        "note": "Spreadsheet-safe CSV.",
        "request": {"method": "GET", "path": f"{S}/{SID}/collections/enquiry/export"},
        "response": {
            "status": r.status_code,
            "headers": {
                k: v
                for k, v in r.headers.items()
                if k.lower() in ("content-type", "content-disposition", "cache-control")
            },
            "body": r.text,
        },
    },
)
record("export-json", "GET", f"{S}/{SID}/collections/enquiry/export?format=json", **h)
record(
    "other-tenant-cannot-read",
    "GET",
    f"{S}/{SID}/entries",
    token=other_token,
    note="Another tenant's site is 404, as if it did not exist.",
)
record("inbox-delete-entry", "DELETE", f"{S}/{SID}/entries/{first}", **h)
record(
    "form-update",
    "PATCH",
    f"{S}/{SID}/collections/enquiry",
    **h,
    body={"title": "Ask us anything", "retention_days": 30},
)
record(
    "form-delete-with-entries",
    "DELETE",
    f"{S}/{SID}/collections/order",
    **h,
    note="Deletes the form and every entry sent to it.",
)

# --- content export (its own capture folder) -----------------------------------------------------------------


def seed_offering(tenant_id):
    from app.db.models.offering import (
        Offering,
        OfferingImage,
        OfferingAvailability,
        OfferingKind,
        OfferingPriceMode,
        TenantOfferingsSettings,
    )
    from app.db.session import SessionLocal

    s = SessionLocal()
    try:
        tid = uuid.UUID(tenant_id)
        cfg = TenantOfferingsSettings(tenant_id=tid, enabled=True, currency="NGN")
        s.add(cfg)
        s.flush()
        o = Offering(
            tenant_id=tid,
            seq=cfg.next_seq,
            kind=OfferingKind.SERVICE,
            name="Knotless braids",
            description="Neat mid-back braids",
            category="Hair",
            price_mode=OfferingPriceMode.FIXED,
            price=35000,
            availability=OfferingAvailability.IN_STOCK,
        )
        cfg.next_seq += 1
        s.add(o)
        s.flush()
        s.add(
            OfferingImage(
                offering_id=o.id,
                tenant_id=tid,
                url="https://picsum.photos/seed/braids/600",
                cloudinary_public_id="demo/braids",
                position=0,
            )
        )
        s.commit()
    finally:
        s.close()


def lapse_plan(tenant_id, site_id, days_ago):
    from datetime import UTC, datetime, timedelta

    from app.db.models.site import Site
    from app.db.models.tenant import Tenant
    from app.db.session import SessionLocal

    s = SessionLocal()
    try:
        s.get(Tenant, uuid.UUID(tenant_id)).subscription_status = "canceled"
        s.get(Site, uuid.UUID(site_id)).plan_lapsed_at = datetime.now(UTC) - timedelta(
            days=days_ago
        )
        s.commit()
    finally:
        s.close()


seed_offering(tenant_id)
record(
    "export-json",
    "GET",
    f"{S}/{SID}/export?format=json",
    **h,
    out=OUT2,
    note="The owner's own content. The spec and texts are trimmed in the guide; the capture has all of it.",
)
r = http.get(f"{API}{S}/{SID}/export", headers={"Authorization": f"Bearer {token}"})
names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
_write(
    "export-zip",
    {
        "scenario": "export-zip",
        "note": "The default format. Only the file names and sizes are shown.",
        "request": {"method": "GET", "path": f"{S}/{SID}/export"},
        "response": {
            "status": r.status_code,
            "headers": {
                k: v
                for k, v in r.headers.items()
                if k.lower() in ("content-type", "content-disposition", "cache-control")
            },
            "body": {
                "bytes": len(r.content),
                "files": {n: len(zipfile.ZipFile(io.BytesIO(r.content)).read(n)) for n in names},
            },
        },
    },
    OUT2,
)
record("export-other-tenant", "GET", f"{S}/{SID}/export", token=other_token, out=OUT2)
lapse_plan(tenant_id, SID, 5)
record(
    "export-lapsed-within-grace",
    "GET",
    f"{S}/{SID}/export?format=json",
    **h,
    out=OUT2,
    note="SEEDED: the plan was cancelled 5 days ago directly in the database. Still available (grace is 14 days). Body trimmed in the guide.",
)
lapse_plan(tenant_id, SID, 20)
record(
    "export-lapsed-after-grace",
    "GET",
    f"{S}/{SID}/export?format=json",
    **h,
    out=OUT2,
    note="SEEDED: cancelled 20 days ago. The export is refused; nothing was deleted.",
)
print("done")
