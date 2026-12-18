"""A deleted site's address is retired: other tenants can never take it (published) or not for 30 days."""

from datetime import UTC, datetime, timedelta

from app.db.models.site import SiteRetiredSlug
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.test_sites_api import add_version


def _publish_and_delete(pg_client, db_session, tenant, headers, slug="fresh-cuts"):
    site = create_site(pg_client, headers, name="Fresh Cuts", slug=slug)
    add_version(db_session, tenant, site["id"])
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).status_code == 200
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    return site


def test_another_tenant_can_never_take_a_deleted_published_address(pg_client, db_session, owner):
    tenant, _, headers = owner
    _publish_and_delete(pg_client, db_session, tenant, headers)
    row = db_session.query(SiteRetiredSlug).filter_by(slug="fresh-cuts").one()
    assert row.ever_published is True and row.reserved_until is None  # reserved for good

    _, _, other_headers = new_tenant(db_session)
    r = pg_client.post(URL, json={"name": "Squatter", "slug": "fresh-cuts"}, headers=other_headers)
    assert (r.status_code, r.json()["code"]) == (409, "slug_taken")
    assert "fresh-cuts" not in r.json()["suggestions"]
    check = pg_client.get(f"{URL}/slug-check?slug=fresh-cuts", headers=other_headers).json()["data"]
    assert (check["available"], check["reason"]) == (False, "unavailable")
    derived = create_site(pg_client, other_headers, name="Fresh Cuts")  # a derived address skips it
    assert derived["slug"] == "fresh-cuts-2"
    # even years later
    row.retired_at = datetime.now(UTC) - timedelta(days=3650)
    db_session.commit()
    assert (
        pg_client.get(f"{URL}/slug-check?slug=fresh-cuts", headers=other_headers).json()["data"][
            "available"
        ]
        is False
    )


def test_the_former_tenant_can_reclaim_its_own_address(pg_client, db_session, owner):
    tenant, _, headers = owner
    _publish_and_delete(pg_client, db_session, tenant, headers)
    check = pg_client.get(f"{URL}/slug-check?slug=fresh-cuts", headers=headers).json()["data"]
    assert check["available"] is True
    assert (
        create_site(pg_client, headers, name="Fresh Cuts", slug="fresh-cuts")["slug"]
        == "fresh-cuts"
    )


def test_a_never_published_address_is_quarantined_for_30_days(pg_client, db_session, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers, name="Draft", slug="never-live")
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    row = db_session.query(SiteRetiredSlug).filter_by(slug="never-live").one()
    assert row.ever_published is False
    assert timedelta(days=29) < row.reserved_until - datetime.now(UTC) <= timedelta(days=30)

    _, _, other_headers = new_tenant(db_session)
    r = pg_client.post(URL, json={"name": "x", "slug": "never-live"}, headers=other_headers)
    assert (r.status_code, r.json()["code"]) == (409, "slug_taken")
    assert pg_client.get(f"{URL}/slug-check?slug=never-live", headers=headers).json()["data"][
        "available"
    ]  # its former tenant can take it straight back

    row.reserved_until = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()
    assert (
        create_site(pg_client, other_headers, name="x", slug="never-live")["slug"] == "never-live"
    )


def test_a_permanent_hold_is_never_weakened_by_a_later_unpublished_delete(
    pg_client, db_session, owner
):
    tenant, _, headers = owner
    _publish_and_delete(pg_client, db_session, tenant, headers)
    again = create_site(pg_client, headers, name="Fresh Cuts", slug="fresh-cuts")  # reclaimed
    # Reclaimed, but the new site was never published: it is the same address, still reserved for good
    # (published_at is on the new row only when it went live again).
    assert pg_client.delete(f"{URL}/{again['id']}", headers=headers).status_code == 204
    rows = db_session.query(SiteRetiredSlug).filter_by(slug="fresh-cuts").all()
    assert len(rows) == 1 and rows[0].ever_published is True and rows[0].reserved_until is None


def test_deleting_a_second_time_updates_the_single_row(pg_client, db_session, owner):
    tenant, _, headers = owner
    _publish_and_delete(pg_client, db_session, tenant, headers)
    _publish_and_delete(pg_client, db_session, tenant, headers)  # reclaimed, published, deleted
    assert db_session.query(SiteRetiredSlug).filter_by(slug="fresh-cuts").count() == 1
