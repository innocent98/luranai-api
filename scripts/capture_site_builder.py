"""Capture REAL responses of the Site Builder core API (B1) against a RUNNING app.

Writes docs/fe-integration-captures/site-builder-core/. Everything quoted in
docs/fe-integration-guide-site-builder-core.md is copied from these files; re-run to re-derive.

Local, throwaway infrastructure only (never staging/prod): a Postgres migrated to head
(`alembic upgrade head`), Redis (use a spare db number), and the API started with
SITE_BUILDER_ENABLED=true:

    python -m tests.fakes.live_stub api --port 8592
    CAPTURE_API=http://127.0.0.1:8592 python scripts/capture_site_builder.py
    # then restart the API with SITE_BUILDER_ENABLED=false and append the kill-switch captures:
    CAPTURE_DISABLED=1 CAPTURE_API=http://127.0.0.1:8592 python scripts/capture_site_builder.py

There is no endpoint that accepts an arbitrary spec in B1 (generation and editing arrive in B2/B3),
so the script writes versions through `SiteService.create_version`, exactly as those services will;
each capture that depends on it says so in its `note`. Authorization headers are replaced by
placeholders and throwaway passwords are never written.
"""

import json
import os
import sys
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "fe-integration-captures" / "site-builder-core"
API = os.environ.get("CAPTURE_API", "http://127.0.0.1:8592")
PASSWORD = "Throwaway-Passw0rd!-local"  # local DB only; never written to a capture
ADMIN_PASSWORD = "Throwaway-Admin-Passw0rd!-local"

ONLY_DISABLED = os.environ.get("CAPTURE_DISABLED") == "1"  # run against an API with the flag OFF
OUT.mkdir(parents=True, exist_ok=True)
if not ONLY_DISABLED:
    for old in OUT.glob("*.json"):
        old.unlink()
http = httpx.Client(timeout=60)
_n = {"i": len(list(OUT.glob("*.json"))) if ONLY_DISABLED else 0}
S = "/api/v1/sites"

SPEC = {
    "schema_version": 1,
    "slug": "ignored-the-platform-stamps-the-real-one",
    "meta": {"name": "Placeholder Salon", "locale": "en", "currency": "NGN"},
    "pages": [{"id": "home", "slug": "", "title": "Home", "sections": []}],
}


