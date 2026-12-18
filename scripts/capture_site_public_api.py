"""Capture REAL responses of the Site Builder public API (B4) against a RUNNING app + worker.

Writes docs/fe-integration-captures/site-builder-public-api/. Everything quoted in
docs/fe-integration-guide-site-builder-public-api.md is copied from these files; re-run to re-derive.

Local, throwaway infrastructure only (never staging/prod): a Postgres migrated to head, a spare
Redis db, the API with SITE_BUILDER_ENABLED=true, SITES_BASE_DOMAIN, SITE_RENDERER_KEYS,
SITE_RENDERER_RATE_PER_MINUTE=25, SITE_RENDERER_REVALIDATE_URL=http://127.0.0.1:8595/api/revalidate and
a throwaway SITE_PREVIEW_PRIVATE_KEY, AND the Site Builder worker (`arq app.workers.site_builder.WorkerSettings`)
which delivers the purge calls. No model is called: the draft is a real generated spec
(tests/site_builder/fixtures/generated/glow-salon.json) written through the version store.

    python -m tests.fakes.live_stub api --port 8593
    arq app.workers.site_builder.WorkerSettings          # second terminal, same environment
    CAPTURE_API=http://127.0.0.1:8593 PREVIEW_PUBLIC_KEY_FILE=... python scripts/capture_site_public_api.py

The script starts a tiny receiver on 127.0.0.1:8595 that stands in for the renderer's
`/api/revalidate`, so the purge request the worker really sends is captured too. A few captures
seed rows directly (offerings, a suspension, a lapsed plan); each says so in its `note`. Tokens,
keys and secrets are throwaway local values; Authorization headers are replaced by placeholders.
"""

import base64
import json
import os
import re
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "fe-integration-captures" / "site-builder-public-api"
API = os.environ.get("CAPTURE_API", "http://127.0.0.1:8593")
PASSWORD = "Throwaway-Passw0rd!-local"
FIXT = ROOT / "tests" / "site_builder" / "fixtures" / "generated"
S = "/api/v1/sites"
P = "/api/v1/public/sites"
KEY = os.environ.get("RENDERER_KEY", "live-renderer-key-0123456789abcdef-1")
BASE = os.environ.get("SITES_BASE_DOMAIN", "sites.example.test")

OUT.mkdir(parents=True, exist_ok=True)
for old in OUT.glob("*.json"):
    old.unlink()
http = httpx.Client(timeout=60)
_n = {"i": 0}
RECEIVED: list[dict] = []


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        body = self.rfile.read(int(self.headers.get("content-length", 0)))
        RECEIVED.append(
            {
                "path": self.path,
                "authorization": (
                    "Bearer <revalidate-secret-placeholder>"
                    if self.headers.get("authorization", "").startswith("Bearer live-revalidate")
                    else "WRONG"
                ),
                "content_type": self.headers.get("content-type"),
                "body": json.loads(body or b"{}"),
            }
        )
        out = json.dumps(
            {"revalidated": RECEIVED[-1]["body"].get("tags", []), "at": "2026-12-19T00:00:00Z"}
        )
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(out.encode())

    def log_message(self, *a):
        pass


def _redact(text):
    """Keys and tokens here are throwaway local values, but nothing key-shaped is committed."""
    text = re.sub(r"pk_live_[A-Za-z0-9_-]+", "pk_live_<throwaway-local-key>", text)
    return re.sub(r"pt=[A-Za-z0-9_.-]{20,}", "pt=<signed-jwt>", text)


def _write(name, payload):
    _n["i"] += 1
    (OUT / f"{_n['i']:02d}-{name}.json").write_text(
        _redact(json.dumps(payload, indent=2, ensure_ascii=False)) + "\n"
    )
    print(f"{_n['i']:02d} {name}", flush=True)


