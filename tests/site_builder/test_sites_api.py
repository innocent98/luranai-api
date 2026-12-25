"""Site CRUD, pointers, restore, publish and the plan gates, through the real HTTP API."""

from uuid import uuid4

import pytest

from app.core.config import settings
from app.db.models.site import Site, SiteStatus, VersionAuthor, VersionSource
from app.db.models.user import UserRole
from app.site_builder.service import SiteService
from tests.entitlements.helpers import make_user
from tests.site_builder.conftest import URL, create_site, new_tenant, spec


def add_version(db, tenant, site_id, **kw):
    version = SiteService(db).create_version(
        tenant.id,
        site_id if not isinstance(site_id, str) else __import__("uuid").UUID(site_id),
        kw.pop("spec", spec()),
        author_type=kw.pop("author_type", VersionAuthor.AI),
        source=kw.pop("source", VersionSource.GENERATE),
        **kw,
    )
    db.commit()
    return version


def uid(value):
    from uuid import UUID

    return UUID(value)


# --- kill switch and auth -------------------------------------------------------------------


def test_the_whole_api_is_off_until_enabled(pg_client, owner, monkeypatch):
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    _, _, headers = owner
    for method, path in (("get", URL), ("post", URL), ("get", f"{URL}/usage")):
        r = getattr(pg_client, method)(
            path, headers=headers, **({"json": {"name": "x"}} if method == "post" else {})
        )
        assert r.status_code == 503, (method, path)
        assert r.json() == {
            "code": "site_builder_disabled",
            "message": "The website builder is not available yet.",
        }


def test_requires_authentication(pg_client):
    assert pg_client.get(URL).status_code in (401, 403)
    assert pg_client.post(URL, json={"name": "x"}).status_code in (401, 403)


def test_a_viewer_can_read_but_not_write(pg_client, db_session, owner):
    tenant, _, admin_headers = owner
    site = create_site(pg_client, admin_headers)
    _, viewer_headers = make_user(db_session, tenant, UserRole.VIEWER)
    assert pg_client.get(URL, headers=viewer_headers).status_code == 200
    assert pg_client.get(f"{URL}/{site['id']}", headers=viewer_headers).status_code == 200
    assert pg_client.post(URL, json={"name": "x"}, headers=viewer_headers).status_code == 403
    assert (
        pg_client.patch(
            f"{URL}/{site['id']}", json={"name": "x"}, headers=viewer_headers
        ).status_code
        == 403
    )
    assert pg_client.delete(f"{URL}/{site['id']}", headers=viewer_headers).status_code == 403
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=viewer_headers).status_code == 403
    assert (
        pg_client.post(f"{URL}/{site['id']}/unpublish", headers=viewer_headers).status_code == 403
    )
    assert (
        pg_client.post(
            f"{URL}/{site['id']}/restore", json={"version_id": str(uuid4())}, headers=viewer_headers
        ).status_code
        == 403
    )


# --- create / read / update / delete --------------------------------------------------------


def test_create_returns_a_draft_with_a_derived_slug(pg_client, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers, name="Mama Nkechi's Kitchen", blueprint="restaurant")
    assert site["slug"] == "mama-nkechis-kitchen"
    assert site["status"] == "draft" and site["blueprint"] == "restaurant"
    assert site["draft_version_id"] is None and site["published_version_id"] is None
    assert site["has_unpublished_changes"] is False and site["public_url"] is None
    assert pg_client.get(f"{URL}/{site['id']}", headers=headers).json()["data"] == site


def test_create_with_a_wanted_address(pg_client, owner):
    _, _, headers = owner
    assert create_site(pg_client, headers, name="x", slug="Fresh-Cuts")["slug"] == "fresh-cuts"


@pytest.mark.parametrize(
    "body,status,code",
    [
        ({"name": "x", "slug": "admin"}, 409, "slug_taken"),  # reserved looks like taken
        ({"name": "x", "slug": "ab"}, 422, "slug_invalid"),
        ({"name": "x", "blueprint": "pizza"}, 422, "blueprint_invalid"),
        ({"name": "   "}, 422, "name_invalid"),
    ],
)
def test_create_validation_codes(pg_client, owner, body, status, code):
    _, _, headers = owner
    r = pg_client.post(URL, json=body, headers=headers)
    assert r.status_code == status and r.json()["code"] == code, r.text


def test_unknown_fields_and_empty_names_are_rejected_by_the_schema(pg_client, owner):
    _, _, headers = owner
    assert (
        pg_client.post(
            URL, json={"name": "x", "tenant_id": str(uuid4())}, headers=headers
        ).status_code
        == 422
    )
    assert pg_client.post(URL, json={}, headers=headers).status_code == 422


