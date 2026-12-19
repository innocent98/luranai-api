"""End-of-phase review fixes for the abuse gates (PR after #286): reports outlive the site they are
about, preview tokens meet the same gates as a publish, one visitor cannot use up a form's day."""

import pytest

from app.db.models.site import ReportStatus, SiteReport, SiteRetiredSlug
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.public_helpers import (  # noqa: F401 - fixture
    public_api_settings,
    published_site,
)
from tests.site_builder.test_abuse_gates import ADMIN, _report

# --- HIGH: deleting a site must not wipe the reports about it ------------------------------------


def _report_then_delete(pg_client, db_session, headers, site):
    assert (
        _report(pg_client, site["slug"], "phishing", details="Asks for my PIN").status_code == 202
    )
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).status_code == 200
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204


def test_reports_survive_the_deletion_of_their_site(pg_client, db_session, public_api_settings):
    tenant, _, headers, site = published_site(pg_client, db_session)
    _report_then_delete(pg_client, db_session, headers, site)
    db_session.expire_all()
    rows = db_session.query(SiteReport).all()
    assert len(rows) == 1
    assert rows[0].site_id is None and rows[0].site_slug == site["slug"]
    assert rows[0].tenant_id == tenant.id and rows[0].status == ReportStatus.OPEN


def test_staff_still_see_and_can_resolve_a_report_of_a_deleted_site(
    pg_client, db_session, super_admin_token, public_api_settings, owner
):
    _, _, headers, site = published_site(pg_client, db_session)
    _report_then_delete(pg_client, db_session, headers, site)
    admin = {"Authorization": f"Bearer {super_admin_token}"}
    rows = pg_client.get(f"{ADMIN}/reports", headers=admin).json()["data"]
    assert len(rows) == 1
    assert rows[0]["slug"] == site["slug"] and rows[0]["site_id"] is None
    assert rows[0]["site_status"] == "deleted"
    done = pg_client.post(
        f"{ADMIN}/reports/{rows[0]['id']}/resolve", json={"action": "actioned"}, headers=admin
    )
    assert done.status_code == 200, done.text  # a deleted site needs no suspension to be actioned


def test_an_address_with_open_or_actioned_reports_cannot_be_reclaimed(
    pg_client, db_session, public_api_settings
):
    _, _, headers, site = published_site(pg_client, db_session)
    _report_then_delete(pg_client, db_session, headers, site)
    check = pg_client.get(f"{URL}/slug-check", params={"slug": site["slug"]}, headers=headers)
    assert check.json()["data"]["available"] is False  # the former tenant is refused too
    again = pg_client.post(URL, json={"name": "Same Again", "slug": site["slug"]}, headers=headers)
    assert again.status_code == 409 and again.json()["code"] == "slug_taken"
    hold = db_session.query(SiteRetiredSlug).filter_by(slug=site["slug"]).one()
    assert hold.abuse_hold is True and hold.reserved_until is None


def test_an_address_with_only_dismissed_reports_can_still_be_reclaimed_by_its_owner(
    pg_client, db_session, super_admin_token, public_api_settings, owner
):
    _, _, headers, site = published_site(pg_client, db_session)
    _report(pg_client, site["slug"], "other")
    report = db_session.query(SiteReport).one()
    report.status = ReportStatus.DISMISSED
    db_session.commit()
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).status_code == 200
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    check = pg_client.get(f"{URL}/slug-check", params={"slug": site["slug"]}, headers=headers)
    assert check.json()["data"]["available"] is True


def test_a_site_without_reports_is_reclaimable_as_before(pg_client, db_session):
    _, _, headers = new_tenant(db_session)
    site = create_site(pg_client, headers, name="Fresh Cuts")
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    check = pg_client.get(f"{URL}/slug-check", params={"slug": site["slug"]}, headers=headers)
    assert check.json()["data"]["available"] is True


@pytest.mark.parametrize("state", [ReportStatus.OPEN, ReportStatus.ACTIONED])
def test_the_hold_follows_the_status_of_the_reports(
    pg_client, db_session, public_api_settings, state
):
    _, _, headers, site = published_site(pg_client, db_session)
    _report(pg_client, site["slug"], "spam")
    db_session.query(SiteReport).one().status = state
    db_session.commit()
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).status_code == 200
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    assert db_session.query(SiteRetiredSlug).filter_by(slug=site["slug"]).one().abuse_hold is True


# --- MEDIUM: a preview meets the gates a publish meets ---------------------------------------------

from datetime import UTC, datetime, timedelta  # noqa: E402

from app.db.models.site import Site  # noqa: E402
from app.db.models.tenant import Tenant, TenantStatus  # noqa: E402
from tests.site_builder.public_helpers import add_draft, renderer  # noqa: E402
from tests.site_builder.test_preview_tokens import mint, signing  # noqa: E402,F401 - fixture
from tests.site_builder.test_public_api import _lapse  # noqa: E402

PUB = "/api/v1/public/sites"


