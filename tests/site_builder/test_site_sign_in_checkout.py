"""Slice D: checkout under a session, what the renderer is told, the owner's switch, and the job that
hashes the addresses of orders written without one."""

# ruff: noqa: F811  (fixtures imported from other test modules are named again as parameters)

from uuid import UUID

import pytest
from sqlalchemy import select, text

from app.core.config import settings
from app.db.models.audit import AuditLog
from app.db.models.site import Site
from app.db.models.user import UserRole
from app.site_builder import buyer_keys
from app.workers import site_sign_in_emails as worker
from app.workers.document_processor import WorkerSettings
from tests.entitlements.helpers import make_user
from tests.site_builder.buyer_helpers import (  # noqa: F401  (fixtures)
    account_url,
    new_shop,
    sign_in_on,
    signed_in,
)
from tests.site_builder.commerce_helpers import (
    BUYER,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    checkout_body,
    get_config,
    make_order,
    paystack,  # noqa: F401  (fixture)
    post_checkout,
    post_quote,
    renderer_headers,
)
from tests.site_builder.conftest import URL, new_tenant
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture)
    host_of,
    public_api_settings,
)
from tests.site_builder.test_site_checkout import orders_of, shop  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures("sign_in_on")


def row_of(db, site: dict) -> Site:
    return db.get(Site, UUID(site["id"]), populate_existing=True)


def require(db, site: dict, value: bool = True) -> None:
    row_of(db, site).buyers_must_sign_in = value
    db.commit()


def code(r) -> tuple[int, str]:
    return r.status_code, r.json()["error"]["code"]


def session_of(client, db, site: dict, email="ada@example.com") -> dict:
    """Just the session header."""
    headers = signed_in(client, db, row_of(db, site), email)
    return {"X-Luran-Session": headers["X-Luran-Session"]}


def nothing_happened(db, tenant, paystack) -> None:
    assert orders_of(db, tenant) == []
    assert paystack.calls_to("/transaction/initialize") == []


# --- checkout ------------------------------------------------------------------------------------------


def test_required_site_refuses_guest_at_the_api(pg_client, db_session, shop, paystack):
    tenant, site, host, rice, _ = shop
    require(db_session, site)
    r = post_checkout(pg_client, host, checkout_body((rice, 1)))
    assert code(r) == (401, "sign_in_required")
    nothing_happened(db_session, tenant, paystack)
    assert post_quote(pg_client, host, {"items": checkout_body((rice, 1))["items"]}).is_success

    session = session_of(pg_client, db_session, site)
    r = post_checkout(pg_client, host, checkout_body((rice, 1)), **session)
    assert r.status_code == 201, r.text


def test_a_guest_order_is_hashed_for_the_buyers_account(pg_client, db_session, shop):
    tenant, site, host, rice, _ = shop
    r = post_checkout(pg_client, host, checkout_body((rice, 1)))
    assert r.status_code == 201, r.text
    (order,) = orders_of(db_session, tenant)
    assert order.buyer_email_hash == buyer_keys.email_hash(order.site_id, "ada@example.com")


def test_revoked_session_refused_even_on_replay(pg_client, db_session, shop, paystack):
    tenant, site, host, rice, _ = shop
    session = session_of(pg_client, db_session, site)
    key = {"Idempotency-Key": "a-double-click-0001"}
    body = checkout_body((rice, 1))

    def post(**headers):
        return post_checkout(pg_client, host, body, ip="203.0.113.5", **key, **headers)

    assert post(**session).status_code == 201
    assert post(**session).headers["idempotent-replayed"] == "true"
    r = pg_client.post(
        account_url(row_of(db_session, site), "/sign-out"),
        json={},
        headers={**renderer_headers(), **session},
    )
    assert r.status_code == 204

    assert code(post(**session)) == (401, "session_expired")
    require(db_session, site)
    assert code(post()) == (401, "sign_in_required")
    assert len(orders_of(db_session, tenant)) == 1
    assert len(paystack.calls_to("/transaction/initialize")) == 1


def test_a_session_that_does_not_resolve_is_refused_required_or_not(
    pg_client, db_session, shop, paystack
):
    tenant, site, host, rice, _ = shop
    for bad in ("", "nonsense", "A" * 43):
        r = post_checkout(pg_client, host, checkout_body((rice, 1)), **{"X-Luran-Session": bad})
        assert code(r) == (401, "session_expired"), bad
    nothing_happened(db_session, tenant, paystack)


