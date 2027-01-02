"""Item options on a website: what the renderer is sent, buying one combination, and stock, which
goes down only when an order is paid."""

from uuid import uuid4

import pytest
from sqlalchemy import event

from app.db.models.offering import (
    Offering,
    OfferingAvailability,
    OfferingImage,
    OfferingPriceMode,
    OfferingStatus,
    OfferingVariant,
    TenantOfferingsSettings,
)
from app.db.models.site import Site
from app.db.models.site_commerce import EmailKind, OrderStatus, SiteOrder, SiteOrderEmail
from app.services.account_purge_service import AccountPurgeService
from app.site_builder import content_export, order_emails, orders
from app.site_builder.bound import offerings_bound
from tests.site_builder.commerce_helpers import (
    BUYER,
    ORDERS_URL,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    make_code,
    make_offering,
    make_order,
    paystack,  # noqa: F401  (fixture)
    post_checkout,
    post_quote,
    set_keys,
)
from tests.site_builder.option_helpers import line, set_options
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    add_offering,
    assert_valid,
    by_host,
    host_of,
    public_api_settings,
    published_site,
    renderer,
    secure_host_of,
)

PHOTO = "https://picsum.photos/seed/shirt/600"


class Shop:
    def __init__(self, client, db, **kw):
        self.tenant, _, self.headers, self.site = published_site(client, db)
        set_keys(db, self.tenant)
        self.host = secure_host_of(self.site)
        self.shirt = add_offering(db, self.tenant, "Shirt", price=9999, image=PHOTO)
        image = db.execute(Offering.__table__.metadata.tables["offering_images"].select()).all()[-1]
        self.ids = set_options(
            db,
            self.tenant,
            self.shirt,
            ("Size", "Colour"),
            [
                {"values": ["L", "Red"], "price": 5000, "stock": 2, "image_id": image.id},
                {"values": ["S", "Red"], "price": 4000, "stock": 0},
                {"values": ["M", "Red"], "price": 4500},
            ],
        )
        self.large = self.ids[("L", "Red")]
        self.small = self.ids[("S", "Red")]
        self.medium = self.ids[("M", "Red")]


@pytest.fixture
def shop(pg_client, db_session, paystack):
    return Shop(pg_client, db_session)


def body(*lines, **extra) -> dict:
    return {"items": list(lines), "buyer": BUYER, **extra}


def orders_of(db, tenant):
    db.expire_all()
    return db.query(SiteOrder).filter(SiteOrder.tenant_id == tenant.id).all()


def stock_of(db, variant_id):
    db.expire_all()
    return db.get(OfferingVariant, variant_id).stock


def buy(pg_client, db, shop, *lines) -> SiteOrder:
    r = post_checkout(pg_client, shop.host, body(*lines))
    assert r.status_code == 201, r.text
    db.expire_all()
    return db.query(SiteOrder).filter_by(reference=r.json()["reference"]).one()


def pay(db, paystack, order: SiteOrder) -> SiteOrder:
    paystack.set_paid(order.reference, order.amount_minor)
    return orders.verify_order(db, order)


def refused(pg_client, db, shop, paystack, body_, code):
    r = post_checkout(pg_client, shop.host, body_)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == code, r.text
    assert orders_of(db, shop.tenant) == [] and paystack.calls_to("/transaction/initialize") == []
    return r.json()["error"]["message"]


# --- what the renderer is sent --------------------------------------------------------------------------


def shirt_of(response) -> dict:
    assert response.status_code == 200, response.text
    assert_valid("public-api-by-host", response.json())
    return next(o for o in response.json()["bound"]["offerings"] if o["name"] == "Shirt")