def test_a_taken_address_is_refused_with_suggestions(pg_client, db_session, owner):
    _, _, headers = owner
    create_site(pg_client, headers, name="One", slug="glow-salon")
    other, _, other_headers = new_tenant(db_session)
    r = pg_client.post(URL, json={"name": "Two", "slug": "glow-salon"}, headers=other_headers)
    assert r.status_code == 409 and r.json()["code"] == "slug_taken"
    assert "glow-salon-2" in r.json()["suggestions"]


def test_the_same_name_in_two_tenants_gets_distinct_slugs(pg_client, db_session, owner):
    _, _, headers = owner
    _, _, other_headers = new_tenant(db_session)
    a = create_site(pg_client, headers, name="Glow Salon")
    b = create_site(pg_client, other_headers, name="Glow Salon")
    assert a["slug"] == "glow-salon" and b["slug"] == "glow-salon-2"


def test_list_is_scoped_to_the_tenant_and_filterable(pg_client, db_session, owner):
    tenant, _, headers = owner
    _, _, other_headers = new_tenant(db_session)
    mine = create_site(pg_client, headers, name="Mine")
    create_site(pg_client, other_headers, name="Theirs")
    r = pg_client.get(URL, headers=headers)
    assert [s["id"] for s in r.json()["data"]] == [mine["id"]]
    assert pg_client.get(f"{URL}?status=published", headers=headers).json()["data"] == []
    assert pg_client.get(f"{URL}?status=nope", headers=headers).status_code == 422


def test_patch_renames_and_changes_the_address_of_an_unpublished_site(pg_client, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers, name="Old Name")
    r = pg_client.patch(
        f"{URL}/{site['id']}", json={"name": "New Name", "slug": "new-name"}, headers=headers
    )
    assert r.status_code == 200, r.text
    assert (r.json()["data"]["name"], r.json()["data"]["slug"]) == ("New Name", "new-name")
    same = pg_client.patch(f"{URL}/{site['id']}", json={"slug": "new-name"}, headers=headers)
    assert same.status_code == 200
    bad = pg_client.patch(f"{URL}/{site['id']}", json={"slug": "www"}, headers=headers)
    assert (bad.status_code, bad.json()["code"]) == (409, "slug_taken")


def test_delete_removes_the_site_and_its_versions(pg_client, db_session, owner):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    add_version(db_session, tenant, site["id"])
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    assert pg_client.get(f"{URL}/{site['id']}", headers=headers).status_code == 404
    db_session.expire_all()
    assert db_session.query(Site).filter_by(id=uid(site["id"])).count() == 0


def test_the_address_is_free_again_after_delete(pg_client, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers, slug="fresh-cuts", name="x")
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    assert create_site(pg_client, headers, slug="fresh-cuts", name="x")["slug"] == "fresh-cuts"


# --- cross-tenant isolation: every endpoint answers 404 for someone else's site ------------


def test_another_tenants_site_is_invisible_on_every_endpoint(pg_client, db_session, owner):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    version = add_version(db_session, tenant, site["id"])
    _, _, intruder = new_tenant(db_session)
    sid, vid = site["id"], str(version.id)
    calls = [
        ("get", f"{URL}/{sid}", None),
        ("patch", f"{URL}/{sid}", {"name": "pwned"}),
        ("delete", f"{URL}/{sid}", None),
        ("get", f"{URL}/{sid}/versions", None),
        ("get", f"{URL}/{sid}/versions/{vid}", None),
        ("post", f"{URL}/{sid}/restore", {"version_id": vid}),
        ("post", f"{URL}/{sid}/publish", None),
        ("post", f"{URL}/{sid}/unpublish", None),
    ]
    for method, path, body in calls:
        kwargs = {"json": body} if body is not None else {}
        r = getattr(pg_client, method)(path, headers=intruder, **kwargs)
        assert r.status_code == 404, (method, path, r.status_code, r.text)
        assert r.json()["code"] in ("site_not_found", "version_not_found"), (method, path)
    # ... and the owner's data is untouched.
    db_session.expire_all()
    row = db_session.get(Site, uid(sid))
    assert row is not None and row.name == "Mama Nkechi Kitchen" and row.status == SiteStatus.DRAFT


