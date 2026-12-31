"""Slice B, the owner's side: delivery zones, pickup and discount codes (`/api/v1/site-payments/...`)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core.config import settings
from app.db.models.audit import AuditLog
from app.db.models.site_commerce import SiteDiscountCode, SiteShopSettings
from app.db.models.user import UserRole
from app.site_builder import shop
from tests.site_builder.commerce_helpers import (
    CODES_URL,
    SHOP_URL,
    make_code,
    make_offering,
    set_currency,
)
from tests.site_builder.conftest import new_tenant
from tests.site_builder.public_helpers import public_api_settings  # noqa: F401


@pytest.fixture
def owner(db_session):
    tenant, user, headers = new_tenant(db_session, "professional")
    return tenant, headers


def put_shop(client, headers, zones, pickup=False, currency="NGN"):
    body = {"delivery_zones": zones, "pickup_enabled": pickup, "currency": currency}
    return client.put(SHOP_URL, json=body, headers=headers)


def later(days=10) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def code_body(**over):
    return {
        "code": "SAVE10",
        "kind": "percent",
        "value": 10,
        "ends_at": later(),
        "max_uses": 5,
        "currency": "NGN",  # what the owner's form showed
        **over,
    }


def post_code(client, headers, **over):
    return client.post(CODES_URL, json=code_body(**over), headers=headers)


def audit(db, tenant, action):
    db.expire_all()
    return (
        db.query(AuditLog).filter(AuditLog.tenant_id == tenant.id, AuditLog.action == action).all()
    )


# --- shop settings --------------------------------------------------------------------------------------


def test_a_shop_with_nothing_saved_has_no_zones_and_no_pickup(pg_client, owner):
    _, headers = owner
    r = pg_client.get(SHOP_URL, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "data": {
            "delivery_zones": [],
            "pickup_enabled": False,
            "currency": "NGN",
            "zones_currency": None,
        }
    }


def test_saving_zones_gives_each_a_server_made_id_that_stays(pg_client, db_session, owner):
    tenant, headers = owner
    r = put_shop(
        pg_client,
        headers,
        [{"name": "  Island ", "fee_minor": 250_000}, {"name": "Mainland", "fee_minor": 0}],
        pickup=True,
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["pickup_enabled"] is True and data["currency"] == "NGN"
    island, mainland = data["delivery_zones"]
    assert set(island) == {"id", "name", "fee_minor"}
    assert island["name"] == "Island" and island["fee_minor"] == 250_000
    assert mainland["fee_minor"] == 0 and island["id"] != mainland["id"]
    assert pg_client.get(SHOP_URL, headers=headers).json()["data"] == data
    (note,) = audit(db_session, tenant, "site_shop_settings_saved")
    assert note.changes["metadata"] == {"zones": 2, "pickup_enabled": True}

    # an edit keeps the id; a zone without one is new; a zone left out is gone
    r = put_shop(
        pg_client,
        headers,
        [{**island, "name": "Lagos Island", "fee_minor": 300_000}, {"name": "Epe", "fee_minor": 5}],
    )
    assert r.status_code == 200, r.text
    edited, new = r.json()["data"]["delivery_zones"]
    assert edited == {"id": island["id"], "name": "Lagos Island", "fee_minor": 300_000}
    assert new["id"] not in (island["id"], mainland["id"])
    assert r.json()["data"]["pickup_enabled"] is False


@pytest.mark.parametrize(
    "zones",
    [
        [{"name": "", "fee_minor": 1}],
        [{"name": "   ", "fee_minor": 1}],
        [{"name": "x" * 61, "fee_minor": 1}],
        [{"name": "Island", "fee_minor": -1}],
        [{"name": "Island", "fee_minor": 10_000_000_001}],
        [{"name": "Island", "fee_minor": 1.5}],
        [{"name": "Island", "fee_minor": 100.0}],
        [{"name": "Island", "fee_minor": True}],
        [{"name": "Island", "fee_minor": "100"}],
        [{"name": "Island"}],
        [{"fee_minor": 1}],
        [{"name": "Island", "fee_minor": 1, "extra": 1}],
        [{"name": "Island", "fee_minor": 1}, {"name": "ISLAND", "fee_minor": 2}],
        [{"id": "made-up", "name": "Island", "fee_minor": 1}],
        [{"name": f"Zone {n}", "fee_minor": 1} for n in range(21)],
    ],
)
def test_a_bad_zone_list_is_refused_and_nothing_changes(pg_client, db_session, owner, zones):
    tenant, headers = owner
    put_shop(pg_client, headers, [{"name": "Keep me", "fee_minor": 7}])
    r = put_shop(pg_client, headers, zones)
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "invalid_request", r.text
    (kept,) = pg_client.get(SHOP_URL, headers=headers).json()["data"]["delivery_zones"]
    assert kept["name"] == "Keep me"


def test_twenty_zones_and_the_largest_fee_are_allowed(pg_client, owner):
    _, headers = owner
    zones = [{"name": f"Zone {n}", "fee_minor": 10_000_000_000} for n in range(20)]
    assert put_shop(pg_client, headers, zones).status_code == 200


def test_the_same_id_twice_is_refused(pg_client, owner):
    _, headers = owner
    (zone,) = put_shop(pg_client, headers, [{"name": "A", "fee_minor": 1}]).json()["data"][
        "delivery_zones"
    ]
    r = put_shop(pg_client, headers, [zone, {**zone, "name": "B"}])
    assert r.status_code == 422 and r.json()["code"] == "invalid_request"


def test_every_field_must_be_sent(pg_client, owner):
    _, headers = owner
    for body in (
        {"delivery_zones": [], "currency": "NGN"},
        {"pickup_enabled": True, "currency": "NGN"},
        {"delivery_zones": [], "pickup_enabled": True},
        {},
    ):
        r = pg_client.put(SHOP_URL, json=body, headers=headers)
        assert r.status_code == 422 and r.json()["code"] == "invalid_request", r.text


def test_shop_settings_are_the_callers_own(pg_client, db_session, owner):
    tenant, headers = owner
    other, _, other_headers = new_tenant(db_session, "professional")
    (zone,) = put_shop(pg_client, headers, [{"name": "Mine", "fee_minor": 1}]).json()["data"][
        "delivery_zones"
    ]
    assert pg_client.get(SHOP_URL, headers=other_headers).json()["data"]["delivery_zones"] == []
    # another tenant's zone id is not an id of theirs
    r = put_shop(pg_client, other_headers, [zone])
    assert r.status_code == 422
    assert db_session.get(SiteShopSettings, other.id) is None


def test_zones_and_codes_keep_the_currency_they_were_saved_in(pg_client, db_session, owner):
    tenant, headers = owner
    make_offering(db_session, tenant, currency="NGN")
    saved = put_shop(pg_client, headers, [{"name": "Island", "fee_minor": 150_000}])
    assert saved.json()["data"]["zones_currency"] == "NGN"
    old = post_code(pg_client, headers, kind="fixed", value=200_000).json()["data"]
    assert old["currency"] == "NGN"

    set_currency(db_session, tenant, "USD")
    data = pg_client.get(SHOP_URL, headers=headers).json()["data"]
    assert data["currency"] == "USD" and data["zones_currency"] == "NGN"
    assert data["delivery_zones"] == saved.json()["data"]["delivery_zones"]  # still shown
    r = pg_client.patch(f"{CODES_URL}/{old['id']}", json={"active": False}, headers=headers)
    assert r.json()["data"]["currency"] == "NGN"
    new = post_code(pg_client, headers, code="NEW", kind="fixed", value=5, currency="USD")
    assert new.json()["data"]["currency"] == "USD"

    again = put_shop(pg_client, headers, data["delivery_zones"], currency="USD")
    assert again.json()["data"]["zones_currency"] == "USD"
    assert put_shop(pg_client, headers, [], currency="USD").json()["data"]["zones_currency"] is None


# --- a save from a page showing another currency ---------------------------------------------------------

CHANGED = {
    "code": "currency_changed",
    "message": "Your shop's currency changed. Reload the page and check the amounts.",
}


def test_a_stale_page_cannot_stamp_old_fees_with_the_new_currency(pg_client, db_session, owner):
    tenant, headers = owner
    make_offering(db_session, tenant, currency="NGN")
    saved = put_shop(pg_client, headers, [{"name": "Island", "fee_minor": 150_000}]).json()["data"]

    set_currency(db_session, tenant, "USD")
    r = put_shop(pg_client, headers, saved["delivery_zones"], pickup=True, currency="NGN")

    assert r.status_code == 409, r.text
    assert r.json() == CHANGED
    data = pg_client.get(SHOP_URL, headers=headers).json()["data"]
    assert data == {**saved, "currency": "USD"}  # still NGN fees, pickup still off
    assert len(audit(db_session, tenant, "site_shop_settings_saved")) == 1


@pytest.mark.parametrize("kind", ["fixed", "percent"])
def test_a_stale_page_cannot_make_a_code_in_the_new_currency(pg_client, db_session, owner, kind):
    tenant, headers = owner
    make_offering(db_session, tenant, currency="NGN")
    set_currency(db_session, tenant, "USD")

    r = post_code(pg_client, headers, kind=kind, currency="NGN")

    assert r.status_code == 409, r.text
    assert r.json() == CHANGED
    assert db_session.query(SiteDiscountCode).filter_by(tenant_id=tenant.id).count() == 0


def test_the_shown_currency_may_be_in_any_case(pg_client, owner):
    _, headers = owner
    assert put_shop(pg_client, headers, [], currency="ngn").status_code == 200
    r = post_code(pg_client, headers, currency="Ngn")
    assert r.status_code == 201 and r.json()["data"]["currency"] == "NGN", r.text


@pytest.mark.parametrize("currency", [None, "", "NG", "NAIRA", "N1N", " NGN", "NGN\n", 566])
def test_a_currency_that_is_not_three_letters_is_refused(pg_client, db_session, owner, currency):
    tenant, headers = owner
    for r in (
        put_shop(pg_client, headers, [], currency=currency),
        post_code(pg_client, headers, currency=currency),
    ):
        assert r.status_code == 422 and r.json()["code"] == "invalid_request", r.text
    assert db_session.get(SiteShopSettings, tenant.id) is None
    assert db_session.query(SiteDiscountCode).filter_by(tenant_id=tenant.id).count() == 0


def test_a_code_without_a_currency_is_refused(pg_client, db_session, owner):
    tenant, headers = owner
    body = code_body()
    del body["currency"]
    r = pg_client.post(CODES_URL, json=body, headers=headers)
    assert r.status_code == 422 and r.json()["code"] == "invalid_request", r.text
    assert db_session.query(SiteDiscountCode).filter_by(tenant_id=tenant.id).count() == 0


# --- discount codes -------------------------------------------------------------------------------------


def test_creating_a_code_stores_it_upper_case_and_lists_it(pg_client, db_session, owner):
    tenant, headers = owner
    ends = later()
    r = post_code(pg_client, headers, code="  xmas-25 ", ends_at=ends)
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert set(data) == {
        "id",
        "code",
        "kind",
        "value",
        "ends_at",
        "currency",
        "max_uses",
        "used_count",
        "active",
        "created_at",
    }
    assert data["code"] == "XMAS-25" and data["kind"] == "percent" and data["value"] == 10
    assert data["currency"] == "NGN"
    assert data["used_count"] == 0 and data["active"] is True and data["max_uses"] == 5
    assert datetime.fromisoformat(data["ends_at"]) == datetime.fromisoformat(ends)
    listed = pg_client.get(CODES_URL, headers=headers).json()["data"]
    assert listed == [data]
    (note,) = audit(db_session, tenant, "site_discount_code_created")
    assert str(note.resource_id) == data["id"]


@pytest.mark.parametrize("code", ["save10", "SAVE10", " Save10 "])
def test_a_duplicate_code_is_409(pg_client, owner, code):
    _, headers = owner
    assert post_code(pg_client, headers).status_code == 201
    r = post_code(pg_client, headers, code=code)
    assert r.status_code == 409 and r.json()["code"] == "discount_code_exists", r.text


def test_two_tenants_may_use_the_same_code(pg_client, db_session, owner):
    _, headers = owner
    _, _, other_headers = new_tenant(db_session, "professional")
    assert post_code(pg_client, headers).status_code == 201
    assert post_code(pg_client, other_headers).status_code == 201
    assert len(pg_client.get(CODES_URL, headers=headers).json()["data"]) == 1


@pytest.mark.parametrize(
    "over",
    [
        {"code": "AB"},
        {"code": "A" * 25},
        {"code": "SAVE 10"},
        {"code": "SAVE_10"},
        {"code": "SAVÉ10"},
        {"code": 123},
        {"kind": "bogus"},
        {"value": 0},
        {"value": -5},
        {"value": 91},
        {"value": 10.5},
        {"value": "10"},
        {"value": True},
        {"kind": "fixed", "value": 0},
        {"kind": "fixed", "value": 10_000_000_001},
        {"max_uses": 0},
        {"max_uses": 100_001},
        {"max_uses": 1.5},
        {"ends_at": None},
        {"ends_at": "tomorrow"},
        {"ends_at": "2027-01-01T00:00:00"},  # no timezone: which midnight?
        {"used_count": 3},
    ],
)
def test_a_bad_code_is_refused_and_not_stored(pg_client, db_session, owner, over):
    tenant, headers = owner
    r = post_code(pg_client, headers, **over)
    assert r.status_code == 422 and r.json()["code"] == "invalid_request", r.text
    assert db_session.query(SiteDiscountCode).filter_by(tenant_id=tenant.id).count() == 0


@pytest.mark.parametrize(
    "over",
    [
        {"code": "ABC"},
        {"code": "A" * 24},
        {"value": 1},
        {"value": 90},
        {"kind": "fixed", "value": 1},
        {"kind": "fixed", "value": 10_000_000_000},
        {"max_uses": 1},
        {"max_uses": 100_000},
    ],
)
def test_the_limits_themselves_are_allowed(pg_client, owner, over):
    _, headers = owner
    r = post_code(pg_client, headers, **over)
    assert r.status_code == 201, r.text


def test_a_tenant_may_hold_at_most_the_limit_of_codes(pg_client, db_session, owner, monkeypatch):
    tenant, headers = owner
    assert shop.MAX_CODES == 100
    monkeypatch.setattr(shop, "MAX_CODES", 2)
    assert post_code(pg_client, headers, code="ONE").status_code == 201
    assert post_code(pg_client, headers, code="TWO").status_code == 201
    r = post_code(pg_client, headers, code="THREE")
    assert r.status_code == 409 and r.json()["code"] == "discount_code_limit", r.text


def test_only_on_off_end_date_and_max_uses_can_change(pg_client, db_session, owner):
    tenant, headers = owner
    made = post_code(pg_client, headers).json()["data"]
    url = f"{CODES_URL}/{made['id']}"
    ends = later(1)
    r = pg_client.patch(url, json={"active": False}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {**made, "active": False}
    r = pg_client.patch(url, json={"ends_at": ends, "max_uses": 7}, headers=headers)
    data = r.json()["data"]
    assert data["max_uses"] == 7 and data["active"] is False
    assert datetime.fromisoformat(data["ends_at"]) == datetime.fromisoformat(ends)
    for body in (
        {"code": "OTHER"},
        {"value": 50},
        {"kind": "fixed"},
        {"used_count": 0},
        {"active": None},
        {"ends_at": None},
        {"max_uses": None},
        {"max_uses": 0},
        {"active": "yes"},
    ):
        r = pg_client.patch(url, json=body, headers=headers)
        assert r.status_code == 422 and r.json()["code"] == "invalid_request", (body, r.text)
    assert pg_client.get(CODES_URL, headers=headers).json()["data"] == [data]
    notes = audit(db_session, tenant, "site_discount_code_updated")
    assert len(notes) == 2


def test_codes_cannot_be_deleted(pg_client, owner):
    _, headers = owner
    made = post_code(pg_client, headers).json()["data"]
    r = pg_client.delete(f"{CODES_URL}/{made['id']}", headers=headers)
    assert r.status_code in (404, 405)
    assert len(pg_client.get(CODES_URL, headers=headers).json()["data"]) == 1


def test_another_tenants_code_is_not_found(pg_client, db_session, owner):
    _, headers = owner
    other, _, other_headers = new_tenant(db_session, "professional")
    theirs = make_code(db_session, other, "THEIRS")
    r = pg_client.patch(f"{CODES_URL}/{theirs.id}", json={"active": False}, headers=headers)
    assert r.status_code == 404 and r.json()["code"] == "discount_code_not_found", r.text
    missing = pg_client.patch(f"{CODES_URL}/{uuid4()}", json={"active": False}, headers=headers)
    assert missing.json() == r.json()
    db_session.expire_all()
    assert db_session.get(SiteDiscountCode, theirs.id).active is True
    assert pg_client.get(CODES_URL, headers=headers).json()["data"] == []


# --- who may do it (the same gates as the payment keys) -------------------------------------------------


def writes(client, headers, code_id):
    return [
        put_shop(client, headers, []),
        post_code(client, headers),
        client.patch(f"{CODES_URL}/{code_id}", json={"active": False}, headers=headers),
    ]


def test_only_a_tenant_admin_may_read_or_write(pg_client, db_session):
    _, _, agent = new_tenant(db_session, "professional", UserRole.SUPPORT_AGENT)
    for r in [
        pg_client.get(SHOP_URL, headers=agent),
        pg_client.get(CODES_URL, headers=agent),
        *writes(pg_client, agent, uuid4()),
    ]:
        assert r.status_code == 403, r.text
    assert pg_client.get(SHOP_URL).status_code in (401, 403)


def test_a_plan_that_cannot_publish_may_read_but_not_write(pg_client, db_session):
    tenant, _, headers = new_tenant(db_session, "free")
    code = make_code(db_session, tenant)
    assert pg_client.get(SHOP_URL, headers=headers).status_code == 200
    assert pg_client.get(CODES_URL, headers=headers).status_code == 200
    for r in writes(pg_client, headers, code.id):
        assert r.status_code == 403, r.text
        assert r.json()["code"] == "feature_not_in_plan", r.text
    assert db_session.get(SiteShopSettings, tenant.id) is None


def test_the_kill_switch_stops_writing_but_not_reading(pg_client, db_session, owner, monkeypatch):
    tenant, headers = owner
    code = make_code(db_session, tenant)
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    assert pg_client.get(SHOP_URL, headers=headers).status_code == 200
    assert pg_client.get(CODES_URL, headers=headers).status_code == 200
    for r in writes(pg_client, headers, code.id):
        assert r.status_code == 503 and r.json()["code"] == "site_builder_disabled", r.text