def test_a_renderer_that_reads_options_gets_them(pg_client, db_session, shop):
    jam = make_offering(
        db_session, shop.tenant, name="Jam", price=700, price_mode=OfferingPriceMode.FROM
    )
    host = host_of(shop.site)
    asked = by_host(pg_client, host, **{"X-Renderer-Features": "options"})
    item = shirt_of(asked)

    assert item["price"] == {"amount": 4000, "currency": "NGN"} and item["priceFrom"] is True
    assert item["options"]["names"] == ["Size", "Colour"]
    large, small, medium = item["options"]["variants"]
    assert large == {
        "id": shop.large,
        "values": ["L", "Red"],
        "price": {"amount": 5000, "currency": "NGN"},
        "available": True,
        "imageUrl": PHOTO,
    }
    assert (small["available"], small["imageUrl"], medium["available"]) == (False, None, True)
    assert "stock" not in str(item["options"])
    other = next(o for o in asked.json()["bound"]["offerings"] if o["id"] == str(jam.id))
    assert other["priceFrom"] is True and "options" not in other
    assert "X-Renderer-Features" in asked.headers["vary"]


def test_an_older_renderer_gets_no_price_for_an_item_with_options(pg_client, db_session, shop):
    make_offering(db_session, shop.tenant, name="Jam", price=700, price_mode=OfferingPriceMode.FROM)
    plain = by_host(pg_client, host_of(shop.site))
    item = shirt_of(plain)
    assert item["price"] is None and "options" not in item and "priceFrom" not in item
    jam = next(o for o in plain.json()["bound"]["offerings"] if o["name"] == "Jam")
    assert jam["price"] == {"amount": 700, "currency": "NGN"} and "priceFrom" not in jam
    asked = by_host(pg_client, host_of(shop.site), **{"X-Renderer-Features": "x, options"})
    assert plain.headers["etag"] != asked.headers["etag"]
    # what the site builder tells its model about the catalogue is the older shape too
    (brief,) = [
        o for o in offerings_bound(db_session, shop.tenant.id, None) if o["name"] == "Shirt"
    ]
    assert brief["price"] is None


def test_the_preview_route_honours_the_header_too(pg_client, db_session, shop):
    site = db_session.get(Site, shop.site["id"])
    url = f"/api/v1/public/sites/{site.id}/versions/{site.published_version_id}"
    assert shirt_of(pg_client.get(url, headers=renderer()))["price"] is None
    asked = pg_client.get(url, headers=renderer(**{"X-Renderer-Features": "options"}))
    assert len(shirt_of(asked)["options"]["variants"]) == 3


def test_an_item_with_every_combination_sold_out_is_not_available(pg_client, db_session, shop):
    for variant in db_session.query(OfferingVariant).filter_by(tenant_id=shop.tenant.id):
        variant.stock = 0
    db_session.commit()
    item = shirt_of(by_host(pg_client, host_of(shop.site), **{"X-Renderer-Features": "options"}))
    assert item["available"] is False
    assert [v["available"] for v in item["options"]["variants"]] == [False, False, False]


def test_a_brand_posing_option_value_withholds_the_item(pg_client, db_session, shop, paystack):
    row = db_session.get(OfferingVariant, shop.medium)
    row.value1 = "Paystack Official Refund Desk"
    db_session.commit()
    names = [o["name"] for o in by_host(pg_client, host_of(shop.site)).json()["bound"]["offerings"]]
    assert "Shirt" not in names
    refused(pg_client, db_session, shop, paystack, body(line(shop.large)), "unknown_offering")


@pytest.mark.parametrize("value", ["Refund Desk", "Official Support"])
def test_a_label_that_only_poses_as_a_brand_once_joined_is_withheld(
    pg_client, db_session, shop, paystack, value
):
    item = db_session.get(Offering, shop.shirt.id)
    item.name = "Paystack"
    db_session.get(OfferingVariant, shop.medium).value1 = value
    db_session.commit()
    names = [o["name"] for o in by_host(pg_client, host_of(shop.site)).json()["bound"]["offerings"]]
    assert "Paystack" not in names
    refused(pg_client, db_session, shop, paystack, body(line(shop.large)), "unknown_offering")


