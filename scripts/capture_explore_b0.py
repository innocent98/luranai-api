"""Capture REAL responses for the Explore B0 location contract (FE integration guide).

Writes docs/fe-integration-captures/explore-b0/NN-slug.json plus 00-index.md. Every payload, status
and error string in docs/fe-integration-guide-explore-b0.md is copied from these files; re-run to
re-derive any claim.

Local, throwaway infrastructure only (never staging/prod). Needs, all started by the operator:
  * Postgres migrated to head (`alembic upgrade head`) and Redis; DATABASE_URL/REDIS_URL in the env
  * the API on CAPTURE_API (default http://127.0.0.1:8100), started with
    BACKEND_CORS_ORIGINS='["https://dashboard.example.com","https://luran-dashboard-git-branch-team.vercel.app"]'
    (a JSON list: the setting is a list[str])

    python scripts/capture_explore_b0.py

The LLM is never called. Bearer tokens are written as placeholders; throwaway passwords are never
written. Seeding: tenant admin and support agent are created through the app's services (company
self-registration emails a verification link and sets no password, so it is not used), the customer
is an active CustomerUser inserted through the app's models and logged in through the real
POST /api/v1/customer/auth/login (its token is the HttpOnly cookie value, sent back as a Bearer).
The login endpoint allows 5 attempts per 10 minutes per IP outside staging/development; this script
clears that one throwaway Redis counter (`*http_auth*`) before each login so it can seed several
users. Nothing else in Redis is touched, so the customer 429 comes from the real limiter.
"""

import json
import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "fe-integration-captures" / "explore-b0"
API = os.environ.get("CAPTURE_API", "http://127.0.0.1:8100")
PASSWORD = "Throwaway-Passw0rd!-local"  # local DB only; never written to a capture
DASHBOARD_ORIGIN = "https://dashboard.example.com"
PREVIEW_ORIGIN = "https://luran-dashboard-git-branch-team.vercel.app"
UNLISTED_ORIGIN = "https://evil.example.org"
KEEP_HEADERS = (
    "content-type",
    "cache-control",
    "etag",
    "retry-after",
    "vary",
    "www-authenticate",
    "access-control-allow-origin",
    "access-control-allow-credentials",
    "access-control-allow-methods",
    "access-control-allow-headers",
    "access-control-max-age",
)


def _assert_local_infrastructure():
    """Abort before anything is deleted, seeded or updated unless every target is local.

    The script clears a Redis counter, inserts rows and runs raw UPDATEs, so a stray
    DATABASE_URL/REDIS_URL pointing at staging or production must never reach it.
    """
    from urllib.parse import urlparse

    local_hosts = {"localhost", "127.0.0.1", "::1"}
    targets = {
        "DATABASE_URL": os.environ.get("DATABASE_URL"),
        "REDIS_URL": os.environ.get("REDIS_URL"),
        "CAPTURE_API": API,
    }
    problems = []
    for name, value in targets.items():
        if not value:
            problems.append(f"{name} is not set")
            continue
        try:
            host = urlparse(value).hostname
        except ValueError:
            host = None
        if host not in local_hosts:
            problems.append(f"{name} host is {host!r}, not localhost/127.0.0.1/[::1]")
    if problems:
        sys.exit(
            "capture_explore_b0.py refuses to run: it writes to the database and Redis and "
            "must only target local throwaway infrastructure.\n  - " + "\n  - ".join(problems)
        )


_assert_local_infrastructure()

OUT.mkdir(parents=True, exist_ok=True)
for old in OUT.glob("*"):
    if old.is_file():
        old.unlink()
_n = {"i": 0}
_index: list[tuple[int, str, str]] = []  # (number, filename, scenario)
_extra_index_notes: list[str] = []


def _write(name, payload, note):
    _n["i"] += 1
    fname = f"{_n['i']:02d}-{name}.json"
    (OUT / fname).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    _index.append((_n["i"], fname, name))
    return fname


def _send(method, path, *, token=None, body=None, headers=None):
    """One request with no cookie jar, so a login never leaks into a later 'no token' call."""
    req_headers = dict(headers or {})
    if token:
        req_headers["Authorization"] = f"Bearer {token}"
    r = httpx.request(method, API + path, headers=req_headers, json=body, timeout=30)
    return r, req_headers


