"""The Site Builder plan matrix, hand-written (not derived from the catalog it checks)."""

import pytest

from app.core.config import settings
from app.services.entitlements import get_entitlements
from tests.entitlements.helpers import make_tenant, make_user

# tier -> (max_sites, generations/month, edits/month, can_publish, custom_domain, export)
EXPECTED = {
    "free": (1, 3, 30, False, False, False),
    "trial": (1, 5, 60, False, False, False),
    "lite": (1, 10, 300, True, False, False),
    "professional": (3, 30, 1000, True, True, False),
    "growth": (10, 100, 3000, True, True, False),
    "enterprise": (None, None, None, True, True, False),
}
FIELDS = (
    "max_sites",
    "max_site_generations_per_month",
    "max_site_edits_per_month",
    "can_publish_site",
    "can_use_custom_domain",
    "can_export_site",
)


@pytest.mark.parametrize("tier", list(EXPECTED))
def test_tenant_capabilities_carry_the_tier_numbers(db_session, tier):
    tenant = make_tenant(db_session, tier)
    caps = tenant.capabilities
    assert tuple(getattr(caps, f) for f in FIELDS) == EXPECTED[tier]


@pytest.mark.parametrize("tier", list(EXPECTED))
def test_resolver_reports_the_site_features(db_session, tier):
    ent = get_entitlements(make_tenant(db_session, tier), db_session)
    sites, gens, edits, publish, domain, export = EXPECTED[tier]
    assert (ent.limit("sites"), ent.limit("site_generations"), ent.limit("site_edits")) == (
        sites,
        gens,
        edits,
    )
    assert ent.usage("sites") == ent.usage("site_generations") == ent.usage("site_edits") == 0
    assert ent.enabled("site_publish") is publish
    assert ent.enabled("custom_domain") is domain
    assert ent.enabled("site_export") is export


def test_the_tenant_entitlements_contract_is_unchanged(pg_client, db_session):
    """The builder reports its limits on GET /sites/usage; the dashboard-wide contract is untouched."""
    tenant = make_tenant(db_session, "professional")
    _, headers = make_user(db_session, tenant)
    features = pg_client.get("/api/v1/tenant/entitlements", headers=headers).json()["features"]
    assert not {k for k in features if k.startswith("site") or k == "custom_domain"}


def test_the_gate_error_for_publishing_names_the_lowest_tier(pg_client, db_session):
    settings.SITE_BUILDER_ENABLED = True
    try:
        tenant = make_tenant(db_session, "free")
        _, headers = make_user(db_session, tenant)
        site = pg_client.post("/api/v1/sites", json={"name": "A"}, headers=headers).json()["data"]
        from tests.site_builder.test_sites_api import add_version

        add_version(db_session, tenant, site["id"])
        r = pg_client.post(f"/api/v1/sites/{site['id']}/publish", headers=headers)
        assert r.status_code == 403
        assert r.json() == {
            "code": "feature_not_in_plan",
            "feature": "site_publish",
            "min_tier": "lite",
            "message": r.json()["message"],
        }
    finally:
        settings.SITE_BUILDER_ENABLED = False


def test_a_tenant_override_beats_the_plan(pg_client, db_session, monkeypatch):
    """Support can grant one Free tenant publishing without changing the plan."""
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", True)
    tenant = make_tenant(db_session, "free")
    tenant.capabilities.can_publish_site = True
    tenant.capabilities.override_flags = {"can_publish_site": True}
    db_session.commit()
    _, headers = make_user(db_session, tenant)
    site = pg_client.post("/api/v1/sites", json={"name": "A"}, headers=headers).json()["data"]
    from tests.site_builder.test_sites_api import add_version

    add_version(db_session, tenant, site["id"])
    assert pg_client.post(f"/api/v1/sites/{site['id']}/publish", headers=headers).status_code == 200


def test_a_tier_without_a_plan_row_resolves_site_limits_to_zero_not_unlimited(db_session):
    tenant = make_tenant(db_session, "professional")
    tenant.subscription_tier = "legacy-unknown-tier"
    tenant.capabilities.max_sites = None  # NULL on a plan row would mean unlimited
    tenant.capabilities.max_site_generations_per_month = None
    tenant.capabilities.max_site_edits_per_month = None
    db_session.commit()
    ent = get_entitlements(tenant, db_session)
    assert (ent.limit("sites"), ent.limit("site_generations"), ent.limit("site_edits")) == (0, 0, 0)
    assert not ent.enabled("sites")


def test_an_admin_override_still_wins_on_a_tier_without_a_plan_row(db_session):
    tenant = make_tenant(db_session, "professional")
    tenant.subscription_tier = "legacy-unknown-tier"
    tenant.capabilities.max_sites = 2
    tenant.capabilities.override_flags = {"max_sites": True}
    db_session.commit()
    ent = get_entitlements(tenant, db_session)
    assert ent.limit("sites") == 2 and ent.limit("site_edits") == 0
