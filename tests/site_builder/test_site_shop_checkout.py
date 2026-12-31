"""Slice B, the buyer's side: the quote, delivery and discount codes at checkout, and counting code uses.

Money rules under test: the server computes every total in integer minor units, nothing is stored when
a checkout is refused, and a code use is counted once, when the order is paid.
"""

import csv
import io
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.db.models.site_commerce import OrderStatus, SiteDiscountCode, SiteOrder
from app.site_builder import collections, orders
from app.utils import http_rate_limiter as limiters
from tests.site_builder.commerce_helpers import (
    BUYER,
    ISLAND,
    MAINLAND,
    ORDERS_URL,
    SHOP_URL,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    checkout_body,
    fresh_ip,
    get_return,
    make_code,
    make_offering,
    make_order,
    paystack,  # noqa: F401  (fixture)
    post_checkout,
    post_quote,
    set_currency,
    set_keys,
    set_shop,
)
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    host_of,
    public_api_settings,
    published_site,
    secure_host_of,
)

BAD_CODE = "That code is not valid or has ended."
IDEM = "0f9c2a1e-77b1-4c43-9a57-2f7a4b0c9d11"


@pytest.fixture
def shop(pg_client, db_session, paystack):
    """A published site with test keys, two offerings (2,500 and 15,999 naira), two zones and pickup."""
    tenant, user, headers, site = published_site(pg_client, db_session)
    set_keys(db_session, tenant)
    rice = make_offering(db_session, tenant, name="Jollof rice (family pack)", price=2500)
    cake = make_offering(db_session, tenant, name="Birthday cake", price=15999)
    set_shop(db_session, tenant, zones=[ISLAND, MAINLAND], pickup=True)

    class Shop:
        pass

    s = Shop()
    s.tenant, s.headers, s.site, s.rice, s.cake = tenant, headers, site, rice, cake
    s.host = secure_host_of(site)
    return s


def orders_of(db, tenant):
    db.expire_all()
    return db.query(SiteOrder).filter(SiteOrder.tenant_id == tenant.id).all()


def used(db, code):
    db.expire_all()
    return db.get(SiteDiscountCode, code.id).used_count


def buy(pg_client, shop, *, lines=None, ip=None, headers=None, **extra):
    body = checkout_body(*(lines or [(shop.rice, 2)]), **{"delivery": ISLAND["id"], **extra})
    return post_checkout(pg_client, shop.host, body, ip=ip, **(headers or {}))


def quote(pg_client, shop, *, lines=None, host=None, ip=None, **extra):
    body = {
        "items": [{"offering_id": str(o.id), "qty": q} for o, q in (lines or [(shop.rice, 2)])],
        **extra,
    }
    return post_quote(pg_client, host or shop.host, body, ip=ip)


def refused(pg_client, db_session, paystack, shop, code, *, status=422, **kwargs):
    before = len(orders_of(db_session, shop.tenant))
    r = buy(pg_client, shop, **kwargs)
    assert r.status_code == status, r.text
    assert r.json()["error"]["code"] == code, r.text
    assert len(orders_of(db_session, shop.tenant)) == before, "a refusal stores nothing"
    assert paystack.calls_to("/transaction/initialize") == [], "nor reaches Paystack"
    return r


def paid(db, paystack, reference):
    order = orders.get_by_reference(db, reference)
    paystack.set_paid(reference, order.amount_minor)
    return orders.verify_order(db, order)


# --- the quote ------------------------------------------------------------------------------------------


def test_a_quote_prices_items_delivery_and_discount_and_stores_nothing(
    pg_client, db_session, shop, paystack
):
    code = make_code(db_session, shop.tenant, "SAVE10", value=10)
    r = quote(
        pg_client,
        shop,
        lines=[(shop.rice, 2), (shop.cake, 1)],
        delivery=ISLAND["id"],
        discount_code=" save10 ",
    )
    assert r.status_code == 200, r.text
    assert r.json() == {
        "currency": "NGN",
        "items_minor": 2_099_900,
        "discount_minor": 209_990,
        "delivery_minor": 250_000,
        "total_minor": 2_139_910,
        "lines": [
            {
                "name": "Jollof rice (family pack)",
                "qty": 2,
                "unit_amount_minor": 250_000,
                "line_amount_minor": 500_000,
            },
            {
                "name": "Birthday cake",
                "qty": 1,
                "unit_amount_minor": 1_599_900,
                "line_amount_minor": 1_599_900,
            },
        ],
        "delivery_options": [ISLAND, MAINLAND],
        "pickup_enabled": True,
        "delivery_unavailable": False,
        "delivery": ISLAND["id"],
        "discount": "SAVE10",
        "discount_error": None,
    }
    assert r.headers["cache-control"] == "no-store"
    assert orders_of(db_session, shop.tenant) == [] and paystack.calls == []
    assert used(db_session, code) == 0