def _write(name, payload):
    _n["i"] += 1
    (OUT / f"{_n['i']:02d}-{name}.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    )
    print(f"{_n['i']:02d} {name}")


def record(name, method, path, *, token=None, body=None, params=None, note="", client=None):
    """Call the API and save the exact exchange."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    r = (client or http).request(method, API + path, headers=headers, json=body, params=params)
    try:
        resp_body = r.json() if r.content else None
    except ValueError:
        resp_body = r.text
    request = {
        "method": method,
        "path": path + (("?" + str(httpx.QueryParams(params))) if params else ""),
        "headers": {"Authorization": "Bearer <jwt-placeholder>"} if token else {},
    }
    if body is not None:
        request["body"] = body
    _write(
        name,
        {
            "scenario": name,
            "note": note,
            "request": request,
            "response": {"status": r.status_code, "body": resp_body},
        },
    )
    return r


def make_tenant(tag, tier, role="tenant_admin"):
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
            TenantCreate(name=f"sb_{tag}_{uuid.uuid4().hex[:6]}", display_name=f"Acme {tag} Co")
        )
        email = f"owner-{tag}-{uuid.uuid4().hex[:6]}@example.com"
        AuthService(s).create_user(
            UserCreate(
                email=email,
                full_name=f"{tag} Owner",
                role=UserRole(role),
                password=PASSWORD,
                tenant_id=tenant.id,
            )
        )
        tenant_id = tenant.id
        s.commit()
        if tier != "trial":
            row = s.execute(select(Tenant).where(Tenant.id == tenant_id)).scalar_one()
            SubscriptionService(s)._update_capabilities_for_tier(row.id, tier)
            row.subscription_tier = tier
            row.subscription_status = "active"
            s.commit()
    finally:
        s.close()
    return str(tenant_id), email


def make_viewer(tenant_id):
    from app.db.models.user import UserRole
    from app.db.session import SessionLocal
    from app.schemas.user import UserCreate
    from app.services.auth_service import AuthService

    s = SessionLocal()
    try:
        email = f"viewer-{uuid.uuid4().hex[:6]}@example.com"
        AuthService(s).create_user(
            UserCreate(
                email=email,
                full_name="Viewer",
                role=UserRole.VIEWER,
                password=PASSWORD,
                tenant_id=uuid.UUID(tenant_id),
            )
        )
        s.commit()
        return email
    finally:
        s.close()


def login(email):
    r = http.post(API + "/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    r.raise_for_status()
    return r.json()["access_token"]


def write_version(tenant_id, site_id, name):
    """What the generator/editor will do in B2/B3: the one writer of site_versions."""
    from app.db.models.site import VersionAuthor, VersionSource
    from app.db.session import SessionLocal
    from app.site_builder.service import SiteService

    s = SessionLocal()
    try:
        spec = {**SPEC, "meta": {**SPEC["meta"], "name": name}}
        v = SiteService(s).create_version(
            uuid.UUID(tenant_id),
            uuid.UUID(site_id),
            spec,
            author_type=VersionAuthor.AI,
            source=VersionSource.GENERATE,
            summary=f"Generated {name}",
        )
        s.commit()
        return str(v.id)
    finally:
        s.close()


def seed_job(tenant_id):
    """A succeeded generation in the credits ledger (what B2's worker will record)."""
    from decimal import Decimal

    from app.db.models.site import SiteJobKind
    from app.db.models.tenant import Tenant
    from app.db.session import SessionLocal
    from app.services.entitlements import get_entitlements
    from app.site_builder import ledger

    s = SessionLocal()
    try:
        tenant = s.get(Tenant, uuid.UUID(tenant_id))
        job, _ = ledger.reserve_job(
            s,
            get_entitlements(tenant, s),
            SiteJobKind.GENERATE,
            site_id=None,
            user_id=None,
            idempotency_key="capture-1",
        )
        ledger.record_success(
            s,
            job,
            provider="openai",
            model="capture-model",
            input_tokens=3200,
            output_tokens=5100,
            reasoning_tokens=900,
            cost_usd=Decimal("0.0034"),
            latency_ms=27600,
            result_version_id=None,
        )
        s.commit()
    finally:
        s.close()


def main_disabled():
    """The kill switch: with SITE_BUILDER_ENABLED=false every route answers 503, before auth."""
    record(
        "kill-switch-off-list",
        "GET",
        S,
        note="API started with SITE_BUILDER_ENABLED=false. No token needed to see it.",
    )
    record("kill-switch-off-create", "POST", S, body={"name": "x"}, note="Same API, flag off.")


def main():
    if ONLY_DISABLED:
        return main_disabled()
    from scripts.seed_data import create_subscription_plans

    from app.db.session import SessionLocal

    s = SessionLocal()
    create_subscription_plans(s)
    s.close()

    pro_tenant, pro_email = make_tenant("pro", "professional")
    pro = login(pro_email)
    viewer = login(make_viewer(pro_tenant))
    free_tenant, free_email = make_tenant("free", "free")
    free = login(free_email)
    other_tenant, other_email = make_tenant("other", "professional")
    other = login(other_email)

    record("list-unauthenticated", "GET", S, note="No token.")
    record("usage-professional", "GET", S + "/usage", token=pro, note="Fresh Professional tenant.")
    record("usage-free", "GET", S + "/usage", token=free, note="Free: one draft, cannot publish.")
    record("list-empty", "GET", S, token=pro)

    # --- slug rules ---------------------------------------------------------------------------
    record(
        "slug-check-available", "GET", S + "/slug-check", token=pro, params={"slug": "Fresh-Cuts"}
    )
    record(
        "slug-check-reserved",
        "GET",
        S + "/slug-check",
        token=pro,
        params={"slug": "admin"},
        note="A reserved word answers exactly like an address that is in use: `unavailable`.",
    )
    record("slug-check-invalid", "GET", S + "/slug-check", token=pro, params={"slug": "-bad--slug"})

    # --- create -------------------------------------------------------------------------------
    r = record(
        "create-derived-slug",
        "POST",
        S,
        token=pro,
        body={"name": "Mama Nkechi's Kitchen", "blueprint": "restaurant"},
        note="No slug sent: derived from the name.",
    )
    site1 = r.json()["data"]["id"]
    record(
        "slug-check-taken",
        "GET",
        S + "/slug-check",
        token=pro,
        params={"slug": "mama-nkechis-kitchen"},
    )
    r = record(
        "create-wanted-slug",
        "POST",
        S,
        token=pro,
        body={"name": "Fresh Cuts", "slug": "fresh-cuts"},
    )
    site2 = r.json()["data"]["id"]
    record("create-slug-reserved", "POST", S, token=pro, body={"name": "x", "slug": "admin"})
    record(
        "create-slug-taken",
        "POST",
        S,
        token=other,
        body={"name": "x", "slug": "fresh-cuts"},
        note="Another tenant asks for an address that is in use; the answer reveals nothing about the holder.",
    )
    record(
        "create-unknown-blueprint", "POST", S, token=pro, body={"name": "x", "blueprint": "pizza"}
    )
    record("create-empty-name", "POST", S, token=pro, body={"name": " "})
    record(
        "create-extra-field", "POST", S, token=pro, body={"name": "x", "tenant_id": other_tenant}
    )
    r = record("create-third", "POST", S, token=pro, body={"name": "Third Site"})
    record(
        "create-over-limit",
        "POST",
        S,
        token=pro,
        body={"name": "Fourth Site"},
        note="Professional includes 3 sites.",
    )
    record(
        "create-as-viewer",
        "POST",
        S,
        token=viewer,
        body={"name": "x"},
        note="Writes need a tenant admin.",
    )
    record("list-as-viewer", "GET", S, token=viewer, note="Any staff role can read.")
    record("get-site", "GET", f"{S}/{site1}", token=pro)
    record("list-sites", "GET", S, token=pro)
    record("list-filtered", "GET", S, token=pro, params={"status": "published"})
    record(
        "patch-name-and-slug",
        "PATCH",
        f"{S}/{site2}",
        token=pro,
        body={"name": "Fresh Cuts Barbers", "slug": "fresh-cuts-barbers"},
        note="Allowed while the site has never been published.",
    )

    # --- versions, restore --------------------------------------------------------------------
    record("publish-no-draft", "POST", f"{S}/{site1}/publish", token=pro)
    v1 = write_version(pro_tenant, site1, "Kitchen v1")
    write_version(pro_tenant, site1, "Kitchen v2")
    record(
        "get-site-with-draft",
        "GET",
        f"{S}/{site1}",
        token=pro,
        note="Two versions were written with SiteService.create_version (see the module docstring).",
    )
    record("versions-page", "GET", f"{S}/{site1}/versions", token=pro, params={"limit": 1})
    record(
        "versions-page-2",
        "GET",
        f"{S}/{site1}/versions",
        token=pro,
        params={"limit": 1, "before": 2},
    )
    record(
        "version-full",
        "GET",
        f"{S}/{site1}/versions/{v1}",
        token=pro,
        note="The only response that carries `spec`. Note the platform stamped `slug`.",
    )
    r = record(
        "restore-v1",
        "POST",
        f"{S}/{site1}/restore",
        token=pro,
        body={"version_id": v1},
        note="Writes version 3 as a copy of version 1; history is never rewritten.",
    )
    v3 = r.json()["data"]["version"]["id"]
    record(
        "restore-current",
        "POST",
        f"{S}/{site1}/restore",
        token=pro,
        body={"version_id": v3},
        note="Version 3 is already the draft head.",
    )

    # --- publish ------------------------------------------------------------------------------
    record("publish-ok", "POST", f"{S}/{site1}/publish", token=pro)
    record("publish-again", "POST", f"{S}/{site1}/publish", token=pro, note="Idempotent.")
    write_version(pro_tenant, site1, "Kitchen v5 (unpublished edit)")
    record("get-published-with-changes", "GET", f"{S}/{site1}", token=pro)
    record("patch-slug-locked", "PATCH", f"{S}/{site1}", token=pro, body={"slug": "other-name"})
    record("delete-published", "DELETE", f"{S}/{site1}", token=pro)
    record("unpublish", "POST", f"{S}/{site1}/unpublish", token=pro)
    record("unpublish-again", "POST", f"{S}/{site1}/unpublish", token=pro)

    # --- Free: preview only -------------------------------------------------------------------
    r = record("free-create", "POST", S, token=free, body={"name": "Free Draft"})
    free_site = r.json()["data"]["id"]
    record("free-create-second", "POST", S, token=free, body={"name": "Second"})
    write_version(free_tenant, free_site, "Free draft")
    record(
        "free-publish",
        "POST",
        f"{S}/{free_site}/publish",
        token=free,
        note="Free may generate and preview one draft but cannot publish.",
    )

    # --- cross-tenant -------------------------------------------------------------------------
    record(
        "other-get",
        "GET",
        f"{S}/{site1}",
        token=other,
        note="Another tenant's site: 404, never 403.",
    )
    record("other-version", "GET", f"{S}/{site1}/versions/{v1}", token=other)
    record("other-publish", "POST", f"{S}/{site1}/publish", token=other)
    record("other-delete", "DELETE", f"{S}/{site1}", token=other)
    record("unknown-id", "GET", f"{S}/{uuid.uuid4()}", token=pro)
    record("malformed-id", "GET", f"{S}/not-a-uuid", token=pro)

    seed_job(pro_tenant)
    record(
        "usage-after-one-generation",
        "GET",
        S + "/usage",
        token=pro,
        note="One succeeded generation job was written to the ledger with the same functions the generator will use (B2).",
    )

    record("delete-ok", "DELETE", f"{S}/{site2}", token=pro)
    record("get-deleted", "GET", f"{S}/{site2}", token=pro)

    # --- a deleted site's address stays reserved ----------------------------------------------
    record(
        "delete-published-then-unpublished",
        "DELETE",
        f"{S}/{site1}",
        token=pro,
        note="This site was published once, so its address is now reserved for good.",
    )
    record(
        "slug-check-held-other-tenant",
        "GET",
        S + "/slug-check",
        token=other,
        params={"slug": "mama-nkechis-kitchen"},
        note="Another tenant: the address is no longer available, with no hint why.",
    )
    record(
        "create-slug-held-other-tenant",
        "POST",
        S,
        token=other,
        body={"name": "Squatter", "slug": "mama-nkechis-kitchen"},
    )
    record(
        "slug-check-held-former-tenant",
        "GET",
        S + "/slug-check",
        token=pro,
        params={"slug": "mama-nkechis-kitchen"},
        note="The tenant that held it may take it again.",
    )

    # --- the address probe is rate limited per user -------------------------------------------
    for i in range(30):
        http.get(
            API + S + "/slug-check",
            headers={"Authorization": f"Bearer {free}"},
            params={"slug": f"probe-{i}"},
        )
    record(
        "slug-check-rate-limited",
        "GET",
        S + "/slug-check",
        token=free,
        params={"slug": "probe-31"},
        note="31st probe inside a minute by the same user (30 per minute are allowed).",
    )

    # --- platform cost view -------------------------------------------------------------------
    from app.db.models.platform_admin import PlatformAdminRole
    from app.schemas.platform_admin import PlatformAdminCreate
    from app.services.platform_admin_auth_service import PlatformAdminAuthService

    db = SessionLocal()
    admin_email = f"admin-{uuid.uuid4().hex[:6]}@example.com"
    PlatformAdminAuthService(db).create_admin(
        PlatformAdminCreate(
            email=admin_email,
            password=ADMIN_PASSWORD,
            full_name="Placeholder",
            role=PlatformAdminRole.SUPER_ADMIN,
        )
    )
    db.commit()
    db.close()
    login_r = http.post(
        API + "/api/v1/platform/auth/login", json={"email": admin_email, "password": ADMIN_PASSWORD}
    )
    print("platform login", login_r.status_code)
    admin_token = login_r.json()["access_token"]
    record(
        "platform-costs-tenant-token",
        "GET",
        "/api/v1/platform/site-builder/costs",
        token=pro,
        note="A tenant token is not a platform admin.",
    )
    record(
        "platform-costs",
        "GET",
        "/api/v1/platform/site-builder/costs",
        token=admin_token,
        note="Platform admin token. One ledger job was seeded by the script (no generator exists in B1).",
    )


if __name__ == "__main__":
    main()
