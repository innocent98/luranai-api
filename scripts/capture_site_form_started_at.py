"""Capture REAL responses of the signed `startedAt` on the public form endpoint against a RUNNING app.

Writes docs/fe-integration-captures/site-builder-form-started-at/<mode>-NN-*.json, one set per
`SITE_FORM_STARTED_AT_MODE` the API was started with (CAPTURE_MODE=monitor|enforce). Everything quoted
in docs/fe-integration-guide-site-builder-collections.md section 4a is copied from these files.

Local, throwaway infrastructure only (never staging/prod): a Postgres migrated to head, a spare
Redis db 15, the API with SITE_BUILDER_ENABLED=true, SITES_BASE_DOMAIN and SITE_RENDERER_KEYS. No
model is called (the draft is a real generated spec) and no renderer is involved: the renderer's
calls are made here with the same headers it sends (`X-Renderer-Key`, `X-Luran-Client-Ip`,
`X-Luran-Host`). All names, emails and phone numbers below are obviously fake placeholders.

    SITE_FORM_STARTED_AT_MODE=enforce python -m tests.fakes.live_stub api --port 8596
    CAPTURE_MODE=enforce CAPTURE_API=http://127.0.0.1:8596 python scripts/capture_site_form_started_at.py

Two kinds of request are made. Most are made here with the headers the renderer sends, signing `startedAt`
the way the renderer does (`collections.sign_started_at`). Two go through the REAL renderer when
`CAPTURE_RENDERER` names one (a production build whose RENDERER_KEY equals this script's RENDERER_KEY, behind an
edge that sets X-Real-IP): `GET /_luran/forms/enquiry/start`, then the post. That pair is the proof that the
renderer's JavaScript HMAC and the API's Python HMAC agree. "stored after" is read from the owner's inbox.
"""

import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "fe-integration-captures" / "site-builder-form-started-at"
MODE = os.environ.get("CAPTURE_MODE", "monitor")
RENDERER = os.environ.get("CAPTURE_RENDERER", "")
API = os.environ.get("CAPTURE_API", "http://127.0.0.1:8596")
PASSWORD = "Throwaway-Passw0rd!-local"
FIXT = ROOT / "tests" / "site_builder" / "fixtures" / "generated"
S = "/api/v1/sites"
P = "/api/v1/public/sites"
KEY = os.environ.get("RENDERER_KEY", "live-renderer-key-0123456789abcdef-1")
BASE = os.environ.get("SITES_BASE_DOMAIN", "sites.example.test")

