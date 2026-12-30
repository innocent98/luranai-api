"""Capture REAL responses of `DELETE /api/v1/sites/{site_id}` for a site with orders, against a RUNNING
app. Writes docs/fe-integration-captures/site-delete-orders/ (quoted by
docs/fe-integration-guide-site-builder-core.md section 4.9).

Local, throwaway infrastructure only (never staging/prod): a Postgres migrated to head, Redis, and the
API started with SITE_BUILDER_ENABLED=true:

    python -m tests.fakes.live_stub api --port 8593
    CAPTURE_API=http://127.0.0.1:8593 python scripts/capture_site_delete_orders.py

The order rows are written straight to the database (a real one needs a buyer to pay on Paystack), and
the site's version through `SiteService.create_version`; every request and response is the app's own.
"""

import json
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "fe-integration-captures" / "site-delete-orders"
API = os.environ.get("CAPTURE_API", "http://127.0.0.1:8593")
PASSWORD = "Throwaway-Passw0rd!-local"  # local DB only; never written to a capture
S = "/api/v1/sites"
SPEC = json.loads(
    (ROOT / "tests" / "site_builder" / "contract_corpus" / "valid" / "base.json").read_text()
)["spec"]
http = httpx.Client(base_url=API, timeout=60)


def make_owner() -> tuple[uuid.UUID, dict]:
    from app.db.models.tenant import Tenant
    from app.db.models.user import UserRole
    from app.db.session import SessionLocal
    from app.schemas.tenant import TenantCreate
    from app.schemas.user import UserCreate
    from app.services.auth_service import AuthService
    from app.services.subscription_service import SubscriptionService
    from app.services.tenant_service import TenantService

    tag = uuid.uuid4().hex[:6]
    email = f"owner-{tag}@example.com"
    with SessionLocal() as db:
        tenant_id = (
            TenantService(db)
            .create_tenant(TenantCreate(name=f"sb_del_{tag}", display_name="Acme Kitchen Co"))
            .id
        )
        AuthService(db).create_user(
            UserCreate(
                email=email,
                full_name="Capture Owner",
                role=UserRole.TENANT_ADMIN,
                password=PASSWORD,
                tenant_id=tenant_id,
            )
        )
        db.commit()
        SubscriptionService(db)._update_capabilities_for_tier(tenant_id, "professional")
        tenant = db.get(Tenant, tenant_id)
        tenant.subscription_tier, tenant.subscription_status = "professional", "active"
        db.commit()
    r = http.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    r.raise_for_status()
    return tenant_id, {"Authorization": f"Bearer {r.json()['access_token']}"}


def unpublished_site(tenant_id: uuid.UUID, auth: dict, name: str) -> str:
    """Created, published and unpublished through the API: the state in which orders remain."""
    from app.db.models.site import VersionAuthor, VersionSource
    from app.db.session import SessionLocal
    from app.site_builder.service import SiteService

    r = http.post(S, json={"name": name}, headers=auth)
    r.raise_for_status()
    site_id = r.json()["data"]["id"]
    with SessionLocal() as db:
        SiteService(db).create_version(
            tenant_id,
            uuid.UUID(site_id),
            {**SPEC, "meta": {**SPEC["meta"], "name": name}},
            author_type=VersionAuthor.AI,
            source=VersionSource.GENERATE,
        )
        db.commit()
    for action in ("publish", "unpublish"):
        http.post(f"{S}/{site_id}/{action}", headers=auth).raise_for_status()
    return site_id


def add_order(
    tenant_id: uuid.UUID, site_id: str, status: str, note: str | None = None, days: int = 0
) -> None:
    from app.db.models.site_commerce import OrderStatus, PaymentMode, SiteOrder
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        db.add(
            SiteOrder(
                tenant_id=tenant_id,
                site_id=uuid.UUID(site_id),
                reference=f"lo-{uuid.uuid4().hex}",
                status=OrderStatus(status),
                status_note=note,
                mode=PaymentMode.LIVE,
                currency="NGN",
                amount_minor=500_000,
                buyer={"name": "Placeholder Buyer", "phone": "+2340000000000"},
                items=[],
                created_at=datetime.now(UTC) - timedelta(days=days),
            )
        )
        db.commit()


def capture(name: str, method: str, path: str, auth: dict, note: str) -> None:
    r = http.request(method, path, headers=auth)
    doc = {
        "scenario": name,
        "note": note,
        "request": {
            "method": method,
            "path": path,
            "headers": {"Authorization": "Bearer <jwt-placeholder>"},
        },
        "response": {"status": r.status_code, "body": r.json() if r.content else None},
    }
    (OUT / f"{name}.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    print(name, r.status_code)


def main() -> None:
    from scripts.seed_data import create_subscription_plans

    from app.db.session import SessionLocal

    with SessionLocal() as db:
        create_subscription_plans(db)
    OUT.mkdir(parents=True, exist_ok=True)
    tenant_id, auth = make_owner()

    paid = unpublished_site(tenant_id, auth, "Mama Nkechi Kitchen")
    add_order(tenant_id, paid, "paid")
    capture(
        "01-delete-with-paid-order",
        "DELETE",
        f"{S}/{paid}",
        auth,
        "Unpublished site with one paid live order (row written to the database).",
    )
    capture(
        "02-site-still-there", "GET", f"{S}/{paid}", auth, "The refused delete changed nothing."
    )

    expired = unpublished_site(tenant_id, auth, "Ada Cakes")
    add_order(tenant_id, expired, "expired", "unpaid_after_ttl", days=8)
    capture(
        "03-delete-with-only-expired-order",
        "DELETE",
        f"{S}/{expired}",
        auth,
        "Its only order was never paid, expired and is 8 days old: the delete goes through.",
    )

    recent = unpublished_site(tenant_id, auth, "Bola Fabrics")
    add_order(tenant_id, recent, "expired", "unpaid_after_ttl", days=2)
    capture(
        "04-delete-with-recent-expired-order",
        "DELETE",
        f"{S}/{recent}",
        auth,
        "Its only order expired unpaid 2 days ago: refused until 7 days have passed.",
    )


if __name__ == "__main__":
    main()