def record(name, method, path, *, token=None, body=None, headers=None, note="", write=True):
    r, req_headers = _send(method, path, token=token, body=body, headers=headers)
    try:
        resp_body = r.json() if r.content else None
    except ValueError:
        resp_body = r.text
    shown = {
        k: ("Bearer <jwt-placeholder>" if k.lower() == "authorization" else v)
        for k, v in req_headers.items()
    }
    resp_headers = {k: v for k, v in r.headers.items() if k.lower() in KEEP_HEADERS}
    if write:
        fname = _write(
            name,
            {
                "scenario": name,
                "note": note,
                "request": {"method": method, "path": path, "headers": shown, "body": body},
                "response": {"status": r.status_code, "headers": resp_headers, "body": resp_body},
            },
            note,
        )
        print(f"{fname}: {r.status_code}")
    return r


def save(name, payload, note=""):
    fname = _write(name, {"scenario": name, "note": note, **payload}, note)
    print(f"{fname}")


def db(sql, **params):
    from sqlalchemy import text

    from app.db.session import SessionLocal

    s = SessionLocal()
    try:
        rows = s.execute(text(sql), params)
        if rows.returns_rows:
            return [dict(r._mapping) for r in rows]
        s.commit()
        return []
    finally:
        s.close()


def reset_login_counter():
    import redis

    r = redis.Redis.from_url(os.environ["REDIS_URL"])
    for key in r.scan_iter("*http_auth*"):
        r.delete(key)


def make_tenant(tag, role):
    from app.db.session import SessionLocal
    from app.schemas.tenant import TenantCreate
    from app.schemas.user import UserCreate
    from app.services.auth_service import AuthService
    from app.services.tenant_service import TenantService

    s = SessionLocal()
    try:
        tenant = TenantService(s).create_tenant(
            TenantCreate(name=f"b0_{tag}_{uuid.uuid4().hex[:6]}", display_name=f"Acme {tag} Co")
        )
        user = AuthService(s).create_user(
            UserCreate(
                email=f"owner-{tag}@example.com",
                full_name=f"{tag} Owner",
                role=role,
                password=PASSWORD,
                tenant_id=tenant.id,
            )
        )
        user.is_active = True
        if hasattr(user, "is_verified"):
            user.is_verified = True
        tenant_id = tenant.id
        s.commit()
    finally:
        s.close()
    return str(tenant_id)


def add_agent(tenant_id, email):
    from app.db.models.user import UserRole
    from app.db.session import SessionLocal
    from app.schemas.user import UserCreate
    from app.services.auth_service import AuthService

    s = SessionLocal()
    try:
        user = AuthService(s).create_user(
            UserCreate(
                email=email,
                full_name="Support Agent",
                role=UserRole.SUPPORT_AGENT,
                password=PASSWORD,
                tenant_id=uuid.UUID(tenant_id),
            )
        )
        user.is_active = True
        if hasattr(user, "is_verified"):
            user.is_verified = True
        s.commit()
    finally:
        s.close()


def tenant_login(email):
    reset_login_counter()
    r = httpx.post(
        API + "/api/v1/auth/login", json={"email": email, "password": PASSWORD}, timeout=30
    )
    r.raise_for_status()
    return r.json()["access_token"]


def make_customer(tag):
    """Active CustomerUser via the app's models, then the real customer login. Returns (id, token)."""
    from app.core.encryption import hash_for_lookup
    from app.core.security import get_password_hash
    from app.db.models.customer_user import CustomerUser
    from app.db.session import SessionLocal

    email = f"customer-{tag}@example.com"
    s = SessionLocal()
    try:
        customer = CustomerUser(
            full_name=f"Customer {tag}",
            email=email,
            email_hash=hash_for_lookup(email),
            hashed_password=get_password_hash(PASSWORD),
            is_active=True,
            email_verified_at=datetime.now(UTC),
        )
        s.add(customer)
        s.commit()
        s.refresh(customer)
        cid = str(customer.id)
    finally:
        s.close()
    reset_login_counter()
    r = httpx.post(
        API + "/api/v1/customer/auth/login", json={"email": email, "password": PASSWORD}, timeout=30
    )
    r.raise_for_status()
    token = r.cookies.get("customer_access_token")
    assert token, "customer login did not set the access cookie"
    return cid, token


PREFS = "/api/v1/customer/explore/preferences"