@pytest.mark.parametrize(
    ("sent", "chosen", "fee"),
    [
        (None, None, 0),
        ("", None, 0),
        ("pickup", "pickup", 0),
        (MAINLAND["id"], MAINLAND["id"], 150_000),
        ("gone-zone", None, 0),
        (7, None, 0),
    ],
)
def test_a_quote_reports_the_delivery_it_priced(pg_client, shop, sent, chosen, fee):
    body = quote(pg_client, shop, delivery=sent).json()
    assert body["delivery"] == chosen and body["delivery_minor"] == fee
    assert body["total_minor"] == 500_000 + fee


def test_a_quote_without_zones_or_pickup_offers_nothing(pg_client, db_session, shop):
    set_shop(db_session, shop.tenant)
    body = quote(pg_client, shop, delivery="pickup").json()
    assert body["delivery_options"] == [] and body["pickup_enabled"] is False
    assert body["delivery_unavailable"] is False  # nothing to choose is not a fault
    assert body["delivery"] is None and body["delivery_minor"] == 0
    assert body["discount"] is None and body["discount_error"] is None


def test_every_bad_code_reads_the_same_in_a_quote(pg_client, db_session, shop):
    other, _, _, _ = published_site(pg_client, db_session, name="Other Shop")
    make_code(db_session, other, "THEIRS")
    make_code(db_session, shop.tenant, "OFF", active=False)
    make_code(db_session, shop.tenant, "ENDED", ends_at=datetime.now(UTC) - timedelta(seconds=1))
    make_code(db_session, shop.tenant, "SPENT", max_uses=2, used_count=2)
    held = make_code(db_session, shop.tenant, "HELD", max_uses=1)
    order = make_order(db_session, shop.tenant, shop.site)
    order.discount_code_id = held.id
    db_session.commit()
    answers = []
    for sent in ("NOPE", "THEIRS", "OFF", "ENDED", "SPENT", "HELD", "x y", "A" * 300, 12):
        r = quote(pg_client, shop, discount_code=sent)
        assert r.status_code == 200, r.text
        answers.append(r.json())
    assert all(a == answers[0] for a in answers)
    assert answers[0]["discount"] is None and answers[0]["discount_error"] == BAD_CODE
    assert answers[0]["discount_minor"] == 0 and answers[0]["total_minor"] == 500_000


def test_a_quote_may_total_nothing_but_never_below(pg_client, db_session, shop):
    make_code(db_session, shop.tenant, "FREE", kind="fixed", value=9_000_000)
    body = quote(pg_client, shop, delivery="pickup", discount_code="FREE").json()
    assert body["discount_minor"] == 500_000 and body["total_minor"] == 0


def test_a_quote_refuses_a_bad_cart_like_checkout(pg_client, shop):
    r = post_quote(pg_client, shop.host, {"items": []})
    assert r.status_code == 422 and r.json()["error"]["code"] == "empty_cart"
    other = post_quote(pg_client, shop.host, {"items": [{"offering_id": str(uuid4()), "qty": 1}]})
    assert other.json()["error"]["code"] == "unknown_offering"


def test_a_quote_is_only_for_the_secure_host_with_the_renderer_key(pg_client, shop):
    r = quote(pg_client, shop, host=host_of(shop.site))
    assert r.status_code == 404 and r.json()["error"]["code"] == "site_not_found"
    bare = pg_client.post(f"/api/v1/public/sites/{shop.host}/checkout/quote", json={"items": []})
    assert bare.status_code == 401 and bare.json()["error"]["code"] == "unauthorized"


def test_a_quote_has_its_own_limits(pg_client, shop, monkeypatch):
    assert limiters.site_checkout_quote_ip_limiter.max_calls == 30
    assert limiters.site_checkout_quote_site_limiter.max_calls == 300
    monkeypatch.setattr(limiters.site_checkout_quote_ip_limiter, "max_calls", 2)
    ip = fresh_ip()
    body = {"items": [{"offering_id": str(shop.rice.id), "qty": 1}]}
    codes = [post_quote(pg_client, shop.host, body, ip=ip).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    # quoting does not use up the visitor's checkout allowance
    assert buy(pg_client, shop, ip=ip).status_code == 201
    monkeypatch.setattr(limiters.site_checkout_quote_ip_limiter, "max_calls", 30)
    monkeypatch.setattr(limiters.site_checkout_quote_site_limiter, "max_calls", 1)
    codes = [post_quote(pg_client, shop.host, body).status_code for _ in range(2)]
    assert codes[-1] == 429


# --- delivery at checkout -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sent", "name", "fee"),
    [(ISLAND["id"], "Island", 250_000), ("pickup", "Pickup", 0)],
)
def test_the_delivery_choice_is_added_to_the_total_and_kept(
    pg_client, db_session, shop, paystack, sent, name, fee
):
    r = buy(pg_client, shop, delivery=sent)
    assert r.status_code == 201, r.text
    (order,) = orders_of(db_session, shop.tenant)
    assert order.amount_minor == 500_000 + fee
    assert (order.delivery_name, order.delivery_fee_minor) == (name, fee)
    assert (order.discount_code, order.discount_minor, order.discount_code_id) == (None, 0, None)
    assert paystack.calls_to("/transaction/initialize")[0]["json"]["amount"] == 500_000 + fee