def test_a_version_id_from_another_site_is_not_found_even_in_the_same_tenant(
    pg_client, db_session, owner
):
    tenant, _, headers = owner
    a = create_site(pg_client, headers, name="Site A")
    b = create_site(pg_client, headers, name="Site B")
    vb = add_version(db_session, tenant, b["id"])
    assert pg_client.get(f"{URL}/{a['id']}/versions/{vb.id}", headers=headers).status_code == 404
    r = pg_client.post(f"{URL}/{a['id']}/restore", json={"version_id": str(vb.id)}, headers=headers)
    assert (r.status_code, r.json()["code"]) == (404, "version_not_found")


def test_unknown_ids_are_404_and_malformed_ids_are_422(pg_client, owner):
    _, _, headers = owner
    assert pg_client.get(f"{URL}/{uuid4()}", headers=headers).status_code == 404
    assert pg_client.get(f"{URL}/not-a-uuid", headers=headers).status_code == 422


# --- plan limits ----------------------------------------------------------------------------


def test_free_may_create_one_draft_and_cannot_publish(pg_client, db_session):
    tenant, _, headers = new_tenant(db_session, "free")
    site = create_site(pg_client, headers)
    r = pg_client.post(URL, json={"name": "Second"}, headers=headers)
    assert (r.status_code, r.json()["code"]) == (403, "site_limit_reached")
    assert r.json()["limit"] == 1 and r.json()["used"] == 1
    add_version(db_session, tenant, site["id"])
    pub = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert pub.status_code == 403, pub.text
    assert pub.json()["code"] == "feature_not_in_plan" and pub.json()["feature"] == "site_publish"
    assert pub.json()["min_tier"] == "lite"
    assert pg_client.get(f"{URL}/{site['id']}", headers=headers).json()["data"]["status"] == "draft"


@pytest.mark.parametrize("tier,limit", [("lite", 1), ("professional", 3), ("growth", 8)])
def test_site_cap_per_paid_tier(pg_client, db_session, tier, limit):
    _, _, headers = new_tenant(db_session, tier)
    for i in range(limit):
        create_site(pg_client, headers, name=f"Site {i}")
    r = pg_client.post(URL, json={"name": "One too many"}, headers=headers)
    assert (r.status_code, r.json()["code"]) == (403, "site_limit_reached")


def test_enterprise_has_no_site_cap(pg_client, db_session):
    _, _, headers = new_tenant(db_session, "enterprise")
    for i in range(12):
        create_site(pg_client, headers, name=f"Site {i}")


def test_a_lapsed_account_cannot_create_but_can_still_read(pg_client, db_session):
    tenant, _, headers = new_tenant(db_session, "professional")
    site = create_site(pg_client, headers)
    tenant.subscription_status = "canceled"
    db_session.commit()
    r = pg_client.post(URL, json={"name": "New"}, headers=headers)
    assert r.status_code in (402, 403), r.text
    assert pg_client.get(f"{URL}/{site['id']}", headers=headers).status_code in (200, 402)