def record(
    name, method, path, *, token=None, key=None, body=None, headers=None, note="", write=True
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
            request["body"] = body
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


def sql(fn):
    from app.db.session import SessionLocal

    s = SessionLocal()
    try:
        out = fn(s)
        s.commit()
        return out
    finally:
        s.close()


def seed_offerings(tenant_id):
    from app.db.models.offering import (
        Offering,
        OfferingAvailability,
        OfferingImage,
        OfferingKind,
        OfferingPriceMode,
        TenantOfferingsSettings,
    )

    def go(s):
        s.add(
            TenantOfferingsSettings(
                tenant_id=uuid.UUID(tenant_id), enabled=True, currency="NGN", next_seq=3
            )
        )
        s.flush()
        rows = [
            (
                "Signature braids",
                "Knotless braids, medium length",
                25000,
                OfferingAvailability.IN_STOCK,
                1,
            ),
            (
                "Bridal makeup",
                "Trial included on request",
                None,
                OfferingAvailability.ON_REQUEST,
                2,
            ),
        ]
        for name, desc, price, avail, seq in rows:
            o = Offering(
                id=uuid.uuid4(),
                tenant_id=uuid.UUID(tenant_id),
                seq=seq,
                kind=OfferingKind.SERVICE,
                name=name,
                description=desc,
                category="Services",
                price_mode=OfferingPriceMode.FIXED if price else OfferingPriceMode.ON_REQUEST,
                price=price,
                availability=avail,
            )
            s.add(o)
            s.flush()
            if seq == 1:
                s.add(
                    OfferingImage(
                        offering_id=o.id,
                        tenant_id=uuid.UUID(tenant_id),
                        url="https://res.cloudinary.com/demo/image/upload/v1/braids.jpg",
                        cloudinary_public_id="demo/braids",
                        position=0,
                    )
                )

    sql(go)


def set_site(site_id, **fields):
    from app.db.models.site import Site

    def go(s):
        row = s.get(Site, uuid.UUID(site_id))
        for k, v in fields.items():
            setattr(row, k, v)

    sql(go)


def set_tenant_status(tenant_id, status):
    from app.db.models.tenant import Tenant

    def go(s):
        s.get(Tenant, uuid.UUID(tenant_id)).subscription_status = status

    sql(go)


def wait_received(n, timeout=20):
    end = time.time() + timeout
    while time.time() < end and len(RECEIVED) < n:
        time.sleep(0.3)


def main():
    srv = HTTPServer(("127.0.0.1", 8595), Receiver)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    flush_limits()

    tenant, email = make_tenant("a")
    tok = login(email)
    other_tenant, other_email = make_tenant("b")
    other_tok = login(other_email)

    site = record(
        "create-site", "POST", S, token=tok, body={"name": "Glow Beauty Lounge"}, write=False
    ).json()["data"]
    sid, host = site["id"], f"{site['slug']}.{BASE}"
    draft_id = seed_draft(tenant, sid)

    # --- auth and host errors --------------------------------------------------------------------
    record("by-host-no-key", "GET", f"{P}/by-host?host={host}")
    record("by-host-wrong-key", "GET", f"{P}/by-host?host={host}", key="not-the-key")
    record("by-host-invalid-host", "GET", f"{P}/by-host?host=evil.com:8080/path", key=KEY)
    record("by-host-unknown-host", "GET", f"{P}/by-host?host=nobody-here.{BASE}", key=KEY)

    # --- unpublished, publish, published -----------------------------------------------------------
    record(
        "by-host-unpublished",
        "GET",
        f"{P}/by-host?host={host}",
        key=KEY,
        note="The site exists but was never published: 200, spec and bound are null.",
    )
    minted = record(
        "mint-preview-token",
        "POST",
        f"{S}/{sid}/preview-token",
        token=tok,
        body={"path": "/"},
        note="Tenant API (the dashboard). The token in `url` (`pt=`) is a real EdDSA JWT from a throwaway key, replaced here by a placeholder; its decoded header and claims are in the next capture.",
    )
    jwt_token = minted.json()["data"]["url"].split("pt=")[1]

    def _part(i):
        raw = jwt_token.split(".")[i]
        return json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))

    _write(
        "preview-token-decoded",
        {
            "scenario": "preview-token-decoded",
            "note": "The token above, base64-decoded (signature not shown). `exp - iat` is the lifetime in seconds.",
            "header": _part(0),
            "claims": _part(1),
            "lifetime_seconds": _part(1)["exp"] - _part(1)["iat"],
        },
    )
    record("publish", "POST", f"{S}/{sid}/publish", token=tok)
    wait_received(1)
    _write(
        "renderer-received-purge-after-publish",
        {
            "scenario": "renderer-received-purge-after-publish",
            "note": "What the stand-in renderer received from the worker after the publish above.",
            "received": RECEIVED[:1],
        },
    )
    first = record("by-host-published", "GET", f"{P}/by-host?host={host}", key=KEY)
    etag = first.headers["etag"]
    record(
        "by-host-304", "GET", f"{P}/by-host?host={host}", key=KEY, headers={"If-None-Match": etag}
    )
    record(
        "by-host-uppercase-host",
        "GET",
        f"{P}/by-host?host={host.upper()}.",
        key=KEY,
        note="The host is normalised: case and a trailing dot are accepted.",
    )
    record("site-hosts", "GET", f"{P}/{sid}/hosts", key=KEY)
    record("site-hosts-unknown", "GET", f"{P}/{uuid.uuid4()}/hosts", key=KEY)

    # --- bound data -------------------------------------------------------------------------------
    seed_offerings(tenant)
    time.sleep(0.2)
    record(
        "by-host-with-offerings",
        "GET",
        f"{P}/by-host?host={host}",
        key=KEY,
        headers={"If-None-Match": etag},
        note="Two offerings were inserted directly into the DB for this capture. The etag changed, so the If-None-Match above no longer matches: 200 with the new bound data.",
    )
    record(
        "by-host-other-tenant-site-has-no-offerings",
        "POST",
        S,
        token=other_tok,
        body={"name": "Other Shop"},
        write=False,
    )

    # --- versions (editor preview) -----------------------------------------------------------------
    record("version-draft", "GET", f"{P}/{sid}/versions/{draft_id}", key=KEY)
    record("version-not-found", "GET", f"{P}/{sid}/versions/{uuid.uuid4()}", key=KEY)

    # --- preview-token errors ----------------------------------------------------------------------
    record(
        "mint-preview-token-bad-path",
        "POST",
        f"{S}/{sid}/preview-token",
        token=tok,
        body={"path": "//evil.example"},
    )
    record(
        "mint-preview-token-other-tenant",
        "POST",
        f"{S}/{sid}/preview-token",
        token=other_tok,
        body={},
    )

    # --- unpublish then republish ---------------------------------------------------------------------
    record("unpublish", "POST", f"{S}/{sid}/unpublish", token=tok)
    record("by-host-after-unpublish", "GET", f"{P}/by-host?host={host}", key=KEY)
    record("republish", "POST", f"{S}/{sid}/publish", token=tok, write=False)

    # --- plan lapse ---------------------------------------------------------------------------------------
    set_tenant_status(tenant, "canceled")
    set_site(sid, plan_lapsed_at=datetime.now(UTC) - timedelta(days=5))
    record(
        "tenant-site-while-lapsed",
        "GET",
        f"{S}/{sid}",
        token=tok,
        note="Plan lapsed 5 days ago (status set directly in the DB; the sweep normally stamps plan_lapsed_at): the tenant is told when the site goes offline.",
    )
    record(
        "by-host-lapsed-in-grace",
        "GET",
        f"{P}/by-host?host={host}",
        key=KEY,
        note="Inside the 14-day grace period the site is still published.",
    )
    set_site(sid, plan_lapsed_at=datetime.now(UTC) - timedelta(days=15))
    record(
        "by-host-lapsed-offline",
        "GET",
        f"{P}/by-host?host={host}",
        key=KEY,
        note="Past the grace period: suspended with reason plan_lapsed, no spec, no bound.",
    )
    set_tenant_status(tenant, "active")
    record(
        "by-host-reupgraded",
        "GET",
        f"{P}/by-host?host={host}",
        key=KEY,
        note="After the owner re-subscribes the site is live again on the next request.",
    )

    # --- suspension --------------------------------------------------------------------------------------------
    from app.db.models.site import SiteStatus

    set_site(
        sid,
        status=SiteStatus.SUSPENDED,
        suspended_at=datetime(2026, 12, 17, 8, 0, tzinfo=UTC),
        suspended_reason="internal note",
    )
    record(
        "by-host-suspended-abuse",
        "GET",
        f"{P}/by-host?host={host}",
        key=KEY,
        note="Status set directly (the platform-admin takedown endpoint is a later milestone): reason abuse, content withheld.",
    )
    record("version-of-suspended-site", "GET", f"{P}/{sid}/versions/{draft_id}", key=KEY)
    record("mint-preview-token-suspended", "POST", f"{S}/{sid}/preview-token", token=tok, body={})
    set_site(sid, status=SiteStatus.PUBLISHED, suspended_at=None, suspended_reason=None)

    # --- rate limit ----------------------------------------------------------------------------------------------
    flush_limits()
    statuses = []
    last = None
    for _ in range(30):
        last = http.get(
            API + f"{P}/by-host", params={"host": host}, headers={"X-Renderer-Key": KEY}
        )
        statuses.append(last.status_code)
        if last.status_code == 429:
            break
    _write(
        "rate-limited",
        {
            "scenario": "rate-limited",
            "note": f"The API ran with SITE_RENDERER_RATE_PER_MINUTE=25 for this capture (production default 600). Statuses until the limit: {statuses.count(200)} x 200 then 429.",
            "response": {
                "status": last.status_code,
                "headers": {"retry-after": last.headers.get("retry-after")},
                "body": last.json(),
            },
        },
    )

    time.sleep(2)
    _write(
        "renderer-received-all-purges",
        {
            "scenario": "renderer-received-all-purges",
            "note": "Every purge the worker delivered to the stand-in renderer during this run, in order (publish, unpublish, republish). An offering change purges `bound:<siteId>` only when it is committed by the API process, and these offerings were seeded from this script, so that path is NOT LIVE (covered by tests).",
            "received": RECEIVED,
        },
    )
    print("done; purges received:", len(RECEIVED))


if __name__ == "__main__":
    main()