@pytest.mark.parametrize("sent", [None, "", "   "])
def test_a_shop_with_delivery_choices_requires_one(pg_client, db_session, shop, paystack, sent):
    refused(pg_client, db_session, paystack, shop, "delivery_required", delivery=sent)


@pytest.mark.parametrize("sent", ["gone-zone", 3, ["x"], "PICKUP", "x" * 500])
def test_an_unknown_delivery_is_refused(pg_client, db_session, shop, paystack, sent):
    refused(pg_client, db_session, paystack, shop, "unknown_delivery", delivery=sent)


def test_another_tenants_zone_never_applies(pg_client, db_session, shop, paystack):
    other, _, _, _ = published_site(pg_client, db_session, name="Other Shop")
    set_shop(db_session, other, zones=[{"id": "their-zone", "name": "Free", "fee_minor": 0}])
    refused(pg_client, db_session, paystack, shop, "unknown_delivery", delivery="their-zone")


def test_pickup_that_is_off_is_refused(pg_client, db_session, shop, paystack):
    set_shop(db_session, shop.tenant, zones=[ISLAND], pickup=False)
    refused(pg_client, db_session, paystack, shop, "unknown_delivery", delivery="pickup")


def test_pickup_alone_still_has_to_be_chosen(pg_client, db_session, shop, paystack):
    set_shop(db_session, shop.tenant, pickup=True)
    refused(pg_client, db_session, paystack, shop, "delivery_required", delivery=None)
    assert buy(pg_client, shop, delivery="pickup").status_code == 201


def test_a_shop_with_no_delivery_ignores_what_is_sent(pg_client, db_session, shop):
    set_shop(db_session, shop.tenant)
    assert buy(pg_client, shop, delivery="anything").status_code == 201
    (order,) = orders_of(db_session, shop.tenant)
    assert order.amount_minor == 500_000
    assert (order.delivery_name, order.delivery_fee_minor) == (None, 0)


# --- the address, when the order is delivered to a zone ---------------------------------------------------

NO_ADDRESS = {k: v for k, v in BUYER.items() if k != "address"}


@pytest.mark.parametrize("address", [None, "", "   "])
def test_delivery_to_a_zone_needs_an_address(pg_client, db_session, shop, paystack, address):
    buyer = NO_ADDRESS if address is None else {**NO_ADDRESS, "address": address}
    r = refused(pg_client, db_session, paystack, shop, "validation_failed", buyer=buyer)
    assert r.json()["error"]["details"]["fields"] == {"address": "required"}


def test_pickup_needs_no_address(pg_client, db_session, shop):
    assert buy(pg_client, shop, delivery="pickup", buyer=NO_ADDRESS).status_code == 201


def test_a_shop_without_delivery_needs_no_address_even_if_a_zone_is_sent(
    pg_client, db_session, shop
):
    set_shop(db_session, shop.tenant)
    assert buy(pg_client, shop, delivery=ISLAND["id"], buyer=NO_ADDRESS).status_code == 201


def test_a_quote_needs_no_buyer_or_address(pg_client, shop):
    assert quote(pg_client, shop, delivery=ISLAND["id"]).json()["delivery"] == ISLAND["id"]


# --- discount codes at checkout --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "value", "price", "discount"),
    [
        ("percent", 10, 2500, 25_000),
        ("percent", 33, 1, 33),
        ("percent", 1, 1, 1),
        ("percent", 90, 15999, 1_439_910),
        ("fixed", 50_000, 2500, 50_000),
        ("fixed", 9_999_999, 2500, 250_000),  # capped at the items: delivery is still paid
    ],
)
def test_the_discount_is_taken_off_the_items_only_in_whole_minor_units(
    pg_client, db_session, shop, paystack, kind, value, price, discount
):
    item = make_offering(db_session, shop.tenant, name="Thing", price=price)
    code = make_code(db_session, shop.tenant, "DEAL", kind=kind, value=value)
    r = buy(pg_client, shop, lines=[(item, 1)], discount_code="deal")
    assert r.status_code == 201, r.text
    (order,) = orders_of(db_session, shop.tenant)
    assert order.discount_minor == discount and isinstance(order.discount_minor, int)
    assert order.amount_minor == price * 100 - discount + 250_000
    assert order.discount_code == "DEAL" and order.discount_code_id == code.id
    assert paystack.calls_to("/transaction/initialize")[0]["json"]["amount"] == order.amount_minor
    assert used(db_session, code) == 0, "a use is counted when the money arrives"


def test_a_percentage_rounds_down(pg_client, db_session, shop):
    # 1 naira + 1 naira + 1 naira = 300 kobo; 33% = 99 kobo exactly; 7% of 100 = 7
    assert orders.shop.discount_for("percent", 33, 299) == 98
    assert orders.shop.discount_for("percent", 90, 1) == 0
    assert orders.shop.discount_for("fixed", 500, 299) == 299


def test_an_order_that_comes_to_nothing_is_too_small(pg_client, db_session, shop, paystack):
    make_code(db_session, shop.tenant, "FREE", kind="fixed", value=500_000)
    refused(
        pg_client,
        db_session,
        paystack,
        shop,
        "order_too_small",
        delivery="pickup",
        discount_code="FREE",
    )


