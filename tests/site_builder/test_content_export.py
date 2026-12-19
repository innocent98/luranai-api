"""The owner's content export: their own words, offerings and photo list (B5, export slice)."""

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

from app.core.config import settings
from app.db.models.offering import OfferingStatus
from app.db.models.site import Site
from app.db.models.tenant import Tenant
from app.db.models.user import UserRole
from tests.entitlements.helpers import make_user
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    add_offering,
    public_api_settings,
    published_site,
)


def export(client, headers, site, **params):
    return client.get(f"{URL}/{site['id']}/export", params=params, headers=headers)


def _lapse(db, tenant):
    db.get(Tenant, tenant.id).subscription_status = "canceled"
    db.commit()


def test_the_zip_holds_the_owners_content_in_readable_files(pg_client, db_session):
    tenant, _, headers, site = published_site(pg_client, db_session)
    add_offering(db_session, tenant, "Party jollof", image="https://picsum.photos/seed/jollof/600")
    r = export(pg_client, headers, site)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["content-disposition"] == f'attachment; filename="{site["slug"]}-content.zip"'
    archive = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(archive.namelist()) == [
        "README.txt", "content.json", "offerings.json", "photos.json", "text.txt",
    ]  # fmt: skip
    content = json.loads(archive.read("content.json"))
    assert content["site"]["slug"] == site["slug"] and content["spec"]["schema_version"]
    assert content["export"]["not_included"] == [
        "a rendered copy of the website",
        "form entries (export each form)",
    ]
    [offering] = json.loads(archive.read("offerings.json"))
    assert offering["name"] == "Party jollof" and offering["price"] == 4500
    assert offering["currency"] == "NGN" and offering["images"] == [
        "https://picsum.photos/seed/jollof/600"
    ]
    assert any(
        p["url"] == "https://picsum.photos/seed/jollof/600"
        for p in json.loads(archive.read("photos.json"))
    )
    text = archive.read("text.txt").decode()
    assert content["spec"]["meta"]["name"] in text
    assert "#" not in "".join(
        t["text"][:1] for t in content["texts"] if t["path"].startswith("theme")
    )


def test_the_json_format_is_the_same_document(pg_client, db_session):
    tenant, _, headers, site = published_site(pg_client, db_session)
    zipped = zipfile.ZipFile(io.BytesIO(export(pg_client, headers, site).content))
    as_json = export(pg_client, headers, site, format="json")
    assert as_json.status_code == 200 and as_json.headers["content-type"] == "application/json"
    body = as_json.json()
    assert body["site"] == json.loads(zipped.read("content.json"))["site"]
    assert set(body) == {"export", "site", "version", "spec", "texts", "offerings", "photos"}
    assert export(pg_client, headers, site, format="docx").status_code == 422


def test_the_export_lists_text_and_photos_of_the_spec_without_structure_noise(
    pg_client, db_session
):
    _, _, headers, site = published_site(pg_client, db_session)
    body = export(pg_client, headers, site, format="json").json()
    paths = {t["path"] for t in body["texts"]}
    assert "meta.name" in paths
    assert not any(p.startswith("theme") for p in paths)
    assert all(t["text"].strip() for t in body["texts"])
    assert not any(t["text"].startswith(("http://", "https://")) for t in body["texts"])


def test_only_this_tenants_live_offerings_are_included(pg_client, db_session):
    tenant, _, headers, site = published_site(pg_client, db_session)
    other, *_ = new_tenant(db_session)
    add_offering(db_session, tenant, "Mine")
    add_offering(db_session, tenant, "Gone", status=OfferingStatus.ARCHIVED)
    add_offering(db_session, other, "Someone else's")
    names = [o["name"] for o in export(pg_client, headers, site, format="json").json()["offerings"]]
    assert names == ["Mine"]


def test_a_site_with_no_content_yet_exports_an_empty_but_valid_document(pg_client, db_session):
    _, _, headers = new_tenant(db_session)
    site = create_site(pg_client, headers)
    body = export(pg_client, headers, site, format="json").json()
    assert body["spec"] is None and body["version"] is None
    assert body["texts"] == [] and body["offerings"] == [] and body["photos"] == []


def test_another_tenant_or_a_non_admin_cannot_export(pg_client, db_session):
    tenant, _, headers, site = published_site(pg_client, db_session)
    _, _, other = new_tenant(db_session)
    assert export(pg_client, other, site).status_code == 404
    for role in (UserRole.SUPPORT_AGENT, UserRole.VIEWER):
        _, agent = make_user(db_session, tenant, role=role)
        assert export(pg_client, agent, site).status_code == 403
    assert pg_client.get(f"{URL}/{site['id']}/export").status_code in (401, 403)


def test_the_export_stays_available_during_the_grace_period_and_closes_after_it(
    pg_client, db_session
):
    tenant, _, headers, site = published_site(pg_client, db_session)
    _lapse(db_session, tenant)  # the plan no longer lets this tenant publish
    assert export(pg_client, headers, site).status_code == 200  # the clock has not run out
    row = db_session.get(Site, site["id"])
    row.plan_lapsed_at = datetime.now(UTC) - timedelta(days=settings.SITE_PLAN_GRACE_DAYS - 1)
    db_session.commit()
    assert export(pg_client, headers, site).status_code == 200
    row.plan_lapsed_at = datetime.now(UTC) - timedelta(days=settings.SITE_PLAN_GRACE_DAYS + 1)
    db_session.commit()
    r = export(pg_client, headers, site)
    assert r.status_code == 403 and r.json()["code"] == "export_unavailable"
    # the plan comes back: the export does too, and nothing was deleted
    db_session.get(Tenant, tenant.id).subscription_status = "active"
    db_session.commit()
    assert export(pg_client, headers, site).status_code == 200


def test_the_export_works_while_the_builder_is_switched_off(pg_client, db_session, monkeypatch):
    _, _, headers, site = published_site(pg_client, db_session)
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    assert export(pg_client, headers, site).status_code == 200