def test_session_email_overrides_body(pg_client, db_session, shop, paystack):
    tenant, site, host, rice, _ = shop
    session = session_of(pg_client, db_session, site, "real@example.com")
    other = checkout_body((rice, 1), buyer={**BUYER, "email": "someone-else@example.com"})
    assert post_checkout(pg_client, host, other, **session).status_code == 201
    without = {k: v for k, v in BUYER.items() if k != "email"}
    r = post_checkout(pg_client, host, checkout_body((rice, 2), buyer=without), **session)
    assert r.status_code == 201, r.text

    made = orders_of(db_session, tenant)
    assert {o.buyer["email"] for o in made} == {"real@example.com"}
    assert {o.buyer_email_hash for o in made} == {
        buyer_keys.email_hash(made[0].site_id, "real@example.com")
    }
    assert {c["json"]["email"] for c in paystack.calls_to("/transaction/initialize")} == {
        "real@example.com"
    }


def test_flag_off_ignores_requirement(pg_client, db_session, shop, monkeypatch):
    tenant, site, host, rice, _ = shop
    session = session_of(pg_client, db_session, site)
    require(db_session, site)
    monkeypatch.setattr(settings, "SITE_SIGN_IN_ENABLED", False)
    r = post_checkout(pg_client, host, checkout_body((rice, 1)))
    assert r.status_code == 201, r.text
    # a cookie left from before: told to drop it, then the buyer carries on as a guest
    r = post_checkout(pg_client, host, checkout_body((rice, 1)), **session)
    assert code(r) == (401, "session_expired")


# --- what the renderer is told -------------------------------------------------------------------------


def test_secure_host_and_config_name_sign_in(pg_client, db_session, shop, monkeypatch):
    _, site, host, _, _ = shop

    def told():
        r = pg_client.get(
            "/api/v1/public/sites/secure-host", params={"host": host}, headers=renderer_headers()
        )
        config = get_config(pg_client, host_of(site)).json()
        return r.json()["signIn"], config["account_url"]

    url = f"https://{host}/_luran/account"
    assert told() == ({"enabled": True, "required": False}, url)
    require(db_session, site)
    assert told() == ({"enabled": True, "required": True}, url)
    monkeypatch.setattr(settings, "SITE_SIGN_IN_ENABLED", False)
    assert told() == ({"enabled": False, "required": False}, None)


# --- the owner's switch --------------------------------------------------------------------------------


def switch(client, site_id, body, headers):
    return client.put(f"{URL}/{site_id}/buyer-sign-in", json=body, headers=headers)


def test_owner_switch(pg_client, db_session, shop):
    tenant, site, host, rice, _ = shop
    headers = make_user(db_session, tenant)[1]

    def carried() -> bool:
        """`buyers_must_sign_in` as the dashboard reads it."""
        listed = pg_client.get(URL, headers=headers).json()["data"][0]
        read = pg_client.get(f"{URL}/{site['id']}", headers=headers).json()["data"]
        assert listed["buyers_must_sign_in"] is read["buyers_must_sign_in"]
        return read["buyers_must_sign_in"]

    assert carried() is False
    r = switch(pg_client, site["id"], {"required": True}, headers)
    assert (r.status_code, r.json()) == (200, {"data": {"required": True, "available": True}})
    assert carried() is True
    r = post_checkout(pg_client, host, checkout_body((rice, 1)))
    assert code(r) == (401, "sign_in_required")
    r = switch(pg_client, site["id"], {"required": False}, headers)
    assert (r.status_code, r.json()) == (200, {"data": {"required": False, "available": True}})
    assert carried() is False
    logged = db_session.execute(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id, AuditLog.action == "site_buyer_sign_in_changed"
        )
    ).scalars()
    assert len(list(logged)) == 2


@pytest.mark.parametrize(
    "shop_kind, works", [({}, True), ({"keys": False}, False), ({"published": False}, False)]
)
def test_available_says_whether_sign_in_works_for_this_site(
    pg_client, db_session, shop_kind, works
):
    tenant, site = new_shop(db_session, **shop_kind)
    headers = make_user(db_session, tenant)[1]
    for required in (True, False):
        r = switch(pg_client, site.id, {"required": required}, headers)
        assert (r.status_code, r.json()) == (
            200,
            {"data": {"required": required, "available": works}},
        )


