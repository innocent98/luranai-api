"""Builders for the buyer sign-in tests. The pepper is an obvious placeholder."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.db.models.site import Site
from app.db.models.site_commerce import SiteLoginLink
from app.db.models.tenant import Tenant
from app.site_builder import buyer_keys
from tests.entitlements.helpers import make_tenant
from tests.site_builder.commerce_helpers import BUYER, make_order, renderer_headers, set_keys
from tests.site_builder.public_helpers import BASE

PEPPER = "test-pepper-placeholder-0123456789abcdef"


@pytest.fixture
def sign_in_on(monkeypatch):
    monkeypatch.setattr(settings, "SITE_SIGN_IN_ENABLED", True)
    monkeypatch.setattr(settings, "SITE_BUYER_EMAIL_PEPPER", PEPPER)


def new_shop(db, name="Mama Nkechi Kitchen", *, keys=True, published=True):
    """(tenant, site): a shop published once (offline now, which sign-in allows) with payment keys."""
    tenant = make_tenant(db, "professional")
    site = Site(
        id=uuid4(),
        tenant_id=tenant.id,
        name=name,
        slug=f"shop-{uuid4().hex[:12]}",
        published_at=datetime.now(UTC) if published else None,
    )
    db.add(site)
    db.commit()
    if keys:
        set_keys(db, tenant)
    return tenant, site


def account_url(site, path: str = "") -> str:
    return f"/api/v1/public/sites/{site.slug}--secure.{BASE}/account{path}"


def ask(client, site, email="ada@example.com", ip=None):
    return client.post(
        account_url(site, "/link"), json={"email": email}, headers=renderer_headers(ip)
    )


def link_rows(db, site, *, refused=False) -> list[SiteLoginLink]:
    """The links to be mailed; with `refused`, the requests a limit turned away."""
    stmt = (
        select(SiteLoginLink)
        .where(SiteLoginLink.site_id == site.id, SiteLoginLink.refused.is_(refused))
        .order_by(SiteLoginLink.created_at, SiteLoginLink.id)
        .execution_options(populate_existing=True)
    )
    return list(db.execute(stmt).scalars())


def make_link(db, site, email="ada@example.com", *, now=None, **values) -> str:
    """A link as the sender leaves it; returns its token."""
    now = now or datetime.now(UTC)
    token = secrets.token_urlsafe(32)
    values.setdefault("status", "sent")
    values.setdefault("expires_at", now + timedelta(minutes=10))
    db.add(
        SiteLoginLink(
            tenant_id=site.tenant_id,
            site_id=site.id,
            email=email,
            email_hash=buyer_keys.email_hash(site.id, email),
            mailbox_hash=buyer_keys.mailbox_hash(email),
            ip_hash="a" * 64,
            token_sha256=hashlib.sha256(token.encode()).hexdigest(),
            created_at=now,
            **values,
        )
    )
    db.commit()
    return token


def peek(client, site, token):
    return client.post(
        account_url(site, "/link/peek"), json={"token": token}, headers=renderer_headers()
    )


def consume(client, site, token, **headers):
    return client.post(
        account_url(site, "/link/consume"),
        json={"token": token},
        headers={**renderer_headers(), **headers},
    )


def signed_in(client, db, site, email="ada@example.com") -> dict:
    """The headers of a browser signed in to `site` as `email`."""
    r = consume(client, site, make_link(db, site, email))
    assert r.status_code == 200, r.text
    return {**renderer_headers(), "X-Luran-Session": r.json()["session"]}


def paid_order(db, site, email="ada@example.com", **values):
    """A paid order of `email` on `site`, hashed as checkout hashes it."""
    values.setdefault("status", "paid")
    if values["status"] == "paid":
        values.setdefault("paid_at", datetime.now(UTC))
    tenant = db.get(Tenant, site.tenant_id)
    order = make_order(db, tenant, site, buyer={**BUYER, "email": email}, **values)
    order.buyer_email_hash = buyer_keys.email_hash(site.id, email)
    db.commit()
    return order