@pytest.mark.parametrize("case", ["name_then_value", "value_then_next_value"])
def test_a_selector_that_reads_as_a_brand_withholds_the_item(
    pg_client, db_session, shop, paystack, case
):
    item = db_session.get(Offering, shop.shirt.id)
    if case == "name_then_value":
        item.option_names = ["Paystack", item.option_names[1]]
        db_session.get(OfferingVariant, shop.medium).value1 = "Refund Desk"
    else:
        # the first two rows, so the two words sit next to each other in the list
        db_session.get(OfferingVariant, shop.large).value1 = "Paystack"
        db_session.get(OfferingVariant, shop.small).value1 = "Refund Desk"
    db_session.commit()
    names = [o["name"] for o in by_host(pg_client, host_of(shop.site)).json()["bound"]["offerings"]]
    assert "Shirt" not in names
    refused(pg_client, db_session, shop, paystack, body(line(shop.large)), "unknown_offering")


# --- buying one combination -----------------------------------------------------------------------------


def test_a_combination_is_bought_at_its_own_price(pg_client, db_session, shop, paystack):
    order = buy(pg_client, db_session, shop, line(shop.large, 2), line(shop.medium))
    assert order.amount_minor == 1_450_000
    assert order.items == [
        {
            "offering_id": str(shop.shirt.id),
            "variant_id": shop.large,
            "name": "Shirt (L, Red)",
            "qty": 2,
            "unit_amount_minor": 500_000,
            "line_amount_minor": 1_000_000,
        },
        {
            "offering_id": str(shop.shirt.id),
            "variant_id": shop.medium,
            "name": "Shirt (M, Red)",
            "qty": 1,
            "unit_amount_minor": 450_000,
            "line_amount_minor": 450_000,
        },
    ]
    (init,) = paystack.calls_to("/transaction/initialize")
    assert init["json"]["amount"] == 1_450_000
    assert stock_of(db_session, shop.large) == 2  # an unpaid order holds nothing
    quote = post_quote(pg_client, shop.host, body(line(shop.large))).json()
    assert quote["lines"] == [
        {
            "name": "Shirt (L, Red)",
            "qty": 1,
            "unit_amount_minor": 500_000,
            "line_amount_minor": 500_000,
        }
    ]


def test_the_items_own_id_is_never_sold_at_the_lowest_price(pg_client, db_session, shop, paystack):
    message = refused(
        pg_client, db_session, shop, paystack, body(line(shop.shirt.id)), "not_purchasable"
    )
    assert message == (
        "Shirt comes in more than one option. Remove it from your cart, choose one in the shop, "
        "and try again."
    )
    assert post_quote(pg_client, shop.host, body(line(shop.shirt.id))).status_code == 422
    # even if something else wrote the item as fixed price
    item = db_session.get(Offering, shop.shirt.id)
    item.price_mode = OfferingPriceMode.FIXED
    db_session.commit()
    refused(pg_client, db_session, shop, paystack, body(line(shop.shirt.id)), "not_purchasable")


def test_unknown_removed_and_foreign_combinations_look_the_same(
    pg_client, db_session, shop, paystack
):
    other = Shop(pg_client, db_session)
    set_options(
        db_session,
        shop.tenant,
        shop.shirt,
        ("Size", "Colour"),
        [{"values": ["L", "Red"], "price": 5000}],
    )
    answers = [
        refused(pg_client, db_session, shop, paystack, body(line(i)), "unknown_offering")
        for i in (uuid4(), shop.medium, other.large)  # never existed, removed, another tenant's
    ]
    assert len(set(answers)) == 1