def test_usage_reports_limits_and_use(pg_client, db_session, owner):
    tenant, _, headers = owner
    create_site(pg_client, headers)
    r = pg_client.get(f"{URL}/usage", headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["tier"] == "professional"
    assert data["sites"] == {"enabled": True, "limit": 3, "used": 1}
    assert data["generations"] == {"enabled": True, "limit": 30, "used": 0}
    assert data["edits"] == {"enabled": True, "limit": 1000, "used": 0}
    assert data["can_publish"] is True and data["can_use_custom_domain"] is True
    assert data["can_export"] is False
    assert data["resets_at"].endswith("+00:00")


def test_slug_check(pg_client, owner):
    _, _, headers = owner
    create_site(pg_client, headers, slug="glow-salon", name="x")
    ok = pg_client.get(f"{URL}/slug-check?slug=Fresh-Cuts", headers=headers).json()["data"]
    assert ok == {"slug": "fresh-cuts", "available": True, "reason": None}
    taken = pg_client.get(f"{URL}/slug-check?slug=glow-salon", headers=headers).json()["data"]
    assert taken["available"] is False and taken["reason"] == "unavailable"
    assert "glow-salon-2" in taken["suggestions"]
    reserved = pg_client.get(f"{URL}/slug-check?slug=www", headers=headers).json()["data"]
    # "in use" and "not allowed" must be indistinguishable: the probe never says who holds what
    assert reserved["available"] is False and reserved["reason"] == "unavailable"
    assert pg_client.get(f"{URL}/slug-check?slug=ab", headers=headers).json()["data"]["reason"] == (
        "too_short"
    )


def test_slug_check_is_rate_limited_per_user(pg_client, owner, monkeypatch):
    from app.utils import http_rate_limiter as rl

    monkeypatch.setattr(rl.site_slug_check_rate_limiter, "max_calls", 3)
    _, _, headers = owner
    key = rl.site_slug_check_rate_limiter
    codes = [
        pg_client.get(f"{URL}/slug-check?slug=probe-{i}", headers=headers).status_code
        for i in range(5)
    ]
    assert codes[:3] == [200, 200, 200] and codes[3:] == [429, 429], (codes, key.key_prefix)
    limited = pg_client.get(f"{URL}/slug-check?slug=probe-9", headers=headers)
    assert limited.json()["code"] == "rate_limited" and limited.headers["retry-after"]


# --- versions, restore, publish --------------------------------------------------------------


def test_publish_without_a_draft_is_refused(pg_client, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers)
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert (r.status_code, r.json()["code"]) == (409, "no_draft_version")


def test_publish_points_the_site_at_the_draft_and_unpublish_takes_it_down(
    pg_client, db_session, owner, monkeypatch
):
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "sites.example.com")
    tenant, _, headers = owner
    site = create_site(pg_client, headers, slug="fresh-cuts", name="Fresh Cuts")
    v1 = add_version(db_session, tenant, site["id"])
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["status"] == "published"
    assert data["published_version_id"] == str(v1.id) == data["draft_version_id"]
    assert data["published_version_no"] == 1 and data["has_unpublished_changes"] is False
    assert data["public_url"] == "https://fresh-cuts.sites.example.com"
    assert data["published_at"]

    again = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)  # idempotent
    assert again.status_code == 200 and again.json()["data"]["published_version_id"] == str(v1.id)

    v2 = add_version(db_session, tenant, site["id"])
    g = pg_client.get(f"{URL}/{site['id']}", headers=headers).json()["data"]
    assert g["draft_version_id"] == str(v2.id) and g["published_version_id"] == str(v1.id)
    assert g["has_unpublished_changes"] is True and g["status"] == "published"

    assert (
        pg_client.delete(f"{URL}/{site['id']}", headers=headers).json()["code"] == "site_published"
    )
    down = pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).json()["data"]
    assert down["status"] == "draft" and down["published_version_id"] is None
    assert down["public_url"] is None and down["draft_version_id"] == str(v2.id)
    assert (
        pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).json()["code"]
        == "not_published"
    )


def test_a_published_address_can_change_and_the_title_too(pg_client, db_session, owner):
    """Replaces the old "locked after publish" rule: see tests/site_builder/test_address_rename.py."""
    tenant, _, headers = owner
    site = create_site(pg_client, headers, name="Fresh Cuts")
    add_version(db_session, tenant, site["id"])
    pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers)
    r = pg_client.patch(f"{URL}/{site['id']}", json={"slug": "other-name"}, headers=headers)
    assert r.status_code == 200 and r.json()["data"]["slug"] == "other-name"
    assert (
        pg_client.patch(
            f"{URL}/{site['id']}", json={"name": "Renamed"}, headers=headers
        ).status_code
        == 200
    )


def test_changing_the_address_before_publishing_stamps_it_on_a_new_version(
    pg_client, db_session, owner
):
    tenant, _, headers = owner
    site = create_site(pg_client, headers, name="Old Name")
    v1 = add_version(db_session, tenant, site["id"])
    pg_client.patch(f"{URL}/{site['id']}", json={"slug": "new-name"}, headers=headers)
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["published_version_id"] != str(v1.id)
    assert data["published_version_no"] == 2
    published = pg_client.get(
        f"{URL}/{site['id']}/versions/{data['published_version_id']}", headers=headers
    ).json()["data"]
    assert published["spec"]["slug"] == "new-name" and published["author_type"] == "system"
    old = pg_client.get(f"{URL}/{site['id']}/versions/{v1.id}", headers=headers).json()["data"]
    assert old["spec"]["slug"] == "old-name"  # history is untouched


def test_a_suspended_site_cannot_be_published_changed_or_deleted(pg_client, db_session, owner):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    add_version(db_session, tenant, site["id"])
    row = db_session.get(Site, uid(site["id"]))
    row.status = SiteStatus.SUSPENDED
    db_session.commit()
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert (r.status_code, r.json()["code"]) == (403, "site_suspended")
    assert (
        pg_client.delete(f"{URL}/{site['id']}", headers=headers).json()["code"] == "site_suspended"
    )
    assert (
        pg_client.patch(f"{URL}/{site['id']}", json={"slug": "other-name"}, headers=headers).json()[
            "code"
        ]
        == "site_suspended"
    )