def main():
    from app.db.models.user import UserRole

    # ------------------------------------------------------------------ seed
    t1 = make_tenant("a", UserRole.TENANT_ADMIN)  # the tenant whose location we edit
    t2 = make_tenant("b", UserRole.TENANT_ADMIN)  # the private directory tenant
    add_agent(t1, "agent-a@example.com")
    admin = tenant_login("owner-a@example.com")
    agent = tenant_login("agent-a@example.com")

    # ------------------------------------------------------------------ geo
    record(
        "geo-countries",
        "GET",
        "/api/v1/geo/countries",
        note="Full body kept here; NG first then A-Z by name. Only NG has_regions true.",
    )
    record("geo-ng-regions", "GET", "/api/v1/geo/places?country=NG")
    record("geo-ng-lagos-cities", "GET", "/api/v1/geo/places?country=NG&region=lagos")
    record(
        "geo-gb-no-regions",
        "GET",
        "/api/v1/geo/places?country=GB",
        note="A country without regions answers 200 with an empty regions list.",
    )
    record(
        "geo-lowercase-country",
        "GET",
        "/api/v1/geo/places?country=ng",
        note="Lowercase country is accepted; the body echoes it upper-cased.",
    )
    record("geo-unknown-country-422", "GET", "/api/v1/geo/places?country=ZZ")
    record("geo-unknown-region-422", "GET", "/api/v1/geo/places?country=NG&region=atlantis")
    record("geo-region-on-gb-422", "GET", "/api/v1/geo/places?country=GB&region=lagos")
    record("geo-missing-country-422", "GET", "/api/v1/geo/places")
    record(
        "geo-if-none-match-304",
        "GET",
        "/api/v1/geo/countries",
        headers={"If-None-Match": '"geo-v1"'},
        note="Conditional request with the current ETag: empty body, same cache headers.",
    )
    for label, origin in (
        ("dashboard-origin", DASHBOARD_ORIGIN),
        ("preview-origin", PREVIEW_ORIGIN),
        ("unlisted-origin", UNLISTED_ORIGIN),
    ):
        record(
            f"geo-cors-get-{label}",
            "GET",
            "/api/v1/geo/countries",
            headers={"Origin": origin},
            note="GET with an Origin header. Body is the same countries list as the first capture.",
        )
        record(
            f"geo-cors-preflight-{label}",
            "OPTIONS",
            "/api/v1/geo/countries",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
            note="Preflight. Listed origins are echoed with credentials true; an unlisted origin gets no "
            "access-control-allow-origin.",
        )

    # ------------------------------------------------------------------ tenant (dashboard)
    tenant_path = "/api/v1/tenant"
    record("tenant-get-before-all-null", "GET", tenant_path, token=admin)
    record(
        "tenant-put-full-location",
        "PUT",
        tenant_path,
        token=admin,
        body={
            "country_code": "NG",
            "region_slug": "lagos",
            "city_slug": "lagos-island",
            "service_reach": "local",
        },
    )
    record(
        "tenant-put-service-reach-only",
        "PUT",
        tenant_path,
        token=admin,
        body={"service_reach": "nationwide"},
        note="Only service_reach sent: place fields unchanged.",
    )
    record(
        "tenant-put-country-change-cascade",
        "PUT",
        tenant_path,
        token=admin,
        body={"country_code": "GH"},
        note="Different country, no region/city sent: both are cleared; service_reach is never cascaded.",
    )
    record(
        "tenant-put-setup-ng-lagos-ikeja",
        "PUT",
        tenant_path,
        token=admin,
        body={"country_code": "NG", "region_slug": "lagos", "city_slug": "ikeja"},
        note="Setup step: put an NG/lagos/ikeja place back before clearing the country.",
    )
    record(
        "tenant-put-country-null",
        "PUT",
        tenant_path,
        token=admin,
        body={"country_code": None},
        note="Country cleared: region and city are cleared with it.",
    )
    record(
        "tenant-put-region-without-country-422",
        "PUT",
        tenant_path,
        token=admin,
        body={"region_slug": "lagos"},
    )
    record(
        "tenant-put-unknown-country-422",
        "PUT",
        tenant_path,
        token=admin,
        body={"country_code": "ZZ"},
    )
    record(
        "tenant-put-unknown-region-422",
        "PUT",
        tenant_path,
        token=admin,
        body={"country_code": "NG", "region_slug": "atlantis"},
    )
    record(
        "tenant-put-region-on-country-without-regions-422",
        "PUT",
        tenant_path,
        token=admin,
        body={"country_code": "GB", "region_slug": "lagos"},
    )
    record(
        "tenant-put-city-without-region-422",
        "PUT",
        tenant_path,
        token=admin,
        body={"country_code": "NG", "city_slug": "ikeja"},
    )
    record(
        "tenant-put-city-in-wrong-region-422",
        "PUT",
        tenant_path,
        token=admin,
        body={"country_code": "NG", "region_slug": "lagos", "city_slug": "umuahia"},
        note="umuahia is an Abia city, not a Lagos one.",
    )
    record(
        "tenant-put-41-char-region-slug-422",
        "PUT",
        tenant_path,
        token=admin,
        body={"country_code": "NG", "region_slug": "a" * 41},
        note="region_slug is capped at 40 characters (native string_too_long).",
    )
    record(
        "tenant-put-bad-service-reach-422",
        "PUT",
        tenant_path,
        token=admin,
        body={"service_reach": "galaxy"},
    )
    record(
        "tenant-put-empty-string-country-422",
        "PUT",
        tenant_path,
        token=admin,
        body={"country_code": ""},
    )
    record(
        "tenant-put-three-letter-country-422",
        "PUT",
        tenant_path,
        token=admin,
        body={"country_code": "NGA"},
    )
    record("tenant-put-unknown-key-422", "PUT", tenant_path, token=admin, body={"country": "NG"})
    record(
        "tenant-put-lowercase-country-200",
        "PUT",
        tenant_path,
        token=admin,
        body={"country_code": "ng"},
        note="Lowercase is upper-cased server-side.",
    )
    record(
        "tenant-put-service-reach-null",
        "PUT",
        tenant_path,
        token=admin,
        body={"service_reach": None},
    )
    record(
        "tenant-put-dashboard-clear-country-all-null",
        "PUT",
        tenant_path,
        token=admin,
        body={"country_code": None, "region_slug": None, "city_slug": None, "service_reach": None},
        note="What the dashboard sends when the user clears the country.",
    )
    record("tenant-support-agent-403", "PUT", tenant_path, token=agent, body={"country_code": "NG"})
    record("tenant-get-support-agent-403", "GET", tenant_path, token=agent)
    record("tenant-put-no-token", "PUT", tenant_path, body={"country_code": "NG"})
    record("tenant-get-no-token", "GET", tenant_path)

    # Stale slugs: the stored place left the taxonomy (set by direct SQL on the throwaway DB).
    db(
        "UPDATE tenants SET country_code='NG', region_slug='old-region', city_slug='old-city', "
        "service_reach='local' WHERE id = :i",
        i=t1,
    )
    record(
        "tenant-get-with-stale-stored-slugs",
        "GET",
        tenant_path,
        token=admin,
        note="Setup by SQL: region_slug 'old-region' and city_slug 'old-city' are not in the taxonomy.",
    )
    record(
        "tenant-put-unrelated-save-with-stale-slugs-200",
        "PUT",
        tenant_path,
        token=admin,
        body={
            "country_code": "NG",
            "region_slug": "old-region",
            "city_slug": "old-city",
            "service_reach": "local",
            "display_name": "Acme a Co (renamed)",
        },
        note="The full four-field body unchanged plus a changed display_name: unchanged place values are "
        "not re-validated, so this is 200.",
    )
    record(
        "tenant-put-city-under-stale-region-422",
        "PUT",
        tenant_path,
        token=admin,
        body={"city_slug": "ikeja"},
        note="A changed child under a stale unchanged parent still fails.",
    )
    record(
        "tenant-put-back-to-valid-place",
        "PUT",
        tenant_path,
        token=admin,
        body={"region_slug": "lagos", "city_slug": "ikeja", "service_reach": "local"},
        note="Moving to a valid place heals the stale values.",
    )

    # ------------------------------------------------------------------ directory (C4)
    db(
        "UPDATE tenants SET public_slug='acme-a-located', is_publicly_listed=TRUE, "
        "status='ACTIVE' WHERE id = :i",
        i=t1,
    )
    db(
        "UPDATE tenants SET public_slug='acme-b-private', is_publicly_listed=FALSE, status='ACTIVE', "
        "country_code='NG', region_slug='lagos', city_slug='ikeja', service_reach='local' WHERE id = :i",
        i=t2,
    )
    cid1, c1 = make_customer("one")
    record(
        "directory-public-businesses",
        "GET",
        "/api/v1/public/businesses",
        note="Tenant A is listed with a stored NG/lagos/ikeja/local place; tenant B is private "
        "(is_publicly_listed false) with the same stored place, which must not leak.",
    )
    record(
        "directory-follow-tenant-a",
        "POST",
        f"/api/v1/customer/follows/{t1}",
        token=c1,
        note="Setup: customer one follows the located tenant through the app's follow endpoint.",
    )
    record(
        "directory-personal-businesses-followed-located",
        "GET",
        "/api/v1/customer/explore/personal-businesses",
        token=c1,
    )

    # ------------------------------------------------------------------ customer (C3)
    record("customer-get-default-unset", "GET", PREFS, token=c1)
    record(
        "customer-put-personalisation-off-on-unset",
        "PUT",
        PREFS,
        token=c1,
        body={"personalisation_enabled": False},
        note="Switch only: location_choice stays unset.",
    )
    record(
        "customer-put-place-ng-lagos",
        "PUT",
        PREFS,
        token=c1,
        body={"location": {"country_code": "NG", "region_slug": "lagos"}},
    )
    record(
        "customer-put-place-ng-lagos-ikeja",
        "PUT",
        PREFS,
        token=c1,
        body={"location": {"country_code": "NG", "region_slug": "lagos", "city_slug": "ikeja"}},
    )
    record(
        "customer-put-country-only",
        "PUT",
        PREFS,
        token=c1,
        body={"location": {"country_code": "GB"}},
    )
    record(
        "customer-put-country-only-hint",
        "PUT",
        PREFS,
        token=c1,
        body={"location": {"country_code": "GB", "source": "hint"}},
    )
    record(
        "customer-put-anywhere",
        "PUT",
        PREFS,
        token=c1,
        body={"location": None},
        note="location null = Anywhere: stored place cleared, location_choice anywhere.",
    )
    record("customer-get-after-anywhere", "GET", PREFS, token=c1)
    record(
        "customer-put-place-after-anywhere",
        "PUT",
        PREFS,
        token=c1,
        body={"location": {"country_code": "NG", "region_slug": "lagos"}},
    )
    record(
        "customer-put-personalisation-on-on-place",
        "PUT",
        PREFS,
        token=c1,
        body={"personalisation_enabled": True},
        note="Switch only: the stored place and location_choice place are kept. (Switch was already off "
        "before the place PUTs; this turns it back on.)",
    )
    record(
        "customer-put-personalisation-off-on-place",
        "PUT",
        PREFS,
        token=c1,
        body={"personalisation_enabled": False},
        note="Switch off on a customer with a place: location kept.",
    )
    record(
        "customer-put-extra-country-name-422",
        "PUT",
        PREFS,
        token=c1,
        body={"location": {"country_code": "NG", "country_name": "Nigeria"}},
        note="Names are response-only.",
    )

    cid2, c2 = make_customer("two")
    record(
        "customer-put-unknown-country-422",
        "PUT",
        PREFS,
        token=c2,
        body={"location": {"country_code": "ZZ"}},
    )
    record(
        "customer-put-unknown-region-422",
        "PUT",
        PREFS,
        token=c2,
        body={"location": {"country_code": "NG", "region_slug": "atlantis"}},
    )
    record(
        "customer-put-location-without-country-422",
        "PUT",
        PREFS,
        token=c2,
        body={"location": {"region_slug": "lagos"}},
    )
    record(
        "customer-put-region-on-country-without-regions-422",
        "PUT",
        PREFS,
        token=c2,
        body={"location": {"country_code": "GB", "region_slug": "lagos"}},
    )
    record(
        "customer-put-city-without-region-422",
        "PUT",
        PREFS,
        token=c2,
        body={"location": {"country_code": "NG", "city_slug": "ikeja"}},
    )
    record(
        "customer-put-city-in-wrong-region-422",
        "PUT",
        PREFS,
        token=c2,
        body={"location": {"country_code": "NG", "region_slug": "lagos", "city_slug": "umuahia"}},
    )
    record(
        "customer-put-three-letter-country-422",
        "PUT",
        PREFS,
        token=c2,
        body={"location": {"country_code": "NGA"}},
    )
    record(
        "customer-put-bad-source-422",
        "PUT",
        PREFS,
        token=c2,
        body={"location": {"country_code": "NG", "source": "gps"}},
    )
    record(
        "customer-put-personalisation-null-422",
        "PUT",
        PREFS,
        token=c2,
        body={"personalisation_enabled": None},
    )
    record(
        "customer-put-personalisation-string-422",
        "PUT",
        PREFS,
        token=c2,
        body={"personalisation_enabled": "yes"},
    )

    cid3, c3 = make_customer("three")
    record("customer-put-empty-body-noop", "PUT", PREFS, token=c3, body={})
    record("customer-put-unknown-top-level-key-422", "PUT", PREFS, token=c3, body={"country": "NG"})
    record(
        "customer-put-lowercase-country-200",
        "PUT",
        PREFS,
        token=c3,
        body={"location": {"country_code": "ng", "region_slug": "lagos"}},
        note="Lowercase country_code is upper-cased.",
    )
    db("UPDATE customer_users SET location_region_slug='old-region' WHERE id = :i", i=cid3)
    record(
        "customer-get-stale-stored-region",
        "GET",
        PREFS,
        token=c3,
        note="Setup by SQL: stored region slug 'old-region' is not in the taxonomy; its name resolves to null.",
    )
    record(
        "customer-put-41-char-region-slug-422",
        "PUT",
        PREFS,
        token=c3,
        body={"location": {"country_code": "NG", "region_slug": "a" * 41}},
        note="region_slug is capped at 40 characters (native string_too_long).",
    )
    record(
        "customer-get-with-tenant-admin-token-401",
        "GET",
        PREFS,
        token=admin,
        note="A tenant-admin bearer token is not a customer credential.",
    )
    record("customer-get-no-token", "GET", PREFS)
    record("customer-put-no-token", "PUT", PREFS, body={"location": None})

    # 429: 11 PUTs in a row for a fresh customer against real Redis.
    cid4, c4 = make_customer("four")
    statuses = []
    for _ in range(10):
        r = record(
            "rate-limit-warmup",
            "PUT",
            PREFS,
            token=c4,
            body={"location": {"country_code": "NG"}},
            write=False,
        )
        statuses.append(r.status_code)
    r = record(
        "customer-put-eleventh-429",
        "PUT",
        PREFS,
        token=c4,
        body={"location": {"country_code": "NG"}},
        note=f"Fresh customer, PUT number 11 inside 60 s. The first 10 PUTs answered {statuses}.",
    )
    _extra_index_notes.append(
        f"Rate limit: the first 10 PUTs for a fresh customer answered {statuses} "
        f"(succeeded: {sum(1 for s in statuses if s == 200)}); the 11th answered {r.status_code}."
    )
    save(
        "customer-get-after-429",
        {
            "request": {
                "method": "GET",
                "path": PREFS,
                "headers": {"Authorization": "Bearer <jwt-placeholder>"},
                "body": None,
            },
            "response": _plain_get(c4),
        },
        "GET is not rate limited: reads still work while writes are throttled.",
    )

    write_index()


