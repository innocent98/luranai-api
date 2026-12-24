"""Shared builders for the Site Builder tests (Postgres session with the seeded plans)."""

import copy
import json
from pathlib import Path

import pytest

from app.core.config import settings
from tests.entitlements.helpers import make_tenant, make_user

URL = "/api/v1/sites"

CORPUS = Path(__file__).parent / "contract_corpus"
# A complete, valid SiteSpec (the contract corpus's base document): the version store runs the full
# contract validator, so test fixtures must be real sites.
MINIMAL_SPEC = json.loads((CORPUS / "valid" / "base.json").read_text())["spec"]


def spec(**changes):
    out = copy.deepcopy(MINIMAL_SPEC)
    out.update(changes)
    return out


@pytest.fixture(autouse=True)
def site_builder_on(monkeypatch):
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", True)
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "")
    # The real fixtures use picsum.photos placeholders; production allows only our own hosts.
    monkeypatch.setattr(settings, "SITE_BUILDER_IMAGE_HOSTS", "picsum.photos")


@pytest.fixture(autouse=True)
def no_improvement_pass_unless_asked(monkeypatch):
    """The engine's soft improvement pass (a second model call for a thin first answer) is off in
    the tests that script one answer per call; the tests of that pass turn it on."""
    monkeypatch.setattr(settings, "SITE_ENGINE_IMPROVE_PASS", False)


@pytest.fixture(autouse=True)
def ai_pictures_off_unless_a_test_turns_them_on(monkeypatch):
    """Pictures are on by default in the app (a build calls the image provider); the existing tests run with
    them off so none reaches the real provider. A test that wants them installs a fake client and turns the
    switch on (`tests/site_builder/test_build_pictures.py`, the image tests in `test_chat_api.py`)."""
    monkeypatch.setattr(settings, "SITE_AI_IMAGES_ENABLED", False)


@pytest.fixture(autouse=True)
def parts_runtime_cache_is_fresh():
    """What the API learned about the renderer's parts runtime must not leak from one test to the next."""
    from app.site_builder import parts_runtime

    parts_runtime.reset_cache()
    yield
    parts_runtime.reset_cache()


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