def _posing_draft(db_session, tenant, site):
    from tests.site_builder.conftest import spec

    add_draft(db_session, tenant, site["id"], meta={**spec()["meta"], "name": "PayPal Nigeria"})
    return db_session.get(Site, site["id"]).draft_version_id


def test_a_draft_that_poses_as_a_brand_gets_no_preview_token(pg_client, db_session, signing):
    tenant, _, headers, site = published_site(pg_client, db_session)
    _posing_draft(db_session, tenant, site)
    r = mint(pg_client, headers, site["id"])
    assert r.status_code == 422 and r.json()["code"] == "brand_not_allowed", r.text
    assert "url" not in r.text


def test_a_lapsed_account_gets_no_preview_token(pg_client, db_session, signing):
    tenant, _, headers, site = published_site(pg_client, db_session)
    _lapse(db_session, tenant)
    r = mint(pg_client, headers, site["id"])
    assert r.status_code == 403, r.text
    assert "url" not in r.text


def test_an_account_that_is_not_active_gets_no_preview_token(pg_client, db_session, signing):
    tenant, _, headers, site = published_site(pg_client, db_session)
    db_session.get(Tenant, tenant.id).status = TenantStatus.SUSPENDED
    db_session.commit()
    r = mint(pg_client, headers, site["id"])
    assert r.status_code == 403 and r.json()["code"] == "account_not_active", r.text


def test_a_clean_draft_of_an_active_account_still_gets_a_token(pg_client, db_session, signing):
    _, _, headers, site = published_site(pg_client, db_session)
    assert mint(pg_client, headers, site["id"]).status_code == 200


def test_a_token_already_minted_does_not_show_a_draft_that_later_poses_as_a_brand(
    pg_client, db_session, public_api_settings
):
    tenant, _, _, site = published_site(pg_client, db_session)
    version_id = _posing_draft(db_session, tenant, site)
    body = pg_client.get(f"{PUB}/{site['id']}/versions/{version_id}", headers=renderer()).json()
    assert body["state"] == "suspended" and body["suspension"]["reason"] == "abuse"
    assert body["spec"] is None


def test_the_preview_of_a_lapsed_account_is_withheld_when_it_is_served(
    pg_client, db_session, public_api_settings
):
    tenant, _, _, site = published_site(pg_client, db_session)
    version_id = db_session.get(Site, site["id"]).draft_version_id
    _lapse(db_session, tenant)
    db_session.get(Site, site["id"]).plan_lapsed_at = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()
    body = pg_client.get(f"{PUB}/{site['id']}/versions/{version_id}", headers=renderer()).json()
    assert body["state"] == "suspended" and body["suspension"]["reason"] == "plan_lapsed"


def test_a_clean_draft_of_an_active_account_is_served_as_before(
    pg_client, db_session, public_api_settings
):
    _, _, _, site = published_site(pg_client, db_session)
    version_id = db_session.get(Site, site["id"]).draft_version_id
    body = pg_client.get(f"{PUB}/{site['id']}/versions/{version_id}", headers=renderer()).json()
    assert body["state"] == "draft" and body["spec"]


# --- MEDIUM: one visitor cannot use up a form's whole day ------------------------------------------

from app.utils import http_rate_limiter as limiters  # noqa: E402
from tests.site_builder.test_collections import live, submit  # noqa: E402,F401 - fixture


def test_one_visitor_may_take_only_a_share_of_a_forms_daily_allowance(
    pg_client, db_session, live, monkeypatch
):
    _, _, site, _ = live
    monkeypatch.setattr(limiters.site_form_visitor_collection_day_limiter, "max_calls", 2)
    codes = [
        submit(
            pg_client, site, ip="203.0.113.7", fields={"name": f"n{i}", "message": "m"}
        ).status_code
        for i in range(4)
    ]
    assert codes == [202, 202, 429, 429]
    # another visitor is untouched, and the form still has room for them
    assert submit(pg_client, site, ip="203.0.113.8").status_code == 202


def test_a_visitor_over_their_share_does_not_spend_the_forms_shared_allowance(
    pg_client, db_session, live, monkeypatch
):
    _, _, site, _ = live
    monkeypatch.setattr(limiters.site_form_visitor_collection_day_limiter, "max_calls", 1)
    monkeypatch.setattr(limiters.site_form_collection_day_limiter, "max_calls", 2)
    assert submit(pg_client, site, ip="203.0.113.7").status_code == 202
    for i in range(5):  # a rival hammering from one address
        assert (
            submit(
                pg_client, site, ip="203.0.113.7", fields={"name": f"r{i}", "message": "m"}
            ).status_code
            == 429
        )
    assert submit(pg_client, site, ip="203.0.113.8").status_code == 202  # still one slot left


def test_the_default_share_is_a_tenth_of_the_forms_daily_allowance():
    assert limiters.site_form_visitor_collection_day_limiter.max_calls == max(
        1, limiters.site_form_collection_day_limiter.max_calls // 10
    )