def test_delivery_cannot_push_an_order_over_the_ceiling(pg_client, db_session, shop, paystack):
    big = make_offering(db_session, shop.tenant, name="Land", price=100_000_000)
    refused(pg_client, db_session, paystack, shop, "order_too_large", lines=[(big, 1)])


@pytest.mark.parametrize("sent", ["NOPE", "OFF", "ENDED", "SPENT", "THEIRS", "x y", 5, ["A"]])
def test_a_bad_code_refuses_the_checkout(pg_client, db_session, shop, paystack, sent):
    other, _, _, _ = published_site(pg_client, db_session, name="Other Shop")
    make_code(db_session, other, "THEIRS")
    make_code(db_session, shop.tenant, "OFF", active=False)
    make_code(db_session, shop.tenant, "ENDED", ends_at=datetime.now(UTC) - timedelta(seconds=1))
    make_code(db_session, shop.tenant, "SPENT", max_uses=1, used_count=1)
    r = refused(pg_client, db_session, paystack, shop, "invalid_discount_code", discount_code=sent)
    assert r.json()["error"]["message"] == BAD_CODE


@pytest.mark.parametrize("sent", [None, "", "  "])
def test_an_empty_code_field_is_no_code(pg_client, db_session, shop, sent):
    assert buy(pg_client, shop, discount_code=sent).status_code == 201
    (order,) = orders_of(db_session, shop.tenant)
    assert order.discount_code is None and order.discount_minor == 0


def test_the_expected_total_is_compared_with_the_final_total(pg_client, db_session, shop, paystack):
    make_code(db_session, shop.tenant, "SAVE10")
    # 500,000 items - 50,000 discount + 250,000 delivery
    for stale in (500_000, 450_000, 750_000):
        refused(
            pg_client,
            db_session,
            paystack,
            shop,
            "price_changed",
            status=409,
            discount_code="SAVE10",
            expected_total_minor=stale,
        )
    r = buy(pg_client, shop, discount_code="SAVE10", expected_total_minor=700_000)
    assert r.status_code == 201, r.text


def test_email_is_required(pg_client, db_session, shop, paystack):
    buyer = {k: v for k, v in BUYER.items() if k != "email"}
    body = checkout_body((shop.rice, 1), buyer=buyer, delivery="pickup")
    r = post_checkout(pg_client, shop.host, body)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "validation_failed"
    assert r.json()["error"]["details"]["fields"] == {"email": "required"}
    assert orders_of(db_session, shop.tenant) == [] and paystack.calls == []


# --- holds: who may still use a code ---------------------------------------------------------------------


def test_a_pending_order_holds_a_use_for_24_hours(pg_client, db_session, shop, paystack):
    code = make_code(db_session, shop.tenant, "ONCE", max_uses=1)
    assert buy(pg_client, shop, discount_code="ONCE").status_code == 201
    r = buy(pg_client, shop, discount_code="ONCE", ip=fresh_ip())
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_discount_code"
    (order,) = orders_of(db_session, shop.tenant)
    order.created_at = datetime.now(UTC) - timedelta(hours=24, minutes=1)
    db_session.commit()
    assert buy(pg_client, shop, discount_code="ONCE", ip=fresh_ip()).status_code == 201
    assert used(db_session, code) == 0


def test_an_order_that_never_started_holds_nothing(pg_client, db_session, shop, paystack):
    make_code(db_session, shop.tenant, "ONCE", max_uses=1)
    paystack.init_status = 400
    assert buy(pg_client, shop, discount_code="ONCE").status_code == 502
    paystack.init_status = 200
    assert buy(pg_client, shop, discount_code="ONCE").status_code == 201


def test_uses_and_holds_add_up(pg_client, db_session, shop):
    make_code(db_session, shop.tenant, "THREE", max_uses=3, used_count=2)
    assert buy(pg_client, shop, discount_code="THREE").status_code == 201
    assert buy(pg_client, shop, discount_code="THREE").status_code == 422


@pytest.mark.parametrize("outcome", ["failed", "reversed"])
def test_a_declined_order_still_holds_its_use(pg_client, db_session, shop, paystack, outcome):
    """It can still turn paid (Paystack lets the buyer try again on the same page), so its use must not
    be given to somebody else meanwhile."""
    code = make_code(db_session, shop.tenant, "ONCE", max_uses=1)
    ref = buy(pg_client, shop, discount_code="ONCE").json()["reference"]
    order = orders.get_by_reference(db_session, ref)
    paystack.set_paid(ref, order.amount_minor, status=outcome)
    assert orders.verify_order(db_session, order).status == OrderStatus.FAILED
    r = buy(pg_client, shop, discount_code="ONCE", ip=fresh_ip())
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_discount_code", r.text
    assert quote(pg_client, shop, discount_code="ONCE").json()["discount_error"] == BAD_CODE
    assert paid(db_session, paystack, ref).status == OrderStatus.PAID
    assert used(db_session, code) == 1
    assert len(orders_of(db_session, shop.tenant)) == 1