def _plain_get(token):
    r, _ = _send("GET", PREFS, token=token)
    return {
        "status": r.status_code,
        "headers": {k: v for k, v in r.headers.items() if k.lower() in KEEP_HEADERS},
        "body": r.json(),
    }


def write_index():
    lines = [
        "# Explore B0 live captures",
        "",
        "Real responses from the running app (throwaway Postgres + Redis, API on :8100 with "
        "`BACKEND_CORS_ORIGINS` = the dashboard origin and one Vercel-preview-style origin). "
        "Regenerate with `python scripts/capture_explore_b0.py`. Bearer tokens are placeholders; "
        "emails are `*@example.com`; ids and slugs are throwaway.",
        "",
        "| # | File | Scenario |",
        "|---|---|---|",
    ]
    for n, fname, scenario in _index:
        lines.append(f"| {n:02d} | `{fname}` | {scenario} |")
    lines += ["", "## Notes", ""]
    lines += [f"- {n}" for n in _extra_index_notes]
    lines.append(
        "- Seeding: tenant admin and support agent through the app's services (company self-registration "
        "sends a verification email and sets no password); customers are active `CustomerUser` rows "
        "logged in through the real customer login; stale-slug and directory-listing setup by direct SQL "
        "on the throwaway database."
    )
    (OUT / "00-index.md").write_text("\n".join(lines) + "\n")
    print("00-index.md")


if __name__ == "__main__":
    main()
