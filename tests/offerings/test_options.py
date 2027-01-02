"""Item options (`PUT /offerings/{id}/options`): combinations, ids that survive edits, the price the
server sets, limits, permissions, and what the other catalogue paths do with them."""

from uuid import uuid4

import pytest

from app.db.models.offering import Offering, OfferingImage, OfferingVariant
from app.db.models.user import UserRole
from app.services import offering_options
from app.site_builder import revalidate
from tests.entitlements.helpers import make_tenant, make_user
from tests.offerings.helpers import URL, add_items, add_photos, body


@pytest.fixture
def admin(db_session):
    tenant = make_tenant(db_session, "professional")
    _, headers = make_user(db_session, tenant)
    return tenant, headers


def create(client, headers, **kw) -> dict:
    r = client.post(URL, json=body(**kw), headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def put(client, headers, item_id, names, variants, **extra):
    return client.put(
        f"{URL}/{item_id}/options",
        json={"names": names, "variants": variants, **extra},
        headers=headers,
    )


def v(*values, price=5000, **kw) -> dict:
    return {"values": list(values), "price": price, **kw}


def by_values(data: dict) -> dict[tuple, dict]:
    return {tuple(x["values"]): x for x in data["options"]["variants"]}


def photo_ids(db, item_id) -> list[str]:
    rows = db.query(OfferingImage).filter_by(offering_id=item_id).order_by(OfferingImage.position)
    return [str(r.id) for r in rows]


def test_options_set_the_price_to_the_lowest_and_the_mode_to_from(pg_client, admin):
    _, headers = admin
    item = create(pg_client, headers, price=12000)
    assert item["options"] is None

    r = put(
        pg_client,
        headers,
        item["id"],
        [" Size ", "Colour"],
        [v("L", "Red", price=7000, stock=3), v("S", "Red", price=6500)],
        price=1,  # the server sets both; what is sent is not read
        price_mode="fixed",
    )

    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert (data["price"], data["price_mode"]) == (6500, "from")
    assert data["options"]["names"] == ["Size", "Colour"]
    assert [x["values"] for x in data["options"]["variants"]] == [["L", "Red"], ["S", "Red"]]
    assert [x["stock"] for x in data["options"]["variants"]] == [3, None]
    assert pg_client.get(f"{URL}/{item['id']}", headers=headers).json()["data"]["options"] == (
        data["options"]
    )
    listed = pg_client.get(URL, headers=headers).json()["data"]
    assert listed[0]["options"] == data["options"]


def test_ids_survive_an_edit_and_what_is_left_out_is_kept(pg_client, db_session, admin):
    tenant, headers = admin
    item = create(pg_client, headers)
    add_photos(db_session, tenant, db_session.get(Offering, item["id"]), 1)
    (photo,) = photo_ids(db_session, item["id"])
    first = put(
        pg_client,
        headers,
        item["id"],
        ["Size"],
        [v("L", stock=3, image_id=photo), v("M", stock=4), v("S", stock=5)],
    ).json()["data"]

    second = put(
        pg_client,
        headers,
        item["id"],
        ["Shirt size"],  # renaming the option keeps the combinations
        [v("l", price=9000), v("M", stock=None, image_id=None), v("XL", stock=1)],
    )

    assert second.status_code == 200, second.text
    before, after = by_values(first), by_values(second.json()["data"])
    assert after[("l",)]["id"] == before[("L",)]["id"]  # matched ignoring case
    assert after[("l",)] == {**after[("l",)], "price": 9000, "stock": 3, "image_id": photo}
    assert after[("M",)]["id"] == before[("M",)]["id"] and after[("M",)]["stock"] is None
    assert after[("XL",)]["id"] not in {x["id"] for x in before.values()}
    assert db_session.query(OfferingVariant).filter_by(offering_id=item["id"]).count() == 3


def test_removing_the_options_needs_the_price_again(pg_client, db_session, admin):
    _, headers = admin
    item = create(pg_client, headers)
    put(pg_client, headers, item["id"], ["Size"], [v("L")])

    r = put(pg_client, headers, item["id"], [], [])
    assert r.status_code == 422, r.text
    assert {"field": "price_mode", "code": "price_mode_required"} in r.json()["errors"]
    r = put(pg_client, headers, item["id"], [], [], price_mode="fixed")
    assert {"field": "price", "code": "price_required"} in r.json()["errors"]
    assert db_session.query(OfferingVariant).filter_by(offering_id=item["id"]).count() == 1

    r = put(pg_client, headers, item["id"], [], [], price_mode="fixed", price=8000)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert (data["options"], data["price"], data["price_mode"]) == (None, 8000, "fixed")
    assert db_session.query(OfferingVariant).filter_by(offering_id=item["id"]).count() == 0


@pytest.mark.parametrize(
    "names,variants,field,code",
    [
        (["Size"], [], "variants", "required"),
        ([], [v("L")], "names", "required"),
        (["Size", "size"], [v("L", "M")], "names", "duplicate"),
        (["x" * 31], [v("L")], "names.0", "too_long"),
        (["  "], [v("L")], "names.0", "required"),
        (["Size"], [v("L", "Red")], "variants.0.values", "wrong_number_of_values"),
        (["Size"], [v("x" * 41)], "variants.0.values", "too_long"),
        (["Size"], [v("L"), v("l")], "variants.1.values", "duplicate"),
        (["Size"], [v("L", price=0)], "variants.0.price", "price_out_of_range"),
        (["Size"], [v("L", stock=-1)], "variants.0.stock", "stock_invalid"),
        (["Size"], [v("L", image_id=str(uuid4()))], "variants.0.image_id", "image_not_found"),
        (["Size"], [v(str(i)) for i in range(61)], "variants", "too_many_variants"),
    ],
)
def test_what_is_refused_changes_nothing(
    pg_client, db_session, admin, names, variants, field, code
):
    _, headers = admin
    item = create(pg_client, headers, price=12000)
    r = put(pg_client, headers, item["id"], names, variants)
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "validation"
    assert {"field": field, "code": code} in r.json()["errors"]
    now = pg_client.get(f"{URL}/{item['id']}", headers=headers).json()["data"]
    assert (now["price"], now["price_mode"], now["options"]) == (12000, "fixed", None)


def test_a_third_option_is_refused_by_the_body(pg_client, admin):
    _, headers = admin
    item = create(pg_client, headers)
    r = put(pg_client, headers, item["id"], ["A", "B", "C"], [v("1", "2")])
    assert r.status_code == 422


def test_another_items_photo_is_not_accepted(pg_client, db_session, admin):
    tenant, headers = admin
    item, other = create(pg_client, headers), create(pg_client, headers, name="Other")
    add_photos(db_session, tenant, db_session.get(Offering, other["id"]), 1)
    (photo,) = photo_ids(db_session, other["id"])
    r = put(pg_client, headers, item["id"], ["Size"], [v("L", image_id=photo)])
    assert r.json()["errors"] == [{"field": "variants.0.image_id", "code": "image_not_found"}]


def test_the_limit_across_a_tenants_items(pg_client, admin, monkeypatch):
    monkeypatch.setattr(offering_options, "MAX_VARIANTS_PER_TENANT", 3)
    _, headers = admin
    first, second = create(pg_client, headers), create(pg_client, headers, name="Second")
    assert put(pg_client, headers, first["id"], ["Size"], [v("L"), v("M")]).status_code == 200

    r = put(pg_client, headers, second["id"], ["Size"], [v("L"), v("M")])
    assert r.status_code == 409, r.text
    assert (r.json()["code"], r.json()["limit"], r.json()["used"]) == (
        "offering_variant_limit",
        3,
        2,
    )
    # the item's own combinations do not count against it
    assert put(pg_client, headers, first["id"], ["Size"], [v("S"), v("M"), v("L")]).is_success


@pytest.mark.parametrize(
    "change", [{"price": 1}, {"price_mode": "fixed"}, {"price": 5000}, {"price": None}]
)
def test_the_price_of_an_item_with_options_cannot_be_patched(pg_client, admin, change):
    _, headers = admin
    item = create(pg_client, headers)
    put(pg_client, headers, item["id"], ["Size"], [v("L")])

    r = pg_client.patch(f"{URL}/{item['id']}", json=change, headers=headers)
    assert r.status_code == 409 and r.json()["code"] == "offering_has_options", r.text
    r = pg_client.patch(f"{URL}/{item['id']}", json={"name": "Renamed"}, headers=headers)
    assert r.status_code == 200, r.text
    assert (r.json()["data"]["price"], r.json()["data"]["price_mode"]) == (5000, "from")
    assert r.json()["data"]["options"]["names"] == ["Size"]


def test_who_may_save_options(pg_client, db_session, admin):
    tenant, headers = admin
    item = create(pg_client, headers)
    _, agent = make_user(db_session, tenant, role=UserRole.SUPPORT_AGENT)
    _, stranger = make_user(db_session, make_tenant(db_session, "professional"))
    payload = (["Size"], [v("L")])

    assert put(pg_client, {}, item["id"], *payload).status_code == 401
    assert put(pg_client, agent, item["id"], *payload).status_code == 403
    theirs = put(pg_client, stranger, item["id"], *payload)
    unknown = put(pg_client, stranger, str(uuid4()), *payload)
    assert (theirs.status_code, theirs.json()) == (unknown.status_code, unknown.json())
    assert theirs.status_code == 404
    assert db_session.query(OfferingVariant).filter_by(tenant_id=tenant.id).count() == 0

    tenant.subscription_status = "canceled"
    db_session.commit()
    r = put(pg_client, headers, item["id"], *payload)
    assert r.status_code == 403 and r.json()["code"] == "feature_not_in_plan", r.text


def test_deleting_a_photo_or_the_item(pg_client, db_session, admin, monkeypatch):
    monkeypatch.setattr("app.services.offering_images.destroy_assets", lambda ids: None)
    monkeypatch.setattr("app.services.offering_service.destroy_assets", lambda ids: None)
    tenant, headers = admin
    item = create(pg_client, headers)
    add_photos(db_session, tenant, db_session.get(Offering, item["id"]), 1)
    (photo,) = photo_ids(db_session, item["id"])
    put(pg_client, headers, item["id"], ["Size"], [v("L", image_id=photo)])

    assert pg_client.delete(f"{URL}/{item['id']}/images/{photo}", headers=headers).is_success
    db_session.expire_all()
    (row,) = db_session.query(OfferingVariant).filter_by(offering_id=item["id"])
    assert row.image_id is None

    assert pg_client.delete(f"{URL}/{item['id']}?hard=true", headers=headers).is_success
    assert db_session.query(OfferingVariant).filter_by(tenant_id=tenant.id).count() == 0


def test_an_import_never_changes_the_price_of_an_item_with_options(pg_client, db_session, admin):
    tenant, headers = admin
    add_items(db_session, tenant, 1, name="Plain", start=1, external_ref="plain")
    item = create(pg_client, headers, name="Shirt", price=12000)
    put(pg_client, headers, item["id"], ["Size"], [v("L", price=7000)])
    content = "name,price,description\nShirt,1,Soft cotton\nPlain,2000,\n"
    request = {"format": "csv", "content": content, "mode": "upsert"}
    note = [
        {"field": "price", "code": "offering_has_options"},
    ]

    preview = pg_client.post(f"{URL}/import/preview", json=request, headers=headers)
    rows = preview.json()["data"]["rows"]
    assert rows[0]["notes"] == note and "notes" not in rows[1]
    assert rows[0]["parsed"]["price"] == 7000

    done = pg_client.post(f"{URL}/import", json=request, headers=headers)
    assert done.status_code == 200, done.text
    assert done.json()["data"]["notes"] == [{"row": 1, "notes": note}]
    now = pg_client.get(f"{URL}/{item['id']}", headers=headers).json()["data"]
    assert (now["price"], now["price_mode"], now["description"]) == (7000, "from", "Soft cotton")
    plain = db_session.query(Offering).filter_by(tenant_id=tenant.id, name="Plain").one()
    assert plain.price == 2000


def test_a_change_to_a_combination_purges_the_renderers_cache():
    assert OfferingVariant in revalidate._watched_models()