@pytest.mark.parametrize(
    ("status", "note", "holds"),
    [
        ("pending", None, True),
        ("pending", "key_changed", True),
        ("expired", "unpaid_after_ttl", True),
        ("failed", "failed", True),
        ("failed", "reversed", True),
        ("failed", "init_failed", False),  # the buyer never got a payment link
        ("failed", "key_rejected", False),
        ("mismatch", "amount_mismatch", False),
        ("paid", None, False),  # counted in used_count instead
    ],
)
def test_only_an_order_that_could_still_be_paid_holds_a_use(
    pg_client, db_session, shop, status, note, holds
):
    code = make_code(db_session, shop.tenant, "ONCE", max_uses=1)
    order = make_order(db_session, shop.tenant, shop.site, status=status, status_note=note)
    order.discount_code_id = code.id
    db_session.commit()
    body = quote(pg_client, shop, discount_code="ONCE").json()
    assert body["discount"] == (None if holds else "ONCE"), body
    order.created_at = datetime.now(UTC) - timedelta(hours=24, minutes=1)
    db_session.commit()
    assert quote(pg_client, shop, discount_code="ONCE").json()["discount"] == "ONCE"


# --- one visitor cannot sit on every use ------------------------------------------------------------------


def test_one_visitor_holds_at_most_two_uses_of_a_small_code(pg_client, db_session, shop, paystack):
    make_code(db_session, shop.tenant, "MANY", max_uses=20)
    make_code(db_session, shop.tenant, "OTHER", max_uses=20)
    ip = fresh_ip()
    assert buy(pg_client, shop, discount_code="MANY", ip=ip).status_code == 201
    assert quote(pg_client, shop, discount_code="MANY", ip=ip).json()["discount"] == "MANY"
    key = {"Idempotency-Key": IDEM}
    second = buy(pg_client, shop, discount_code="MANY", ip=ip, headers=key)
    assert second.status_code == 201, second.text

    r = buy(pg_client, shop, discount_code="MANY", ip=ip)
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_discount_code", r.text
    assert r.json()["error"]["message"] == BAD_CODE
    body = quote(pg_client, shop, discount_code="MANY", ip=ip).json()
    assert body["discount"] is None and body["discount_error"] == BAD_CODE
    # a replay is still answered; other codes, other visitors and no code at all are untouched
    again = buy(pg_client, shop, discount_code="MANY", ip=ip, headers=key)
    assert again.status_code == 201 and again.json() == second.json()
    assert quote(pg_client, shop, discount_code="OTHER", ip=ip).json()["discount"] == "OTHER"
    other = fresh_ip()
    assert quote(pg_client, shop, discount_code="MANY", ip=other).json()["discount"] == "MANY"
    assert buy(pg_client, shop, discount_code="MANY", ip=other).status_code == 201
    assert buy(pg_client, shop, ip=ip).status_code == 201
    assert len(orders_of(db_session, shop.tenant)) == 4


def test_paid_and_old_orders_do_not_count_against_a_visitor(pg_client, db_session, shop, paystack):
    make_code(db_session, shop.tenant, "MANY", max_uses=20)
    ip = fresh_ip()
    first = buy(pg_client, shop, discount_code="MANY", ip=ip).json()["reference"]
    assert buy(pg_client, shop, discount_code="MANY", ip=ip).status_code == 201
    assert buy(pg_client, shop, discount_code="MANY", ip=ip).status_code == 422
    paid(db_session, paystack, first)
    third = buy(pg_client, shop, discount_code="MANY", ip=ip)
    assert third.status_code == 201, third.text
    assert buy(pg_client, shop, discount_code="MANY", ip=ip).status_code == 422
    for order in orders_of(db_session, shop.tenant):
        order.created_at = datetime.now(UTC) - timedelta(hours=25)
    db_session.commit()
    assert buy(pg_client, shop, discount_code="MANY", ip=ip).status_code == 201


@pytest.mark.parametrize(
    ("max_uses", "used", "limit"),
    [(1, 0, 2), (29, 0, 2), (30, 0, 3), (59, 0, 5), (100, 70, 3), (100, 95, 2), (100000, 0, 20)],
)
def test_a_visitors_holds_scale_with_the_uses_left(
    pg_client, db_session, shop, max_uses, used, limit
):
    """A tenth of the uses left, at least 2 and at most 20: buyers behind one address are not locked
    out of a large code, and one address cannot tie up what is left of it."""
    code = make_code(db_session, shop.tenant, "BIG", max_uses=max_uses)
    code.used_count = used
    db_session.commit()
    ip = fresh_ip()

    def hold(n):
        for _ in range(n):
            order = make_order(
                db_session,
                shop.tenant,
                shop.site,
                reference=f"lo-{uuid4().hex}",
                visitor_hash=collections.ip_hash(ip),
            )
            order.discount_code_id = code.id
        db_session.commit()

    def discount():
        return quote(pg_client, shop, discount_code="BIG", ip=ip).json()["discount"]

    hold(min(limit, max_uses) - 1)
    assert discount() == "BIG"
    hold(1)
    # a one-use code is used up before the visitor's limit is reached
    assert discount() is None


