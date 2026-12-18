"""A published address is held after its site is deleted, so nobody else inherits its traffic."""

from datetime import UTC, datetime, timedelta

from app.db.models.site import SiteReleasedSlug
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.test_sites_api import add_version


def _publish_and_delete(pg_client, db_session, tenant, headers, slug="fresh-cuts"):
    site = create_site(pg_client, headers, name="Fresh Cuts", slug=slug)
    add_version(db_session, tenant, site["id"])
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).status_code == 200
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    return site


def test_another_tenant_cannot_take_a_deleted_published_address(pg_client, db_session, owner):
    tenant, _, headers = owner
    _publish_and_delete(pg_client, db_session, tenant, headers)

    _, _, other_headers = new_tenant(db_session)
    r = pg_client.post(URL, json={"name": "Squatter", "slug": "fresh-cuts"}, headers=other_headers)
    assert (r.status_code, r.json()["code"]) == (409, "slug_taken")
    assert "fresh-cuts" not in r.json()["suggestions"]
    check = pg_client.get(f"{URL}/slug-check?slug=fresh-cuts", headers=other_headers).json()["data"]
    assert (check["available"], check["reason"]) == (False, "taken")
    # a derived address skips it as well
    derived = create_site(pg_client, other_headers, name="Fresh Cuts")
    assert derived["slug"] == "fresh-cuts-2"


def test_the_former_tenant_can_reclaim_its_own_address(pg_client, db_session, owner):
    tenant, _, headers = owner
    _publish_and_delete(pg_client, db_session, tenant, headers)
    check = pg_client.get(f"{URL}/slug-check?slug=fresh-cuts", headers=headers).json()["data"]
    assert check["available"] is True
    assert (
        create_site(pg_client, headers, name="Fresh Cuts", slug="fresh-cuts")["slug"]
        == "fresh-cuts"
    )


def test_the_hold_expires(pg_client, db_session, owner):
    tenant, _, headers = owner
    _publish_and_delete(pg_client, db_session, tenant, headers)
    row = db_session.query(SiteReleasedSlug).filter_by(slug="fresh-cuts").one()
    assert row.former_tenant_id == tenant.id
    assert timedelta(days=179) < row.reserved_until - datetime.now(UTC) <= timedelta(days=180)
    row.reserved_until = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()
    _, _, other_headers = new_tenant(db_session)
    assert (
        create_site(pg_client, other_headers, name="x", slug="fresh-cuts")["slug"] == "fresh-cuts"
    )


def test_a_site_that_was_never_published_frees_its_address_at_once(pg_client, db_session, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers, name="Draft", slug="never-live")
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    assert db_session.query(SiteReleasedSlug).filter_by(slug="never-live").count() == 0
    _, _, other_headers = new_tenant(db_session)
    assert (
        create_site(pg_client, other_headers, name="x", slug="never-live")["slug"] == "never-live"
    )


def test_deleting_a_second_time_extends_the_hold_instead_of_failing(pg_client, db_session, owner):
    tenant, _, headers = owner
    _publish_and_delete(pg_client, db_session, tenant, headers)
    _publish_and_delete(
        pg_client, db_session, tenant, headers
    )  # reclaimed, published, deleted again
    assert db_session.query(SiteReleasedSlug).filter_by(slug="fresh-cuts").count() == 1
