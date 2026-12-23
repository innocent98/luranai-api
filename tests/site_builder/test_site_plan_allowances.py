"""The owner's builder allowances (credits, AI pictures, sites) per tier, hand-written, and what
lowering a site cap does to a tenant that already holds more sites than the new cap allows."""

from uuid import uuid4

import pytest

from app.db.models.site import Site, SiteStatus
from app.services.entitlements import get_entitlements
from app.services.plan_catalog import build_plan_rows
from tests.entitlements.helpers import make_tenant
from tests.site_builder.conftest import URL, new_tenant

# tier -> (credits per month, AI pictures per month, sites). None = unlimited.
# Written by hand from the owner's decision (2026-12-23), never read from the catalog it checks.
EXPECTED = {
    "free": (50, 0, 1),
    "trial": (100, 2, 1),
    "lite": (500, 10, 1),
    "professional": (1500, 50, 3),
    "growth": (3000, 80, 8),
    "enterprise": (None, None, None),
}
FIELDS = ("max_site_credits_per_month", "max_site_ai_images_per_month", "max_sites")


@pytest.mark.parametrize("tier", list(EXPECTED))
def test_the_catalog_carries_the_owners_allowances(tier):
    row = next(r for r in build_plan_rows() if r["tier"] == tier)
    assert tuple(row[f] for f in FIELDS) == EXPECTED[tier]


@pytest.mark.parametrize("tier", list(EXPECTED))
def test_a_new_tenant_resolves_the_owners_allowances(db_session, tier):
    ent = get_entitlements(make_tenant(db_session, tier), db_session)
    credits, images, sites = EXPECTED[tier]
    assert (ent.limit("site_credits"), ent.limit("site_ai_images"), ent.limit("sites")) == (
        credits,
        images,
        sites,
    )


def test_free_and_trial_still_cannot_publish(db_session):
    for tier in ("free", "trial"):
        ent = get_entitlements(make_tenant(db_session, tier), db_session)
        assert ent.enabled("site_publish") is False, tier
    for tier in ("lite", "professional", "growth", "enterprise"):
        ent = get_entitlements(make_tenant(db_session, tier), db_session)
        assert ent.enabled("site_publish") is True, tier


# --- a lowered cap never takes anything away ------------------------------------------------


def _seed_sites(db, tenant, count):
    """Sites created back when the Growth cap was 10: rows are inserted directly."""
    sites = []
    for i in range(count):
        site = Site(
            tenant_id=tenant.id,
            name=f"Branch {i}",
            slug=f"over-cap-{i}-{uuid4().hex[:8]}",
            status=SiteStatus.DRAFT,
        )
        db.add(site)
        sites.append(site)
    db.commit()
    return sites


def test_a_tenant_above_the_lowered_cap_keeps_every_site_and_cannot_add_more(pg_client, db_session):
    tenant, _, headers = new_tenant(db_session, "growth")
    sites = _seed_sites(db_session, tenant, 10)  # the old Growth cap; the new one is 8

    # Everything stays visible...
    listed = pg_client.get(URL, headers=headers).json()["data"]
    assert len(listed) == 10
    for site in sites:
        assert pg_client.get(f"{URL}/{site.id}", headers=headers).status_code == 200

    # ...and editable (the limit is checked at create time only).
    r = pg_client.patch(f"{URL}/{sites[0].id}", json={"name": "Renamed branch"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["name"] == "Renamed branch"

    # The usage read reports the truth instead of failing.
    usage = pg_client.get(f"{URL}/usage", headers=headers).json()["data"]["sites"]
    assert (usage["limit"], usage["used"]) == (8, 10)

    # A new site is refused, and nothing is deleted or locked by the refusal.
    r = pg_client.post(URL, json={"name": "One more"}, headers=headers)
    assert (r.status_code, r.json()["code"]) == (403, "site_limit_reached")
    assert (r.json()["limit"], r.json()["used"]) == (8, 10)
    assert db_session.query(Site).filter_by(tenant_id=tenant.id).count() == 10


def test_a_tenant_above_the_cap_may_create_again_only_once_it_is_below_it(pg_client, db_session):
    tenant, _, headers = new_tenant(db_session, "growth")
    sites = _seed_sites(db_session, tenant, 10)

    # Deleting down to exactly the cap (8) still refuses a create; one more deletion frees a slot.
    for site in sites[:2]:
        assert pg_client.delete(f"{URL}/{site.id}", headers=headers).status_code == 204
    r = pg_client.post(URL, json={"name": "At the cap"}, headers=headers)
    assert (r.status_code, r.json()["code"]) == (403, "site_limit_reached")
    assert pg_client.delete(f"{URL}/{sites[2].id}", headers=headers).status_code == 204
    r = pg_client.post(URL, json={"name": "Back under"}, headers=headers)
    assert r.status_code == 201, r.text


def test_the_new_growth_cap_is_eight_for_a_fresh_tenant(pg_client, db_session):
    _, _, headers = new_tenant(db_session, "growth")
    for i in range(8):
        r = pg_client.post(URL, json={"name": f"Site {i}"}, headers=headers)
        assert r.status_code == 201, r.text
    r = pg_client.post(URL, json={"name": "Ninth"}, headers=headers)
    assert (r.status_code, r.json()["code"]) == (403, "site_limit_reached")
    assert (r.json()["limit"], r.json()["used"]) == (8, 8)