# --- the shop changed its currency ------------------------------------------------------------------------

OUTDATED = "This shop's delivery prices need updating. Please contact the shop to order."


def test_a_fixed_code_in_another_currency_is_a_bad_code(pg_client, db_session, shop, paystack):
    set_shop(db_session, shop.tenant)
    make_code(db_session, shop.tenant, "OLD", kind="fixed", value=200_000)
    set_currency(db_session, shop.tenant, "USD")
    body = quote(pg_client, shop, discount_code="OLD").json()
    assert body["currency"] == "USD"
    assert body["discount"] is None and body["discount_error"] == BAD_CODE
    assert body["discount_minor"] == 0 and body["total_minor"] == 500_000
    r = refused(pg_client, db_session, paystack, shop, "invalid_discount_code", discount_code="OLD")
    assert r.json()["error"]["message"] == BAD_CODE


@pytest.mark.parametrize(("kind", "value"), [("percent", 10), ("fixed", 50_000)])
def test_a_code_that_fits_the_new_currency_works(pg_client, db_session, shop, kind, value):
    """A percentage has no currency; a fixed code made after the change is in the new one."""
    set_shop(db_session, shop.tenant)
    made_in = "NGN" if kind == "percent" else "USD"
    make_code(db_session, shop.tenant, "DEAL", kind=kind, value=value, currency=made_in)
    set_currency(db_session, shop.tenant, "USD")
    assert quote(pg_client, shop, discount_code="DEAL").json()["discount_minor"] == 50_000
    assert buy(pg_client, shop, discount_code="DEAL").status_code == 201
    (order,) = orders_of(db_session, shop.tenant)
    assert order.currency == "USD" and order.amount_minor == 450_000


def test_zones_in_another_currency_are_not_offered_but_pickup_is(
    pg_client, db_session, shop, paystack
):
    set_currency(db_session, shop.tenant, "USD")
    body = quote(pg_client, shop, delivery=ISLAND["id"]).json()
    assert body["delivery_options"] == [] and body["pickup_enabled"] is True
    assert body["delivery_unavailable"] is False
    assert body["delivery"] is None and body["delivery_minor"] == 0
    refused(pg_client, db_session, paystack, shop, "unknown_delivery")
    refused(pg_client, db_session, paystack, shop, "delivery_required", delivery=None)
    assert buy(pg_client, shop, delivery="pickup").status_code == 201
    (order,) = orders_of(db_session, shop.tenant)
    assert order.currency == "USD" and order.amount_minor == 500_000


@pytest.mark.parametrize("sent", [ISLAND["id"], "pickup", "anything", None])
def test_a_shop_left_with_no_delivery_choice_refuses_the_checkout(
    pg_client, db_session, shop, paystack, sent
):
    """Never a free delivery: the fees typed for the old currency are not charged, nor dropped."""
    set_shop(db_session, shop.tenant, zones=[ISLAND, MAINLAND], pickup=False)
    set_currency(db_session, shop.tenant, "USD")
    body = quote(pg_client, shop, delivery=sent).json()
    assert body["delivery_options"] == [] and body["pickup_enabled"] is False
    assert body["delivery_unavailable"] is True
    assert body["delivery"] is None and body["delivery_minor"] == 0
    r = refused(
        pg_client, db_session, paystack, shop, "delivery_unavailable", status=409, delivery=sent
    )
    assert r.json()["error"]["message"] == OUTDATED


def test_saving_the_zones_again_offers_them_in_the_new_currency(pg_client, db_session, shop):
    set_currency(db_session, shop.tenant, "USD")
    r = pg_client.put(
        SHOP_URL,
        json={
            "delivery_zones": [{**ISLAND, "fee_minor": 500}],
            "pickup_enabled": False,
            "currency": "USD",
        },
        headers=shop.headers,
    )
    # the fixture's zone ids are kept
    assert r.status_code == 200, r.text
    body = quote(pg_client, shop, delivery=ISLAND["id"]).json()
    assert body["delivery"] == ISLAND["id"] and body["delivery_minor"] == 500
    assert body["delivery_unavailable"] is False


# --- the quote's ceiling -------------------------------------------------------------------------------


def test_a_quote_over_the_order_ceiling_is_refused_like_checkout(pg_client, db_session, shop):
    big = make_offering(db_session, shop.tenant, name="Land", price=100_000_000)
    at = quote(pg_client, shop, lines=[(big, 1)])
    assert at.status_code == 200 and at.json()["total_minor"] == 10_000_000_000
    over = quote(pg_client, shop, lines=[(big, 1)], delivery=ISLAND["id"])
    assert over.status_code == 422, over.text
    assert over.json()["error"]["code"] == "order_too_large"


# --- counting a use, once --------------------------------------------------------------------------------