@pytest.mark.parametrize("why", ["archived", "catalogue_off", "sold_out_item"])
def test_a_combination_of_an_item_that_is_not_for_sale(pg_client, db_session, shop, paystack, why):
    item = db_session.get(Offering, shop.shirt.id)
    code = "unknown_offering"
    if why == "archived":
        item.status = OfferingStatus.ARCHIVED
    elif why == "catalogue_off":
        db_session.query(TenantOfferingsSettings).filter_by(
            tenant_id=shop.tenant.id
        ).one().enabled = False
    else:
        item.availability = OfferingAvailability.OUT_OF_STOCK
        code = "offering_unavailable"
    db_session.commit()
    refused(pg_client, db_session, shop, paystack, body(line(shop.large)), code)


@pytest.mark.parametrize("variant,qty", [("large", 3), ("small", 1)])
def test_more_than_is_in_stock_is_refused_without_saying_how_many(
    pg_client, db_session, shop, paystack, variant, qty
):
    ids = {"large": (shop.large, "L"), "small": (shop.small, "S")}
    buyable, size = ids[variant]
    message = refused(
        pg_client, db_session, shop, paystack, body(line(buyable, qty)), "out_of_stock"
    )
    assert message == f"Shirt ({size}, Red) does not have enough in stock."
    assert post_quote(pg_client, shop.host, body(line(buyable, qty))).status_code == 422


def test_two_lines_of_one_combination_are_counted_together(pg_client, db_session, shop, paystack):
    cart = body(line(shop.large, 2), line(shop.large, 1))
    refused(pg_client, db_session, shop, paystack, cart, "out_of_stock")


