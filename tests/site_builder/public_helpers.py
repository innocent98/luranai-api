"""Builders for the public-API tests: published sites for real tenants, renderer headers, schemas."""

import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from jsonschema import Draft7Validator

from app.core.config import settings
from app.db.models.offering import (
    Offering,
    OfferingAvailability,
    OfferingImage,
    OfferingKind,
    OfferingPriceMode,
    OfferingStatus,
    TenantOfferingsSettings,
)
from app.db.models.site import VersionAuthor, VersionSource
from app.site_builder.service import SiteService
from tests.site_builder.conftest import URL, create_site, new_tenant, spec

KEY = "renderer-key-one-0123456789abcdef-xyz"
KEY2 = "renderer-key-two-0123456789abcdef-xyz"
BASE = "sites.test"
SCHEMAS = Path(__file__).resolve().parents[2] / "app" / "site_builder" / "contract" / "schema"


def schema(name: str) -> Draft7Validator:
    return Draft7Validator(json.loads((SCHEMAS / f"{name}.schema.json").read_text()))


def assert_valid(name: str, instance) -> None:
    errors = sorted(schema(name).iter_errors(instance), key=lambda e: list(e.path))
    assert not errors, [f"{list(e.path)}: {e.message}" for e in errors[:5]]


@pytest.fixture(autouse=True)
def public_api_settings(monkeypatch):
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", BASE)
    monkeypatch.setattr(settings, "SITE_RENDERER_KEYS", f"{KEY},{KEY2}")


def renderer(key: str = KEY, **extra) -> dict:
    return {"X-Renderer-Key": key, **extra}


def add_draft(db, tenant, site_id, **spec_changes) -> UUID:
    version = SiteService(db).create_version(
        tenant.id,
        UUID(site_id) if isinstance(site_id, str) else site_id,
        spec(**spec_changes),
        author_type=VersionAuthor.AI,
        source=VersionSource.GENERATE,
    )
    db.commit()
    return version.id


def published_site(client, db, tier="professional", name="Mama Nkechi Kitchen", **spec_changes):
    """(tenant, user, headers, site dict) with the site published on its platform subdomain."""
    tenant, user, headers = new_tenant(db, tier)
    site = create_site(client, headers, name=name)
    add_draft(db, tenant, site["id"], **spec_changes)
    r = client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 200, r.text
    return tenant, user, headers, r.json()["data"]


def host_of(site: dict) -> str:
    return f"{site['slug']}.{BASE}"


def secure_host_of(site: dict) -> str:
    return f"{site['slug']}--secure.{BASE}"


def by_host(client, host, key=KEY, **headers):
    return client.get(
        "/api/v1/public/sites/by-host", params={"host": host}, headers=renderer(key, **headers)
    )


def add_offering(
    db,
    tenant,
    name="Party jollof",
    *,
    price=4500,
    mode=OfferingPriceMode.FIXED,
    availability=OfferingAvailability.IN_STOCK,
    status=OfferingStatus.ACTIVE,
    seq=None,
    image=None,
    category="Mains",
    description="Serves 6",
):
    settings_row = db.query(TenantOfferingsSettings).filter_by(tenant_id=tenant.id).one_or_none()
    if settings_row is None:
        settings_row = TenantOfferingsSettings(tenant_id=tenant.id, enabled=True, currency="NGN")
        db.add(settings_row)
        db.flush()
    seq = seq or settings_row.next_seq
    settings_row.next_seq = seq + 1
    offering = Offering(
        id=uuid4(),
        tenant_id=tenant.id,
        seq=seq,
        kind=OfferingKind.PRODUCT,
        name=name,
        description=description,
        category=category,
        price_mode=mode,
        price=price if mode != OfferingPriceMode.ON_REQUEST else None,
        availability=availability,
        status=status,
    )
    db.add(offering)
    db.flush()
    if image:
        db.add(
            OfferingImage(
                offering_id=offering.id,
                tenant_id=tenant.id,
                url=image,
                cloudinary_public_id=f"pid-{uuid4().hex[:8]}",
                position=0,
            )
        )
    db.commit()
    return offering