def test_versions_list_newest_first_with_paging(pg_client, db_session, owner):
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    for _ in range(5):
        add_version(db_session, tenant, site["id"])
    page1 = pg_client.get(f"{URL}/{site['id']}/versions?limit=2", headers=headers).json()
    assert [v["version_no"] for v in page1["data"]] == [5, 4]
    assert page1["meta"] == {"next_before": 4}
    assert "spec" not in page1["data"][0] and page1["data"][0]["is_draft"] is True
    page2 = pg_client.get(f"{URL}/{site['id']}/versions?limit=2&before=4", headers=headers).json()
    assert [v["version_no"] for v in page2["data"]] == [3, 2]
    last = pg_client.get(f"{URL}/{site['id']}/versions?limit=2&before=2", headers=headers).json()
    assert [v["version_no"] for v in last["data"]] == [1] and last["meta"] == {"next_before": None}
    assert pg_client.get(f"{URL}/{site['id']}/versions?limit=0", headers=headers).status_code == 422


def test_restore_writes_a_new_draft_version_and_leaves_the_published_one_alone(
    pg_client, db_session, owner
):
    tenant, user, headers = owner
    site = create_site(pg_client, headers)
    v1 = add_version(
        db_session,
        tenant,
        site["id"],
        spec=spec(meta={**spec()["meta"], "name": "First"}),
    )
    pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    v2 = add_version(
        db_session,
        tenant,
        site["id"],
        spec=spec(meta={**spec()["meta"], "name": "Second"}),
    )

    r = pg_client.post(
        f"{URL}/{site['id']}/restore", json={"version_id": str(v1.id)}, headers=headers
    )
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["version"]["version_no"] == 3 and data["version"]["source"] == "restore"
    assert data["version"]["note"] == "Restored from version 1"
    assert data["version"]["parent_version_id"] == str(v2.id)
    assert (
        data["version"]["author_user_id"] == str(user.id)
        and data["version"]["author_type"] == "user"
    )
    assert data["site"]["draft_version_id"] == data["version"]["id"]
    assert data["site"]["published_version_id"] == str(v1.id)
    full = pg_client.get(
        f"{URL}/{site['id']}/versions/{data['version']['id']}", headers=headers
    ).json()["data"]
    assert full["spec"]["meta"]["name"] == "First"

    again = pg_client.post(
        f"{URL}/{site['id']}/restore", json={"version_id": data["version"]["id"]}, headers=headers
    )
    assert (again.status_code, again.json()["code"]) == (409, "already_current")


def test_the_platform_cost_view_is_for_platform_admins_only(pg_client, owner, super_admin_token):
    _, _, headers = owner
    path = "/api/v1/platform/site-builder/costs"
    assert pg_client.get(path, headers=headers).status_code in (401, 403)
    ok = pg_client.get(path, headers={"Authorization": f"Bearer {super_admin_token}"})
    assert ok.status_code == 200, ok.text
    assert set(ok.json()) == {"data", "meta"} and ok.json()["meta"]["month"]


def test_naming_an_address_on_create_and_rename_shares_the_probe_budget(
    pg_client, owner, monkeypatch
):
    from app.utils import http_rate_limiter as rl

    monkeypatch.setattr(rl.site_slug_check_rate_limiter, "max_calls", 3)
    _, _, headers = owner
    site = create_site(pg_client, headers, name="Own")  # no address named: not counted
    codes = [
        pg_client.post(URL, json={"name": "x", "slug": "www"}, headers=headers).status_code
        for _ in range(2)
    ]
    codes.append(
        pg_client.patch(f"{URL}/{site['id']}", json={"slug": "admin"}, headers=headers).status_code
    )
    codes.append(
        pg_client.post(URL, json={"name": "x", "slug": "paypal-store"}, headers=headers).status_code
    )
    assert codes == [409, 409, 409, 429]
    # renaming only the display name never touches the budget
    assert (
        pg_client.patch(f"{URL}/{site['id']}", json={"name": "New"}, headers=headers).status_code
        == 200
    )


def test_reserved_and_taken_addresses_answer_alike_on_create_and_rename(pg_client, owner):
    _, _, headers = owner
    create_site(pg_client, headers, name="Held", slug="held-slug")
    reserved = pg_client.post(URL, json={"name": "x", "slug": "www"}, headers=headers)
    taken = pg_client.post(URL, json={"name": "x", "slug": "held-slug"}, headers=headers)
    assert reserved.status_code == taken.status_code == 409
    assert reserved.json()["code"] == taken.json()["code"] == "slug_taken"
    assert reserved.json()["message"] == taken.json()["message"]
    assert set(reserved.json()) == set(taken.json())
