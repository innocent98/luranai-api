"""Slice capture for the Explore `sort` param + `support_response_time` (captures 144-147).

Appends to docs/captures/explore-b1b2/ without touching existing files (the full
capture_explore_b1b2.py wipes the folder). Local throwaway infrastructure only: a migrated scratch
Postgres, a throwaway Redis, and a server already started with scripts/capture_stub_server.py.

    CAPTURE_API=http://127.0.0.1:8111 python scripts/capture_explore_sort.py
"""

import json
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "captures" / "explore-b1b2"
API = os.environ.get("CAPTURE_API", "http://127.0.0.1:8111")
FIRST = 144
PASSWORD = "Throwaway-Passw0rd!-local"  # local DB only; never written to a capture
BIZ = "/api/v1/customer/explore/businesses"

for name in ("DATABASE_URL", "REDIS_URL", "CAPTURE_API"):
    value = API if name == "CAPTURE_API" else os.environ.get(name, "")
    if urlparse(value).hostname not in {"localhost", "127.0.0.1", "::1"}:
        sys.exit(f"refusing to run: {name} is not local")
if ":55432/" in os.environ["DATABASE_URL"]:
    sys.exit("refusing to run: shared port 55432")


def seed_tenant(name, days_old, **kw):
    from app.db.models.tenant import Tenant
    from app.db.session import SessionLocal

    s = SessionLocal()
    try:
        t = Tenant(
            name=f"sort_{name.lower()}_{uuid.uuid4().hex[:6]}",
            display_name=name,
            api_key_hash=f"hash_{uuid.uuid4().hex}",
            public_slug=name.lower().replace(" ", "-"),
            is_publicly_listed=True,
            category="food_beverage",
            country_code="NG",
            created_at=datetime.now(UTC) - timedelta(days=days_old),
            **kw,
        )
        s.add(t)
        s.commit()
    finally:
        s.close()


def login():
    import redis

    from app.core.encryption import hash_for_lookup
    from app.core.security import get_password_hash
    from app.db.models.customer_user import CustomerUser
    from app.db.session import SessionLocal

    email = "customer-sort@example.com"
    s = SessionLocal()
    try:
        s.add(
            CustomerUser(
                full_name="Customer sort",
                email=email,
                email_hash=hash_for_lookup(email),
                hashed_password=get_password_hash(PASSWORD),
                is_active=True,
                email_verified_at=datetime.now(UTC),
            )
        )
        s.commit()
    finally:
        s.close()
    r = redis.Redis.from_url(os.environ["REDIS_URL"])
    for key in r.scan_iter("*http_auth*"):
        r.delete(key)
    resp = httpx.post(
        API + "/api/v1/customer/auth/login", json={"email": email, "password": PASSWORD}, timeout=30
    )
    resp.raise_for_status()
    return resp.cookies.get("customer_access_token")


def capture(n, name, path, token, note):
    r = httpx.get(API + path, headers={"Authorization": f"Bearer {token}"}, timeout=30)
    keep = ("content-type", "cache-control", "vary")
    fname = f"{n}-{name}.json"
    (OUT / fname).write_text(
        json.dumps(
            {
                "scenario": name,
                "note": note,
                "request": {
                    "method": "GET",
                    "path": path,
                    "headers": {"Authorization": "Bearer <jwt-placeholder>"},
                    "body": None,
                },
                "response": {
                    "status": r.status_code,
                    "headers": {k: v for k, v in r.headers.items() if k.lower() in keep},
                    "body": r.json(),
                },
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    )
    print(fname, r.status_code)


seed_tenant("Bravo Grill", 300, support_response_time="Usually replies within 1 hour")
seed_tenant("alpha bakes", 200)
seed_tenant("Charlie Cafe", 10)
token = login()
note = "Local throwaway DB, placeholder data, slice of scripts/capture_explore_sort.py. "
capture(FIRST, "businesses-sort-newest", BIZ + "?sort=newest", token, note + "Newest first.")
capture(
    FIRST + 1,
    "businesses-sort-az",
    BIZ + "?sort=az",
    token,
    note + "Case-insensitive A-Z ('alpha bakes' before 'Bravo Grill'). Bravo Grill has "
    "support_response_time set; the other two are null.",
)
capture(
    FIRST + 2,
    "businesses-sort-az-page-2",
    BIZ + "?sort=az&page=2&page_size=2",
    token,
    note + "Second page of 2: total and total_pages are the same as for every other sort.",
)
capture(
    FIRST + 3,
    "businesses-sort-bogus-422",
    BIZ + "?sort=bogus",
    token,
    note + "Unknown sort value.",
)