OUT.mkdir(parents=True, exist_ok=True)
for old in OUT.glob(f"{MODE}-*.json"):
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
    ((out or OUT) / f"{MODE}-{_n['i']:02d}-{name}.json").write_text(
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

from datetime import UTC, datetime  # noqa: E402

from app.site_builder import collections as coll  # noqa: E402

tenant_id, email = make_tenant("startedat")
flush_limits()
token = login(email)
site = http.post(
    API + S, json={"name": "Glow Salon"}, headers={"Authorization": f"Bearer {token}"}
).json()["data"]
seed_draft(tenant_id, site["id"])
published = http.post(
    f"{API}{S}/{site['id']}/publish", headers={"Authorization": f"Bearer {token}"}
).json()["data"]
HOST = f"{published['slug']}.{BASE}"
SID = site["id"]
http.post(
    f"{API}{S}/{SID}/collections",
    json={"template": "enquiry"},
    headers={"Authorization": f"Bearer {token}"},
).raise_for_status()
_visitor = {"n": 10}


def stored() -> int:
    r = http.get(f"{API}{S}/{SID}/entries", headers={"Authorization": f"Bearer {token}"})
    return len(r.json()["data"])


def now() -> int:
    return int(datetime.now(UTC).timestamp())


def signed(seconds_ago, *, key=KEY, form="enquiry", site_id=None):
    return coll.sign_started_at(key, site_id or SID, form, now() - seconds_ago)


def submit(name, started_at, *, note, who=None):
    """One submission as the renderer would send it; records the response and the inbox size after it."""
    _visitor["n"] += 1
    before = stored()
    body = {
        "fields": {"name": f"Visitor {_visitor['n']}", "message": "hello there"},
        "page": "/contact",
    }
    if started_at is not None:
        body["startedAt"] = started_at
    r = record(
        name,
        "POST",
        f"{P}/{SID}/collections/enquiry/entries",
        key=KEY,
        body=body,
        headers={"X-Luran-Client-Ip": f"203.0.113.{_visitor['n']}", "X-Luran-Host": HOST},
        note=note,
        write=False,
    )
    after = stored()
    _write(
        name,
        {
            "scenario": name,
            "mode": MODE,
            "note": note,
            "request": {
                "method": "POST",
                "path": f"{P}/{SID}/collections/enquiry/entries",
                "headers": {
                    "X-Renderer-Key": "<renderer-key-placeholder>",
                    "X-Luran-Client-Ip": f"203.0.113.{_visitor['n']}",
                    "X-Luran-Host": HOST,
                },
                "body": body,
            },
            "response": {
                "status": r.status_code,
                "headers": {
                    k: v
                    for k, v in r.headers.items()
                    if k.lower() in ("cache-control", "content-type")
                },
                "body": r.json(),
            },
            "entries_stored_by_this_request": after - before,
        },
    )
    return r


submit("signed-accepted", signed(10), note="Signed 10 seconds ago: a person.")
submit("signed-too-fast", signed(0), note="Signed just now: the same 202, nothing stored.")
submit(
    "legacy-iso-time",
    "2026-01-01T00:00:00Z",
    note="An older renderer's unsigned time. monitor: stored (advisory rule). enforce: same 202, not stored.",
)
submit(
    "no-started-at",
    None,
    note="No startedAt at all. monitor: stored. enforce: same 202, not stored.",
)
good = signed(100)
epoch, mac = good.split(".")
submit(
    "tampered-backdated",
    f"{int(epoch) - 3600}.{mac}",
    note="A bot backdated the signed time by an hour, keeping the mac. monitor: stored and logged. enforce: same 202, not stored.",
)
submit(
    "signed-for-another-form",
    signed(10, form="booking"),
    note="A time signed for a different form key.",
)
submit("signed-too-old", signed(172800), note="Signed 2 days ago (the limit is 24 hours).")
submit(
    "signed-from-the-future",
    signed(-600),
    note="Signed 10 minutes in the future (30 s skew allowed).",
)

if RENDERER:
    # The real renderer, through an edge that sets X-Real-IP. Its JavaScript signs; this API verifies.
    host_h = {"Host": HOST, "Sec-Fetch-Site": "same-origin"}
    before = stored()
    start = http.get(f"{RENDERER}/_luran/forms/enquiry/start", headers=host_h)
    _write(
        "renderer-start",
        {
            "scenario": "renderer-start",
            "mode": MODE,
            "note": "GET on the tenant's own host, made by the form when it appears. Signed by the renderer.",
            "request": {
                "method": "GET",
                "path": "/_luran/forms/enquiry/start",
                "headers": {"Host": HOST, "Sec-Fetch-Site": "same-origin"},
            },
            "response": {
                "status": start.status_code,
                "headers": {
                    k: v
                    for k, v in start.headers.items()
                    if k.lower() in ("cache-control", "content-type", "x-robots-tag")
                },
                "body": start.json(),
            },
        },
    )
    started_at = start.json()["startedAt"]
    immediately = http.post(
        f"{RENDERER}/_luran/forms/enquiry",
        json={
            "fields": {"name": "Renderer fast", "message": "too fast"},
            "startedAt": started_at,
            "page": "/contact",
        },
        headers={**host_h, "Origin": f"http://{HOST}", "Idempotency-Key": "capture-fast-0001"},
    )
    after_fast = stored()
    time.sleep(3)
    late = http.post(
        f"{RENDERER}/_luran/forms/enquiry",
        json={
            "fields": {"name": "Renderer slow", "message": "after three seconds"},
            "startedAt": started_at,
            "page": "/contact",
        },
        headers={**host_h, "Origin": f"http://{HOST}", "Idempotency-Key": "capture-slow-0001"},
    )
    after_late = stored()
    for name, r, n, note in (
        (
            "renderer-submit-too-fast",
            immediately,
            after_fast - before,
            "The renderer's own signed time, sent at once: the API drops it, the visitor sees the usual 202.",
        ),
        (
            "renderer-submit-after-3s",
            late,
            after_late - after_fast,
            "The same signed time, sent 3 seconds later: stored. (Renderer JavaScript HMAC verified by the API's Python.)",
        ),
    ):
        _write(
            name,
            {
                "scenario": name,
                "mode": MODE,
                "note": note,
                "request": {
                    "method": "POST",
                    "path": "/_luran/forms/enquiry",
                    "headers": {"Host": HOST},
                    "body": "<the form's fields, startedAt from the capture above, page>",
                },
                "response": {
                    "status": r.status_code,
                    "headers": {
                        k: v
                        for k, v in r.headers.items()
                        if k.lower() in ("cache-control", "content-type")
                    },
                    "body": r.json(),
                },
                "entries_stored_by_this_request": n,
            },
        )
