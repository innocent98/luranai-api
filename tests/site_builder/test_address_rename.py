"""A site's address can change at any time; a published site's old address keeps redirecting.

docs/sop/site-builder-address-rename.md. Covers: the rename itself and its ledger, validation, the rate limit,
the redirect alias (uniqueness against live and alias addresses, rename-back, expiry, release, cap, deletion),
the by-host answer the renderer redirects on, and the cache purge of both hosts.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import update

from app.core.config import settings
from app.db.models.site import (
    Site,
    SiteAddressChange,
    SiteRetiredSlug,
    SiteSlugAlias,
    SiteStatus,
)
from app.site_builder import revalidate
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture)
    BASE,
    by_host,
    host_of,
    public_api_settings,
    published_site,
    renderer,
)
from tests.site_builder.test_sites_api import add_version

PUB = "/api/v1/public/sites"


def rename(client, headers, site_id, slug, **kw):
    return client.patch(f"{URL}/{site_id}", json={"slug": slug, **kw}, headers=headers)


def alias_rows(db):
    db.expire_all()
    return {a.slug: a for a in db.query(SiteSlugAlias).all()}


def age_changes(db, site_id, hours):
    """Make every ledger row of the site `hours` old (the rate limit's window moves, not the clock)."""
    for row in db.query(SiteAddressChange).filter_by(site_id=UUID(site_id)).all():
        row.changed_at = row.changed_at - timedelta(hours=hours)
    db.commit()


@pytest.fixture(autouse=True)
def high_probe_budget(monkeypatch):
    from app.api.v1.endpoints import sites as sites_endpoint

    async def free(_user_id):
        return None

    monkeypatch.setattr(sites_endpoint, "_take_slug_probe", free)


# --- the rename --------------------------------------------------------------------------------


def test_a_published_address_can_be_changed_and_the_old_one_is_kept_as_a_redirect(
    pg_client, db_session
):
    tenant, user, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    r = rename(pg_client, headers, site["id"], "fresh-cuts-lagos")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["slug"] == "fresh-cuts-lagos" and data["status"] == "published"
    assert data["public_url"] == f"https://fresh-cuts-lagos.{BASE}"
    address = data["address"]
    assert address["slug"] == "fresh-cuts-lagos" and address["live"] is True
    assert address["aliases"][0]["slug"] == old
    assert address["aliases"][0]["url"] == f"https://{old}.{BASE}"
    assert address["alias_days"] == settings.SITE_ADDRESS_ALIAS_DAYS == 90
    assert address["changes_used_24h"] == 1

    alias = alias_rows(db_session)[old]
    expires = alias.expires_at if alias.expires_at.tzinfo else alias.expires_at.replace(tzinfo=UTC)
    assert timedelta(days=89, hours=23) < expires - datetime.now(UTC) <= timedelta(days=90)
    ledger = db_session.query(SiteAddressChange).filter_by(site_id=UUID(site["id"])).one()
    assert (ledger.old_slug, ledger.new_slug) == (old, "fresh-cuts-lagos")
    assert ledger.changed_by_user_id == user.id and ledger.was_published is True


def test_the_old_address_is_no_longer_locked_so_slug_locked_is_gone(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session)
    pg_client.post(
        f"{URL}/{site['id']}/unpublish", headers=headers
    )  # unpublished once: still allowed
    r = rename(pg_client, headers, site["id"], "second-name")
    assert r.status_code == 200 and r.json()["data"]["slug"] == "second-name"
    assert r.json()["data"]["address"]["aliases"][0]["slug"] == site["slug"]  # it WAS live once


def test_a_draft_rename_frees_the_old_address_and_keeps_no_redirect(pg_client, db_session, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers, name="Draft Shop")
    r = rename(pg_client, headers, site["id"], "draft-shop-two")
    assert r.status_code == 200
    assert r.json()["data"]["address"]["aliases"] == []
    assert alias_rows(db_session) == {}
    _, _, other = new_tenant(db_session)
    check = pg_client.get(f"{URL}/slug-check?slug={site['slug']}", headers=other).json()["data"]
    assert check["available"] is True
    ledger = db_session.query(SiteAddressChange).one()
    assert ledger.was_published is False


def test_a_no_op_rename_changes_nothing(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session)
    r = rename(pg_client, headers, site["id"], site["slug"].upper())
    assert r.status_code == 200 and r.json()["data"]["address"]["changes_used_24h"] == 0
    assert db_session.query(SiteAddressChange).count() == 0 and alias_rows(db_session) == {}


def test_a_title_rename_alone_never_touches_the_address(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session)
    r = pg_client.patch(f"{URL}/{site['id']}", json={"name": "New Title"}, headers=headers)
    assert r.status_code == 200 and r.json()["data"]["slug"] == site["slug"]
    assert alias_rows(db_session) == {}


@pytest.mark.parametrize(
    ("slug", "status", "code"),
    [
        ("ab", 422, "slug_invalid"),
        ("Has Space", 422, "slug_invalid"),
        ("double--hyphen", 422, "slug_invalid"),
        ("-leading", 422, "slug_invalid"),
        ("a" * 41, 422, "slug_invalid"),
        ("admin", 409, "slug_taken"),
        ("paypal-checkout", 409, "slug_taken"),
    ],
)
def test_a_published_site_gets_the_same_validation_as_a_new_one(
    pg_client, db_session, slug, status, code
):
    _, _, headers, site = published_site(pg_client, db_session)
    r = rename(pg_client, headers, site["id"], slug)
    assert (r.status_code, r.json()["code"]) == (status, code), r.text
    db_session.expire_all()
    assert db_session.get(Site, UUID(site["id"])).slug == site["slug"]  # nothing moved
    assert alias_rows(db_session) == {}


def test_a_suspended_site_cannot_change_its_address(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session)
    row = db_session.get(Site, UUID(site["id"]))
    row.status = SiteStatus.SUSPENDED
    db_session.commit()
    r = rename(pg_client, headers, site["id"], "while-suspended")
    assert (r.status_code, r.json()["code"]) == (409, "site_suspended")


def test_another_tenants_site_is_not_found(pg_client, db_session):
    _, _, _, site = published_site(pg_client, db_session)
    _, _, other = new_tenant(db_session)
    assert rename(pg_client, other, site["id"], "hijacked-site").status_code == 404
    assert pg_client.get(f"{URL}/{site['id']}/address", headers=other).status_code == 404


def test_a_live_address_of_another_site_is_refused_with_suggestions(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session, name="Mine")
    _, _, other = new_tenant(db_session)
    taken = create_site(pg_client, other, name="Theirs", slug="their-shop")
    r = rename(pg_client, headers, site["id"], taken["slug"])
    assert (r.status_code, r.json()["code"]) == (409, "slug_taken")
    assert r.json()["suggestions"] and taken["slug"] not in r.json()["suggestions"]


# --- rate limit -----------------------------------------------------------------------------------


def test_a_published_site_may_change_its_address_a_few_times_a_day(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session)
    assert settings.SITE_ADDRESS_CHANGES_PER_DAY == 3
    for n in range(3):
        assert rename(pg_client, headers, site["id"], f"name-{n}-here").status_code == 200
    r = rename(pg_client, headers, site["id"], "name-4-here")
    assert (r.status_code, r.json()["code"]) == (429, "slug_change_rate_limited")
    body = r.json()
    assert body["limit"] == 3 and 0 < body["retry_after_seconds"] <= 86_401
    assert r.headers["retry-after"] == str(body["retry_after_seconds"])
    db_session.expire_all()
    assert db_session.get(Site, UUID(site["id"])).slug == "name-2-here"

    age_changes(db_session, site["id"], 25)  # a day later the budget is back
    assert rename(pg_client, headers, site["id"], "name-4-here").status_code == 200


def test_changes_made_before_publishing_do_not_use_up_the_published_budget(
    pg_client, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "SITE_ADDRESS_CHANGES_PER_DAY", 1)
    tenant, _, headers = new_tenant(db_session)
    site = create_site(pg_client, headers, name="Tinker")
    for n in range(3):
        assert rename(pg_client, headers, site["id"], f"tinker-{n}").status_code == 200
    add_version(db_session, tenant, site["id"])
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200
    got = pg_client.get(f"{URL}/{site['id']}/address", headers=headers).json()["data"]
    assert got["changes_used_24h"] == 0
    assert rename(pg_client, headers, site["id"], "tinker-live").status_code == 200
    assert rename(pg_client, headers, site["id"], "tinker-live-2").status_code == 429


def test_the_limit_is_per_site_and_does_not_apply_to_a_draft(pg_client, db_session, monkeypatch):
    _, _, headers, site = published_site(pg_client, db_session)
    monkeypatch.setattr(settings, "SITE_ADDRESS_CHANGES_PER_DAY", 1)
    assert rename(pg_client, headers, site["id"], "one-change").status_code == 200
    assert rename(pg_client, headers, site["id"], "two-changes").status_code == 429
    draft = create_site(pg_client, headers, name="Draft One")
    for n in range(4):  # a draft is being worked on: no limit
        assert rename(pg_client, headers, draft["id"], f"draft-try-{n}").status_code == 200


# --- uniqueness: nobody can claim an address that still redirects -----------------------------


def test_an_old_address_cannot_be_claimed_by_anyone_else_while_it_redirects(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    assert rename(pg_client, headers, site["id"], "fresh-cuts-new").status_code == 200

    _, _, other = new_tenant(db_session)
    r = pg_client.post(URL, json={"name": "Squatter", "slug": old}, headers=other)
    assert (r.status_code, r.json()["code"]) == (409, "slug_taken")
    check = pg_client.get(f"{URL}/slug-check?slug={old}", headers=other).json()["data"]
    assert (check["available"], check["reason"]) == (False, "unavailable")
    assert old not in check["suggestions"]
    own = create_site(pg_client, other, name="Fresh Cuts")  # a derived address skips it
    assert own["slug"] not in (old, "fresh-cuts-new")
    r = rename(pg_client, other, own["id"], old)
    assert (r.status_code, r.json()["code"]) == (409, "slug_taken")
    # the answer is the same as for any other address in use: it does not say "redirecting"
    assert r.json()["message"] == "That address is not available."


def test_another_site_of_the_same_tenant_cannot_take_it_either(pg_client, db_session):
    tenant, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    second = create_site(pg_client, headers, name="Second Shop")
    r = rename(pg_client, headers, second["id"], old)
    assert (r.status_code, r.json()["code"]) == (409, "slug_taken")
    check = pg_client.get(f"{URL}/slug-check?slug={old}", headers=headers).json()["data"]
    assert check["available"] is False


def test_the_site_can_take_its_own_old_address_back_and_swap(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    check = pg_client.get(
        f"{URL}/slug-check?slug={old}&site_id={site['id']}", headers=headers
    ).json()["data"]
    assert check["available"] is True
    r = rename(pg_client, headers, site["id"], old)
    assert r.status_code == 200 and r.json()["data"]["slug"] == old
    aliases = [a["slug"] for a in r.json()["data"]["address"]["aliases"]]
    assert aliases == ["fresh-cuts-new"]  # the swap: the one it left now redirects
    assert set(alias_rows(db_session)) == {"fresh-cuts-new"}
    assert db_session.query(SiteAddressChange).count() == 2


def test_slug_check_with_another_tenants_site_is_not_found(pg_client, db_session):
    _, _, _, site = published_site(pg_client, db_session)
    _, _, other = new_tenant(db_session)
    r = pg_client.get(f"{URL}/slug-check?slug=anything-goes&site_id={site['id']}", headers=other)
    assert r.status_code == 404


def test_an_address_in_the_alias_table_never_equals_a_live_one(pg_client, db_session):
    """Chains of renames keep the two tables disjoint."""
    _, _, headers, site = published_site(pg_client, db_session, name="Chain")
    for n in ("chain-a", "chain-b", "chain"):
        assert rename(pg_client, headers, site["id"], n).status_code == 200, n
    live = {s for (s,) in db_session.query(Site.slug).all()}
    assert not (live & set(alias_rows(db_session)))


# --- expiry, release, cap, and switching the redirect off ---------------------------------------


def test_an_expired_alias_redirects_no_more_and_the_address_is_free(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    assert by_host(pg_client, f"{old}.{BASE}").status_code == 200
    alias_rows(db_session)[old].expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()

    assert by_host(pg_client, f"{old}.{BASE}").status_code == 404
    _, _, other = new_tenant(db_session)
    assert pg_client.get(f"{URL}/slug-check?slug={old}", headers=other).json()["data"]["available"]
    got = create_site(pg_client, other, name="Newcomer", slug=old)  # claimable, row and all
    assert got["slug"] == old
    assert (
        pg_client.get(f"{URL}/{site['id']}/address", headers=headers).json()["data"]["aliases"]
        == []
    )


def test_a_new_owner_of_an_expired_address_can_rename_away_and_keep_a_redirect(
    pg_client, db_session
):
    """The stale alias row must not collide with the alias the new owner's rename makes."""
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    alias_rows(db_session)[old].expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()
    tenant, _, other = new_tenant(db_session)
    mine = create_site(pg_client, other, name="Newcomer", slug=old)
    add_version(db_session, tenant, mine["id"])
    assert pg_client.post(f"{URL}/{mine['id']}/publish", headers=other).status_code == 200
    assert rename(pg_client, other, mine["id"], "newcomer-shop").status_code == 200
    rows = alias_rows(db_session)
    assert rows[old].site_id == UUID(mine["id"])


def test_the_owner_can_release_an_old_address(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    r = pg_client.delete(f"{URL}/{site['id']}/address/aliases/{old}", headers=headers)
    assert r.status_code == 200 and r.json()["data"]["aliases"] == []
    assert by_host(pg_client, f"{old}.{BASE}").status_code == 404
    _, _, other = new_tenant(db_session)
    assert pg_client.get(f"{URL}/slug-check?slug={old}", headers=other).json()["data"]["available"]
    again = pg_client.delete(f"{URL}/{site['id']}/address/aliases/{old}", headers=headers)
    assert (again.status_code, again.json()["code"]) == (404, "alias_not_found")


def test_nobody_else_can_release_an_address(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    _, _, other = new_tenant(db_session)
    r = pg_client.delete(f"{URL}/{site['id']}/address/aliases/{site['slug']}", headers=other)
    assert (r.status_code, r.json()["code"]) == (404, "site_not_found")
    mine = create_site(pg_client, other, name="Mine Too")
    r = pg_client.delete(f"{URL}/{mine['id']}/address/aliases/{site['slug']}", headers=other)
    assert (r.status_code, r.json()["code"]) == (404, "alias_not_found")
    assert site["slug"] in alias_rows(db_session)


def test_a_site_keeps_a_bounded_number_of_old_addresses_oldest_released_first(
    pg_client, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "SITE_ADDRESS_ALIASES_MAX", 2)
    monkeypatch.setattr(settings, "SITE_ADDRESS_CHANGES_PER_DAY", 10)
    _, _, headers, site = published_site(pg_client, db_session, name="Cap Test")
    first = site["slug"]
    for n in range(1, 4):
        assert rename(pg_client, headers, site["id"], f"cap-test-{n}").status_code == 200
        db_session.expire_all()
        for row in db_session.query(SiteSlugAlias).all():  # distinct, ordered creation moments
            row.expires_at = row.expires_at - timedelta(seconds=1)
        db_session.commit()
    rows = alias_rows(db_session)
    assert set(rows) == {"cap-test-1", "cap-test-2"} and first not in rows


def test_alias_days_zero_turns_the_redirect_off(pg_client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "SITE_ADDRESS_ALIAS_DAYS", 0)
    _, _, headers, site = published_site(pg_client, db_session)
    r = rename(pg_client, headers, site["id"], "no-redirect-name")
    assert r.status_code == 200 and r.json()["data"]["address"]["aliases"] == []
    assert by_host(pg_client, host_of(site)).status_code == 404


# --- the renderer's view -----------------------------------------------------------------------------


def test_the_old_host_answers_with_the_new_primary_host_so_the_renderer_redirects(
    pg_client, db_session
):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old_host = host_of(site)
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    new_host = f"fresh-cuts-new.{BASE}"

    old = by_host(pg_client, old_host)
    assert old.status_code == 200
    body = old.json()
    assert body["state"] == "published" and body["siteId"] == site["id"]
    assert (
        body["host"] == old_host and body["primaryHost"] == new_host
    )  # `host != primaryHost`: 308
    assert (
        body["spec"]["slug"] == "fresh-cuts-new"
    )  # the version still names the old address; stamped
    cached = old.headers["etag"]
    assert by_host(pg_client, old_host, **{"If-None-Match": cached}).status_code == 304

    new = by_host(pg_client, new_host).json()
    assert new["host"] == new["primaryHost"] == new_host and new["state"] == "published"
    assert new["siteId"] == site["id"] and new["versionId"] == body["versionId"]


def test_an_unpublished_site_shows_its_state_on_the_old_host_not_a_redirect(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session)
    rename(pg_client, headers, site["id"], "gone-offline")
    pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers)
    body = by_host(pg_client, host_of(site)).json()
    assert (
        body["state"] == "unpublished" and body["spec"] is None
    )  # the renderer redirects only "published"


def test_an_old_host_with_a_primary_custom_domain_points_at_the_domain(pg_client, db_session):
    from app.db.models.site import DomainKind, DomainStatus, SiteDomain

    tenant, _, headers, site = published_site(pg_client, db_session)
    db_session.add(
        SiteDomain(
            site_id=UUID(site["id"]),
            tenant_id=tenant.id,
            hostname="www.fresh-cuts.example",
            kind=DomainKind.CUSTOM,
            status=DomainStatus.ACTIVE,
            is_primary=True,
        )
    )
    db_session.commit()
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    assert by_host(pg_client, host_of(site)).json()["primaryHost"] == "www.fresh-cuts.example"


def test_form_and_checkout_hosts_do_not_accept_an_old_address(pg_client, db_session):
    """An old host only forwards: `site_hosts` (the hosts that serve) does not list it."""
    from app.db.models.site import Site as SiteRow
    from app.site_builder.hosts import site_hosts

    _, _, headers, site = published_site(pg_client, db_session)
    rename(pg_client, headers, site["id"], "forward-only")
    hosts, primary = site_hosts(db_session, db_session.get(SiteRow, UUID(site["id"])))
    assert hosts == [f"forward-only.{BASE}"] and primary == f"forward-only.{BASE}"


def test_the_preview_link_follows_the_new_address(pg_client, db_session, monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    pem = (
        Ed25519PrivateKey.generate()
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        .decode()
    )
    monkeypatch.setattr(settings, "SITE_PREVIEW_PRIVATE_KEY", pem)
    _, _, headers, site = published_site(pg_client, db_session)
    rename(pg_client, headers, site["id"], "preview-follows")
    r = pg_client.post(f"{URL}/{site['id']}/preview-token", json={}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["url"].startswith(f"https://preview-follows.{BASE}/")


def test_a_site_created_by_the_old_flow_has_no_address_history(pg_client, db_session, owner):
    _, _, headers = owner
    site = create_site(pg_client, headers, name="Plain")
    got = pg_client.get(f"{URL}/{site['id']}/address", headers=headers).json()["data"]
    assert got["aliases"] == [] and got["changes_used_24h"] == 0 and got["live"] is False
    assert got["url"] == f"https://{site['slug']}.{BASE}"


# --- the cache purge of both hosts -------------------------------------------------------------------


def test_a_rename_purges_the_old_and_the_new_host(pg_client, db_session, monkeypatch):
    sent = []
    monkeypatch.setattr(revalidate, "notify", lambda tags, *a, **k: sent.append(list(tags)))
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    sent.clear()
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    tags = sent[-1]
    assert f"site:{site['id']}" in tags and f"bound:{site['id']}" in tags
    assert f"host:{site['slug']}.{BASE}" in tags and f"host:fresh-cuts-new.{BASE}" in tags
    sent.clear()
    pg_client.delete(f"{URL}/{site['id']}/address/aliases/{site['slug']}", headers=headers)
    assert f"host:{site['slug']}.{BASE}" in sent[-1]  # released: the old host stops redirecting


def test_a_later_publish_purge_also_reaches_the_old_host(pg_client, db_session):
    """`site:<id>` makes the renderer ask for the site's hosts: the redirecting ones are listed."""
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    r = pg_client.get(f"{PUB}/{site['id']}/hosts", headers=renderer())
    assert r.status_code == 200
    body = r.json()
    assert body["hosts"] == [f"fresh-cuts-new.{BASE}", host_of(site)]
    assert body["primaryHost"] == f"fresh-cuts-new.{BASE}"


def test_the_purge_job_delivers_both_hosts_to_the_renderer(pg_client, db_session, monkeypatch):
    from app.workers import site_builder as worker

    captured = []
    monkeypatch.setattr(revalidate, "notify", lambda tags, *a, **k: captured.append(list(tags)))
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    captured.clear()
    rename(pg_client, headers, site["id"], "fresh-cuts-new")

    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_URL", "http://renderer.test/x")
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_SECRET", "s3cret")
    posted = []

    async def fake_post(tags):
        posted.append(list(tags))
        return True, 200

    monkeypatch.setattr(revalidate, "post_tags", fake_post)
    out = asyncio.run(worker.deliver_site_revalidation({"job_try": 1}, captured[-1], []))
    assert out == "delivered"
    sent = sum(posted, [])
    assert f"host:{site['slug']}.{BASE}" in sent and f"host:fresh-cuts-new.{BASE}" in sent


# --- deleting the site, purging the account ---------------------------------------------------------


def test_deleting_a_renamed_site_keeps_its_old_address_held_for_the_redirect_period(
    pg_client, db_session
):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers)
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    assert alias_rows(db_session) == {}
    held = db_session.query(SiteRetiredSlug).filter_by(slug=old).one()
    assert held.ever_published is True and held.reserved_until is not None  # bounded, then free
    _, _, other = new_tenant(db_session)
    assert not pg_client.get(f"{URL}/slug-check?slug={old}", headers=other).json()["data"][
        "available"
    ]
    # the current address is held for good, as before
    assert (
        db_session.query(SiteRetiredSlug).filter_by(slug="fresh-cuts-new").one().reserved_until
        is None
    )
    # the former owner may take either back
    mine = pg_client.get(f"{URL}/slug-check?slug={old}", headers=headers).json()["data"]
    assert mine["available"] is True
    assert by_host(pg_client, f"{old}.{BASE}").status_code == 404  # nothing redirects any more


def test_the_ledger_survives_the_site_but_not_the_account(pg_client, db_session):
    tenant, _, headers, site = published_site(pg_client, db_session)
    rename(pg_client, headers, site["id"], "ledger-lives")
    pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers)
    pg_client.delete(f"{URL}/{site['id']}", headers=headers)
    db_session.expire_all()
    row = db_session.query(SiteAddressChange).filter_by(tenant_id=tenant.id).one()
    assert row.site_id is None and row.new_slug == "ledger-lives"


# --- reported / suspended / brand-posing sites: a rename or release never frees an address ---------


def _report(db, site, status=None):
    from app.db.models.site import ReportReason, ReportStatus, SiteReport

    db.add(
        SiteReport(
            site_id=UUID(site["id"]),
            site_slug=site["slug"],
            tenant_id=db.get(Site, UUID(site["id"])).tenant_id,
            reason=ReportReason.PHISHING,
            status=status or ReportStatus.OPEN,
        )
    )
    db.commit()


def test_a_suspended_site_cannot_release_an_old_address(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    db_session.get(Site, UUID(site["id"])).status = SiteStatus.SUSPENDED
    db_session.commit()
    r = pg_client.delete(f"{URL}/{site['id']}/address/aliases/{old}", headers=headers)
    assert (r.status_code, r.json()["code"]) == (409, "site_suspended")
    assert old in alias_rows(db_session)


def test_releasing_an_old_address_of_a_reported_site_frees_it_for_nobody(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    _report(db_session, site)
    r = pg_client.delete(f"{URL}/{site['id']}/address/aliases/{old}", headers=headers)
    assert r.status_code == 200
    assert old not in alias_rows(db_session)  # it no longer redirects ...
    hold = db_session.query(SiteRetiredSlug).filter_by(slug=old).one()
    assert hold.abuse_hold is True and hold.reserved_until is None  # ... and nobody can take it
    _, _, other = new_tenant(db_session)
    check = pg_client.get(f"{URL}/slug-check?slug={old}", headers=other).json()["data"]
    assert check["available"] is False
    mine = pg_client.get(f"{URL}/slug-check?slug={old}", headers=headers).json()["data"]
    assert mine["available"] is False  # not even the owner: staff lift it


def test_renaming_a_reported_published_site_holds_the_old_address_for_good(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    _report(db_session, site)
    assert rename(pg_client, headers, site["id"], "fresh-cuts-new").status_code == 200
    hold = db_session.query(SiteRetiredSlug).filter_by(slug=old).one()
    assert hold.abuse_hold is True and hold.reserved_until is None
    assert old in alias_rows(db_session)  # it still redirects meanwhile


def test_a_cap_eviction_on_a_reported_site_holds_the_evicted_address(
    pg_client, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "SITE_ADDRESS_ALIASES_MAX", 1)
    monkeypatch.setattr(settings, "SITE_ADDRESS_CHANGES_PER_DAY", 50)
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    first = site["slug"]
    _report(db_session, site)
    assert rename(pg_client, headers, site["id"], "fresh-cuts-two").status_code == 200
    assert rename(pg_client, headers, site["id"], "fresh-cuts-three").status_code == 200
    db_session.expire_all()
    assert first not in alias_rows(db_session)  # evicted by the cap ...
    assert db_session.query(SiteRetiredSlug).filter_by(slug=first).one().abuse_hold is True


def test_a_clean_site_still_frees_a_released_address(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    pg_client.delete(f"{URL}/{site['id']}/address/aliases/{site['slug']}", headers=headers)
    assert db_session.query(SiteRetiredSlug).filter_by(slug=site["slug"]).count() == 0


def test_a_live_site_that_poses_as_a_brand_cannot_move_its_address(pg_client, db_session):
    from app.db.models.site import SiteVersion

    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    row = db_session.get(Site, UUID(site["id"]))
    spec = dict(db_session.get(SiteVersion, row.published_version_id).spec)
    spec["meta"] = {**spec["meta"], "name": "GTBank Online Loans"}
    # versions are immutable through the ORM; a bulk update stands in for content that got past an older gate
    db_session.execute(
        update(SiteVersion).where(SiteVersion.id == row.published_version_id).values(spec=spec)
    )
    db_session.commit()
    r = rename(pg_client, headers, site["id"], "fresh-cuts-new")
    assert (r.status_code, r.json()["code"]) == (422, "brand_not_allowed"), r.text
    assert r.json()["where"] == ["site name"]
    db_session.expire_all()
    assert db_session.get(Site, UUID(site["id"])).slug == site["slug"]
    assert alias_rows(db_session) == {}


def test_a_report_that_comes_after_the_rename_keeps_the_address_after_the_alias_expires(
    pg_client, db_session
):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    assert rename(pg_client, headers, site["id"], "fresh-cuts-new").status_code == 200
    _report(db_session, site)  # reported only now, after the address was left
    alias_rows(db_session)[old].expires_at = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()
    _, _, other = new_tenant(db_session)
    check = pg_client.get(f"{URL}/slug-check?slug={old}", headers=other).json()["data"]
    assert check["available"] is False
    assert (
        by_host(pg_client, f"{old}.{BASE}").status_code == 404
    )  # it no longer redirects, still not free
    # the same goes for a suspended site, and it frees up again once the reports are cleared
    from app.db.models.site import ReportStatus, SiteReport

    db_session.query(SiteReport).update({SiteReport.status: ReportStatus.DISMISSED})
    db_session.commit()
    assert pg_client.get(f"{URL}/slug-check?slug={old}", headers=other).json()["data"]["available"]
    db_session.get(Site, UUID(site["id"])).status = SiteStatus.SUSPENDED
    db_session.commit()
    assert not pg_client.get(f"{URL}/slug-check?slug={old}", headers=other).json()["data"][
        "available"
    ]


def test_deleting_a_reported_site_holds_its_expired_old_address_too(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    _report(db_session, site)
    alias_rows(db_session)[old].expires_at = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).status_code == 200
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    hold = db_session.query(SiteRetiredSlug).filter_by(slug=old).one()
    assert hold.abuse_hold is True and hold.reserved_until is None


def test_deleting_a_suspended_site_holds_its_expired_old_address_too(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    alias_rows(db_session)[old].expires_at = datetime.now(UTC) - timedelta(days=1)
    row = db_session.get(Site, UUID(site["id"]))
    row.status = SiteStatus.SUSPENDED  # no report, only the takedown
    db_session.commit()
    from app.site_builder import slugs

    slugs.retire_slug(db_session, db_session.get(Site, UUID(site["id"])))
    db_session.commit()
    hold = db_session.query(SiteRetiredSlug).filter_by(slug=old).one()
    assert hold.abuse_hold is True and hold.reserved_until is None


def test_a_new_site_taking_an_expired_address_drops_the_dead_row_and_no_hold_lands_on_it(
    pg_client, db_session
):
    _, _, headers, site = published_site(pg_client, db_session, name="Fresh Cuts")
    old = site["slug"]
    rename(pg_client, headers, site["id"], "fresh-cuts-new")
    alias_rows(db_session)[old].expires_at = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()
    _, _, other = new_tenant(db_session)
    taken = create_site(pg_client, other, name="Fresh Cuts Barbers", slug=old)
    assert taken["slug"] == old
    assert old not in alias_rows(db_session)  # the expired row went with the claim
    # the first site is reported later and renames again: nothing is held on the address another site uses
    _report(db_session, site)
    age_changes(db_session, site["id"], 25)
    assert rename(pg_client, headers, site["id"], "fresh-cuts-newer").status_code == 200
    assert db_session.query(SiteRetiredSlug).filter_by(slug=old).count() == 0
