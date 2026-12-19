"""The staging seed for the renderer's smoke test (scripts/seed_staging_renderer_smoke.py)."""

import importlib.util
from pathlib import Path

import pytest

from app.core.config import settings
from app.site_builder.spec_check import spec_errors
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture)
    BASE,
    by_host,
    public_api_settings,
)

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "seed_staging_renderer_smoke.py"
_spec = importlib.util.spec_from_file_location("seed_staging_renderer_smoke", _PATH)
seed_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_mod)


def test_the_seed_spec_is_a_valid_site_for_every_slug():
    for slug in (seed_mod.LIVE_SLUG, seed_mod.SUSPENDED_SLUG):
        assert spec_errors(seed_mod.build_spec(slug)) == []


@pytest.mark.parametrize(
    "env", ["production", "prod", "", "test", "development", "stagingx", "preview", "Production"]
)
def test_the_seed_refuses_every_environment_but_staging(monkeypatch, env):
    monkeypatch.setattr(settings, "ENVIRONMENT", env)
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "staging-sites.example")
    with pytest.raises(SystemExit, match="staging only"):
        seed_mod._refuse_unless_staging()


def test_the_seed_refuses_a_missing_or_forbidden_sites_domain_and_accepts_staging(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", " Staging ")
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "")
    with pytest.raises(SystemExit, match="SITES_BASE_DOMAIN is empty"):
        seed_mod._refuse_unless_staging()
    for bad in ("beyrictech.com", "sites.BeyricTech.com"):
        monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", bad)
        with pytest.raises(SystemExit, match="beyrictech.com"):
            seed_mod._refuse_unless_staging()
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "staging-sites.example")
    seed_mod._refuse_unless_staging()  # does not exit


def test_seeded_sites_are_served_as_the_renderer_expects_and_the_seed_is_repeatable(
    pg_client, db_session
):
    first = seed_mod.seed(db_session)
    db_session.commit()
    second = seed_mod.seed(db_session)  # idempotent: nothing new, nothing changed
    db_session.commit()
    assert first == second == {"smoke-live": "published", "smoke-suspended": "suspended"}

    live = by_host(pg_client, f"smoke-live.{BASE}")
    assert live.status_code == 200, live.text
    body = live.json()
    assert body["state"] == "published"
    assert body["spec"]["meta"]["name"] == seed_mod.SITE_NAME
    assert [c["key"] for c in body["bound"]["collections"]] == ["enquiry"]

    susp = by_host(pg_client, f"smoke-suspended.{BASE}")
    assert susp.status_code == 200, susp.text
    body = susp.json()
    assert (
        body["state"] == "suspended" and body["spec"] is None
    )  # a takedown never sends the content
    assert body["suspension"]["reason"] == "abuse"  # the renderer answers 410 for this reason


def test_the_seed_will_not_take_over_another_tenants_address(pg_client, db_session):
    from tests.site_builder.conftest import create_site, new_tenant

    _, _, headers = new_tenant(db_session)
    create_site(pg_client, headers, name="Someone else", slug="smoke-live")
    with pytest.raises(SystemExit, match="belongs to another tenant"):
        seed_mod.seed(db_session)