def test_a_paid_order_counts_one_use_however_often_it_is_verified(
    pg_client, db_session, shop, paystack
):
    code = make_code(db_session, shop.tenant, "SAVE10")
    ref = buy(pg_client, shop, discount_code="SAVE10").json()["reference"]
    assert used(db_session, code) == 0
    order = paid(db_session, paystack, ref)
    assert order.status == OrderStatus.PAID and used(db_session, code) == 1
    orders.verify_order(db_session, order)
    orders.verify_order(db_session, orders.get_by_reference(db_session, ref))
    get_return(pg_client, shop.host, ref)
    assert used(db_session, code) == 1


def test_a_verify_holding_a_stale_order_does_not_count_again(pg_client, db_session, shop, paystack):
    """The second caller read the order while it was still pending; the lock re-reads it."""
    code = make_code(db_session, shop.tenant, "SAVE10")
    ref = buy(pg_client, shop, discount_code="SAVE10").json()["reference"]
    paid(db_session, paystack, ref)
    stale = orders.get_by_reference(db_session, ref)
    from sqlalchemy.orm.attributes import set_committed_value

    set_committed_value(stale, "status", OrderStatus.PENDING)
    orders.verify_order(db_session, stale)
    assert used(db_session, code) == 1


@pytest.mark.parametrize("outcome", ["failed", "reversed", "amount", "pending"])
def test_an_order_that_is_not_paid_counts_nothing(pg_client, db_session, shop, paystack, outcome):
    code = make_code(db_session, shop.tenant, "SAVE10")
    ref = buy(pg_client, shop, discount_code="SAVE10").json()["reference"]
    order = orders.get_by_reference(db_session, ref)
    if outcome == "amount":
        paystack.set_paid(ref, order.amount_minor - 1)
    elif outcome != "pending":
        paystack.set_paid(ref, order.amount_minor, status=outcome)
    orders.verify_order(db_session, order)
    assert used(db_session, code) == 0


def test_a_payment_after_the_hold_ended_is_honoured_and_counted(
    pg_client, db_session, shop, paystack
):
    code = make_code(db_session, shop.tenant, "ONCE", max_uses=1)
    first = buy(pg_client, shop, discount_code="ONCE").json()["reference"]
    order = orders.get_by_reference(db_session, first)
    order.created_at = datetime.now(UTC) - timedelta(hours=30)
    order.status = OrderStatus.EXPIRED
    db_session.commit()
    second = buy(pg_client, shop, discount_code="ONCE", ip=fresh_ip()).json()["reference"]
    assert paid(db_session, paystack, second).status == OrderStatus.PAID
    late = paid(db_session, paystack, first)
    assert late.status == OrderStatus.PAID and late.discount_minor == 50_000
    assert used(db_session, code) == 2


def test_a_code_turned_off_after_checkout_is_still_counted_when_paid(
    pg_client, db_session, shop, paystack
):
    code = make_code(db_session, shop.tenant, "SAVE10")
    ref = buy(pg_client, shop, discount_code="SAVE10").json()["reference"]
    code.active = False
    db_session.commit()
    assert paid(db_session, paystack, ref).status == OrderStatus.PAID
    assert used(db_session, code) == 1


