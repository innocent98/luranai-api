"""Shared builders for the Site Builder tests (Postgres session with the seeded plans)."""

import copy

import pytest

from app.core.config import settings
from tests.entitlements.helpers import make_tenant, make_user

URL = "/api/v1/sites"

MINIMAL_SPEC = {
    "schema_version": 1,
    "slug": "placeholder",
    "meta": {"name": "Test", "locale": "en", "currency": "NGN"},
    "pages": [{"id": "home", "slug": "", "title": "Home", "sections": []}],
}


def spec(**changes):
    out = copy.deepcopy(MINIMAL_SPEC)
    out.update(changes)
    return out


@pytest.fixture(autouse=True)
def site_builder_on(monkeypatch):
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", True)
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "")


@pytest.fixture
def owner(db_session):
    """A Professional tenant (3 sites, can publish) with an admin and its auth headers."""
    tenant = make_tenant(db_session, "professional")
    user, headers = make_user(db_session, tenant)
    return tenant, user, headers


def new_tenant(db_session, tier="professional", role=None):
    tenant = make_tenant(db_session, tier)
    kwargs = {} if role is None else {"role": role}
    user, headers = make_user(db_session, tenant, **kwargs)
    return tenant, user, headers


def create_site(client, headers, **body):
    body.setdefault("name", "Mama Nkechi Kitchen")
    r = client.post(URL, json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["data"]