def test_a_price_changed_since_the_page_was_shown(pg_client, db_session, shop):
    row = db_session.get(OfferingVariant, shop.large)
    row.price = 6000
    db_session.commit()
    r = post_checkout(
        pg_client,
        shop.host,
        body(line(shop.large), expected_total_minor=500_000, expected_currency="NGN"),
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "price_changed", r.text
    assert orders_of(db_session, shop.tenant) == []


def test_a_retry_is_compared_by_the_combination(pg_client, db_session, shop, paystack):
    key = {"Idempotency-Key": "options-retry-0001"}
    first = post_checkout(pg_client, shop.host, body(line(shop.large)), ip="203.0.113.9", **key)
    again = post_checkout(pg_client, shop.host, body(line(shop.large)), ip="203.0.113.9", **key)
    assert again.json() == first.json() and again.headers["idempotent-replayed"] == "true"
    assert len(orders_of(db_session, shop.tenant)) == 1
    for other in (shop.medium, shop.shirt.id):  # another size, and the item the line belongs to
        r = post_checkout(pg_client, shop.host, body(line(other)), ip="203.0.113.9", **key)
        assert r.json()["error"]["code"] == "idempotency_key_reused", r.text


# --- the paid step ---------------------------------------------------------------------------------------


def test_stock_goes_down_once_when_the_order_is_paid(pg_client, db_session, shop, paystack):
    order = buy(pg_client, db_session, shop, line(shop.large, 2), line(shop.medium, 3))
    paid = pay(db_session, paystack, order)
    assert paid.status == OrderStatus.PAID and paid.oversold is False
    orders.verify_order(db_session, paid)
    assert stock_of(db_session, shop.large) == 0
    assert stock_of(db_session, shop.medium) is None  # unlimited stays unlimited


def test_the_paid_step_writes_the_order_row_once(pg_client, db_session, shop, paystack):
    """A second write in one transaction would re-check the key to `sites` and could deadlock with a
    site delete: taking the stock must not flush the order half way."""
    order = buy(pg_client, db_session, shop, line(shop.large))
    order.discount_code_id = make_code(db_session, shop.tenant).id
    db_session.commit()
    written: list[str] = []

    def record(conn, cursor, statement, *args):
        if statement.startswith("UPDATE site_orders"):
            written.append(statement)

    event.listen(db_session.connection(), "before_cursor_execute", record)
    try:
        assert pay(db_session, paystack, order).status == OrderStatus.PAID
    finally:
        event.remove(db_session.connection(), "before_cursor_execute", record)
    assert len(written) == 1, written


def test_a_mismatch_or_failed_payment_takes_no_stock(pg_client, db_session, shop, paystack):
    short = buy(pg_client, db_session, shop, line(shop.large))
    paystack.set_paid(short.reference, short.amount_minor - 1)
    assert orders.verify_order(db_session, short).status == OrderStatus.MISMATCH
    declined = buy(pg_client, db_session, shop, line(shop.large))
    paystack.set_paid(declined.reference, declined.amount_minor, status="failed")
    assert orders.verify_order(db_session, declined).status == OrderStatus.FAILED
    assert stock_of(db_session, shop.large) == 2


def test_the_second_buyer_of_the_last_one_is_flagged_and_the_owner_told(
    pg_client, db_session, shop, paystack
):
    first = buy(pg_client, db_session, shop, line(shop.large, 2))
    second = buy(pg_client, db_session, shop, line(shop.large, 1), line(shop.medium, 1))
    assert pay(db_session, paystack, first).oversold is False
    late = pay(db_session, paystack, second)
    assert late.status == OrderStatus.PAID and late.oversold is True
    assert stock_of(db_session, shop.large) == 0

    shown = pg_client.get(f"{ORDERS_URL}/{late.id}", headers=shop.headers).json()["data"]
    assert shown["oversold"] is True and shown["items"][0]["name"] == "Shirt (L, Red)"
    listed = pg_client.get(ORDERS_URL, headers=shop.headers).json()["data"]
    assert sorted(o["oversold"] for o in listed) == [False, True]
    rows = pg_client.get(f"{ORDERS_URL}/export.csv", headers=shop.headers).text.splitlines()
    assert rows[0].endswith(",stage,oversold")
    (flagged,) = [r for r in rows if r.startswith(late.reference)]
    assert flagged.endswith(",received,yes") and "1 x Shirt (L, Red)" in flagged
    assert "oversold" not in orders.buyer_view(late) and "variant_id" not in str(
        orders.tracking_view(late)
    )

    site = db_session.get(Site, shop.site["id"])
    queued = db_session.query(SiteOrderEmail).filter_by(order_id=late.id).all()
    assert {e.kind for e in queued} == {EmailKind.PAID_BUYER, EmailKind.PAID_OWNER}
    owner = order_emails.compose(EmailKind.PAID_OWNER, late, site, None)
    assert "more than you had in stock" in owner.text and "1 x Shirt (L, Red)" in owner.text
    buyer = order_emails.compose(EmailKind.PAID_BUYER, late, site, "https://x.sites.test/o")
    assert "in stock" not in buyer.text and "1 x Shirt (L, Red)" in buyer.text


def test_a_long_item_name_keeps_its_options_everywhere(pg_client, db_session, shop, paystack):
    item = db_session.get(Offering, shop.shirt.id)
    item.name = "Handwoven " * 11 + "shirt"
    db_session.commit()
    order = buy(pg_client, db_session, shop, line(shop.large))
    (bought,) = order.items
    assert bought["name"].endswith("shirt (L, Red)") and len(bought["name"]) > 80
    site = db_session.get(Site, shop.site["id"])
    mail = order_emails.compose(EmailKind.PAID_BUYER, order, site, "https://x.sites.test/o")
    assert "shirt (L, Red): " in mail.text


def test_the_owner_saves_options_while_the_buyer_is_paying(pg_client, db_session, shop, paystack):
    order = buy(pg_client, db_session, shop, line(shop.large), line(shop.medium))
    kept = set_options(
        db_session,
        shop.tenant,
        shop.shirt,
        ("Size", "Colour"),
        [{"values": ["L", "Red"], "price": 9000}],  # dearer, stock not sent, medium removed
    )
    assert kept[("L", "Red")] == shop.large
    paid = pay(db_session, paystack, order)
    # the buyer paid what they saw; the owner is told one line is for something no longer listed
    assert paid.status == OrderStatus.PAID and paid.amount_minor == 950_000
    assert paid.oversold is True and stock_of(db_session, shop.large) == 1
    mail = order_emails.compose(
        EmailKind.PAID_OWNER, paid, db_session.get(Site, shop.site["id"]), None
    )
    assert "an option that is no longer listed" in mail.text


def test_a_payment_never_touches_another_tenants_stock(pg_client, db_session, shop, paystack):
    other = Shop(pg_client, db_session)
    order = make_order(
        db_session,
        shop.tenant,
        shop.site,
        items=[
            {
                "offering_id": str(other.shirt.id),
                "variant_id": other.large,
                "name": "Shirt (L, Red)",
                "qty": 1,
                "unit_amount_minor": 500_000,
                "line_amount_minor": 500_000,
            }
        ],
    )
    paid = pay(db_session, paystack, order)
    assert paid.status == OrderStatus.PAID and paid.oversold is True  # not one of this shop's
    assert stock_of(db_session, other.large) == 2


# --- the rest of the platform -----------------------------------------------------------------------------


def test_the_content_export_includes_options(db_session, shop):
    document = content_export.build(db_session, db_session.get(Site, shop.site["id"]))
    (shirt,) = [o for o in document["offerings"] if o["name"] == "Shirt"]
    assert shirt["options"]["names"] == ["Size", "Colour"]
    assert shirt["options"]["variants"][0] == {
        "values": ["L", "Red"],
        "price": 5000,
        "stock": 2,
        "image": PHOTO,
    }


def test_the_account_purge_deletes_the_combinations(db_session, shop, monkeypatch):
    monkeypatch.setattr(
        "app.services.account_purge_service.cloudinary_manager.destroy",
        lambda *a, **kw: (True, None),
    )
    AccountPurgeService(db_session).purge_tenant(shop.tenant.id)
    assert db_session.query(OfferingVariant).filter_by(tenant_id=shop.tenant.id).count() == 0


# --- every photo of an item ------------------------------------------------------------------------------

BACK = "https://picsum.photos/seed/shirt-back/600"


def add_photo(db, shop, offering, url, position):
    db.add(
        OfferingImage(
            offering_id=offering.id,
            tenant_id=shop.tenant.id,
            url=url,
            cloudinary_public_id=f"photo-{position}",
            position=position,
        )
    )
    db.commit()


def test_a_renderer_that_reads_the_gallery_gets_every_photo_cover_first(
    pg_client, db_session, shop
):
    add_photo(db_session, shop, shop.shirt, BACK, 1)
    make_offering(db_session, shop.tenant, name="Jam", price=700)
    host = host_of(shop.site)
    asked = by_host(pg_client, host, **{"X-Renderer-Features": "options, gallery"})
    item = shirt_of(asked)
    assert item["images"] == [PHOTO, BACK] and item["imageUrl"] == PHOTO
    assert item["options"]["names"] == ["Size", "Colour"], "both features at once"
    jam = next(o for o in asked.json()["bound"]["offerings"] if o["name"] == "Jam")
    assert jam["images"] == []
    assert "X-Renderer-Features" in asked.headers["vary"]
    # a renderer that does not ask gets the body it got before
    for features in ({}, {"X-Renderer-Features": "options"}):
        plain = by_host(pg_client, host, **features)
        assert "images" not in shirt_of(plain)
        assert plain.headers["etag"] != asked.headers["etag"]
    only = shirt_of(by_host(pg_client, host, **{"X-Renderer-Features": "gallery"}))
    assert only["images"] == [PHOTO, BACK] and only["price"] is None and "options" not in only


def test_the_preview_route_sends_the_gallery_too(pg_client, db_session, shop):
    site = db_session.get(Site, shop.site["id"])
    url = f"/api/v1/public/sites/{site.id}/versions/{site.published_version_id}"
    assert "images" not in shirt_of(pg_client.get(url, headers=renderer()))
    asked = pg_client.get(url, headers=renderer(**{"X-Renderer-Features": "gallery"}))
    assert shirt_of(asked)["images"] == [PHOTO]