def test_the_order_is_locked_before_the_code(pg_client, db_session, shop, paystack, monkeypatch):
    make_code(db_session, shop.tenant, "SAVE10")
    ref = buy(pg_client, shop, discount_code="SAVE10").json()["reference"]
    seen: list[str] = []
    real = db_session.execute

    def spy(statement, *args, **kwargs):
        text = str(statement)
        if "FOR UPDATE" in text:
            seen.append("code" if "site_discount_codes" in text else "order")
        return real(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", spy)
    paid(db_session, paystack, ref)
    assert seen == ["order", "code"]


# --- the same key twice ----------------------------------------------------------------------------------


def test_a_double_click_on_the_last_use_gets_the_same_payment(
    pg_client, db_session, shop, paystack
):
    """The replay is answered before the code is counted: the order's own hold cannot refuse it."""
    make_code(db_session, shop.tenant, "LAST", max_uses=3, used_count=2)
    ip, key = fresh_ip(), {"Idempotency-Key": IDEM}
    first = buy(pg_client, shop, discount_code="LAST", ip=ip, headers=key)
    again = buy(pg_client, shop, discount_code="LAST", ip=ip, headers=key)
    assert first.status_code == again.status_code == 201, again.text
    assert again.json() == first.json()
    assert len(orders_of(db_session, shop.tenant)) == 1
    assert len(paystack.calls_to("/transaction/initialize")) == 1
    # without the key it is a new order, and the buyer's own pending one still holds the use
    r = buy(pg_client, shop, discount_code="LAST", ip=ip)
    assert r.json()["error"]["code"] == "invalid_discount_code", r.text


def test_a_repeat_with_the_same_key_delivery_and_code_is_the_same_order(
    pg_client, db_session, shop, paystack
):
    make_code(db_session, shop.tenant, "ONCE", max_uses=1)
    ip, key = fresh_ip(), {"Idempotency-Key": IDEM}
    first = buy(pg_client, shop, discount_code="ONCE", ip=ip, headers=key)
    assert first.status_code == 201, first.text
    # its own hold has used the last one, the zone has gone and the code is typed differently
    set_shop(db_session, shop.tenant, zones=[MAINLAND], pickup=True)
    again = buy(pg_client, shop, discount_code=" once ", ip=ip, headers=key)
    assert again.status_code == 201 and again.json() == first.json()
    assert again.headers["idempotent-replayed"] == "true"
    assert len(orders_of(db_session, shop.tenant)) == 1


@pytest.mark.parametrize(
    "changed",
    [
        {"delivery": MAINLAND["id"]},
        {"delivery": "pickup"},
        {"delivery": None},
        {"discount_code": None},
        {"discount_code": "OTHER"},
        {"discount_code": "not a code"},
        {"lines": "more"},
    ],
)
def test_the_same_key_for_something_else_is_refused(pg_client, db_session, shop, changed):
    make_code(db_session, shop.tenant, "SAVE10")
    make_code(db_session, shop.tenant, "OTHER")
    ip, key = fresh_ip(), {"Idempotency-Key": IDEM}
    assert buy(pg_client, shop, discount_code="SAVE10", ip=ip, headers=key).status_code == 201
    kwargs = {"discount_code": "SAVE10", **changed}
    if kwargs.get("lines") == "more":
        kwargs["lines"] = [(shop.rice, 3)]
    r = buy(pg_client, shop, ip=ip, headers=key, **kwargs)
    assert r.status_code == 422 and r.json()["error"]["code"] == "idempotency_key_reused", r.text
    assert len(orders_of(db_session, shop.tenant)) == 1


def test_a_repeat_on_a_shop_without_delivery_matches_whatever_is_sent(pg_client, db_session, shop):
    set_shop(db_session, shop.tenant)
    ip, key = fresh_ip(), {"Idempotency-Key": IDEM}
    first = buy(pg_client, shop, delivery="x", ip=ip, headers=key)
    again = buy(pg_client, shop, delivery=None, ip=ip, headers=key)
    assert again.status_code == 201 and again.json() == first.json()


@pytest.mark.parametrize(
    "changed",
    [{"expected_total_minor": 699_999}, {"expected_currency": "USD"}],
)
def test_the_same_key_with_another_shown_total_is_refused(
    pg_client, db_session, shop, paystack, changed
):
    ip, key = fresh_ip(), {"Idempotency-Key": IDEM}
    seen = {"expected_total_minor": 750_000, "expected_currency": "NGN"}
    first = buy(pg_client, shop, ip=ip, headers=key, **seen)
    assert first.status_code == 201, first.text
    r = buy(pg_client, shop, ip=ip, headers=key, **{**seen, **changed})
    assert r.status_code == 422 and r.json()["error"]["code"] == "idempotency_key_reused", r.text
    for same in (seen, {}, {"expected_currency": "ngn"}):
        again = buy(pg_client, shop, ip=ip, headers=key, **same)
        assert again.status_code == 201 and again.json() == first.json(), again.text
    assert len(orders_of(db_session, shop.tenant)) == 1
    assert len(paystack.calls_to("/transaction/initialize")) == 1


# --- what the buyer and the owner see ---------------------------------------------------------------------


def test_the_return_page_shows_the_discount_and_delivery(pg_client, db_session, shop, paystack):
    make_code(db_session, shop.tenant, "SAVE10")
    ref = buy(pg_client, shop, discount_code="SAVE10").json()["reference"]
    view = get_return(pg_client, shop.host, ref).json()["order"]
    assert view["discount_minor"] == 50_000
    assert view["delivery_name"] == "Island" and view["delivery_fee_minor"] == 250_000
    assert view["amount_minor"] == 700_000
    assert "discount_code" not in view and "discount_code_id" not in view


def test_the_owner_sees_discount_and_delivery_on_the_order_and_in_the_csv(
    pg_client, db_session, shop
):
    set_shop(db_session, shop.tenant, zones=[{**ISLAND, "name": "=Island"}])
    make_code(db_session, shop.tenant, "-SAVE", value=10)
    assert buy(pg_client, shop, discount_code="-SAVE").status_code == 201
    (row,) = pg_client.get(ORDERS_URL, headers=shop.headers).json()["data"]
    assert row["discount_code"] == "-SAVE" and row["discount_minor"] == 50_000
    assert row["delivery_name"] == "=Island" and row["delivery_fee_minor"] == 250_000
    one = pg_client.get(f"{ORDERS_URL}/{row['id']}", headers=shop.headers).json()["data"]
    assert one == row
    text = pg_client.get(f"{ORDERS_URL}/export.csv", headers=shop.headers).text
    (line,) = list(csv.DictReader(io.StringIO(text)))
    assert line["amount"] == "7000.00"
    assert line["discount_code"] == "'-SAVE" and line["delivery_name"] == "'=Island"
    assert line["discount"] == "500.00" and line["delivery_fee"] == "2500.00"


def test_an_order_from_before_reads_with_zeroes(pg_client, db_session, shop):
    make_order(db_session, shop.tenant, shop.site)
    (row,) = pg_client.get(ORDERS_URL, headers=shop.headers).json()["data"]
    assert row["discount_code"] is None and row["discount_minor"] == 0
    assert row["delivery_name"] is None and row["delivery_fee_minor"] == 0
