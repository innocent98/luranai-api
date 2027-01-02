"""Builders for the buyer sign-in tests. The pepper is an obvious placeholder."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.db.models.site import Site
from app.db.models.site_commerce import SiteLoginLink
from tests.entitlements.helpers import make_tenant
from tests.site_builder.commerce_helpers import renderer_headers, set_keys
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


def link_rows(db, site) -> list[SiteLoginLink]:
    stmt = (
        select(SiteLoginLink)
        .where(SiteLoginLink.site_id == site.id)
        .order_by(SiteLoginLink.created_at, SiteLoginLink.id)
        .execution_options(populate_existing=True)
    )
    return list(db.execute(stmt).scalars())