def test_who_may_turn_it_on(pg_client, db_session, shop, monkeypatch):
    tenant, site, _, _, _ = shop
    headers = make_user(db_session, tenant)[1]
    _, _, stranger = new_tenant(db_session, "professional")
    for value in (True, False):
        r = switch(pg_client, site["id"], {"required": value}, stranger)
        assert (r.status_code, r.json()["code"]) == (404, "site_not_found")
    for body in ({}, {"required": "yes"}, {"required": 1}, {"required": True, "extra": 1}):
        assert switch(pg_client, site["id"], body, headers).status_code == 422, body
    for role in (UserRole.SUPPORT_AGENT, UserRole.VIEWER):
        agent = make_user(db_session, tenant, role=role)[1]
        assert switch(pg_client, site["id"], {"required": True}, agent).status_code == 403
    assert switch(pg_client, site["id"], {"required": True}, {}).status_code in (401, 403)
    assert row_of(db_session, site).buyers_must_sign_in is False


def test_turning_it_off_is_always_allowed(pg_client, db_session, shop, monkeypatch):
    tenant, site, _, _, _ = shop
    headers = make_user(db_session, tenant)[1]

    def try_on_then_off():
        require(db_session, site)
        on = switch(pg_client, site["id"], {"required": True}, headers)
        off = switch(pg_client, site["id"], {"required": False}, headers)
        assert off.status_code == 200 and off.json()["data"]["required"] is False
        assert row_of(db_session, site).buyers_must_sign_in is False
        return on

    monkeypatch.setattr(settings, "SITE_SIGN_IN_ENABLED", False)
    on = try_on_then_off()
    assert (on.status_code, on.json()["code"]) == (409, "sign_in_unavailable")
    monkeypatch.setattr(settings, "SITE_SIGN_IN_ENABLED", True)
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    assert try_on_then_off().status_code == 503
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", True)
    tenant.subscription_tier = "free"  # a lapsed plan
    tenant.capabilities.can_publish_site = False
    db_session.commit()
    on = try_on_then_off()
    assert (on.status_code, on.json()["code"]) == (403, "feature_not_in_plan")


# --- addresses of orders written without a hash ---------------------------------------------------------


def test_fill_hashes_idempotent(db_session, shop, monkeypatch):
    tenant, site, _, _, _ = shop
    row = row_of(db_session, site)
    made = {
        "plain": make_order(db_session, tenant, row, buyer={**BUYER, "email": " Ada@Example.com "}),
        "none": make_order(db_session, tenant, row, buyer={"name": "No address"}),
        "third": make_order(db_session, tenant, row),
        "broken": make_order(db_session, tenant, row),
        "done": make_order(db_session, tenant, row),
    }
    made["done"].buyer_email_hash = "f" * 64
    db_session.commit()
    ids = {name: order.id for name, order in made.items()}
    db_session.execute(
        text("UPDATE site_orders SET buyer = 'not a ciphertext' WHERE id = :id"),
        {"id": ids["broken"]},
    )
    db_session.commit()

    def hashes() -> dict:
        db_session.rollback()
        query = text("SELECT id, buyer_email_hash FROM site_orders WHERE site_id = :s")
        found = dict(db_session.execute(query, {"s": row.id}).all())
        return {name: found[i] for name, i in ids.items()}

    monkeypatch.setattr(settings, "SITE_BUYER_EMAIL_PEPPER", "")
    assert worker.fill_order_hashes(db_session) == 0
    assert hashes()["plain"] is None
    monkeypatch.setattr(settings, "SITE_BUYER_EMAIL_PEPPER", "p" * 32)
    monkeypatch.setattr(settings, "SITE_SIGN_IN_ENABLED", False)  # runs with the switch off too

    assert worker.fill_order_hashes(db_session, batch=2) == 2
    assert worker.fill_order_hashes(db_session, batch=2) == 1
    assert worker.fill_order_hashes(db_session, batch=2) == 0

    # what cannot be read stays unhashed: a wrong key on a worker must not mark every order as having
    # no address for good
    assert hashes() == {
        "plain": buyer_keys.email_hash(row.id, "ada@example.com"),
        "third": buyer_keys.email_hash(row.id, "ada@example.com"),
        "none": "",
        "broken": None,
        "done": "f" * 64,
    }


def test_the_main_worker_fills_them_every_minute():
    (job,) = [c for c in WorkerSettings.cron_jobs if c.name.endswith("fill_site_order_hashes")]
    assert job.minute == set(range(60)) and job.max_tries == 1
