"""T3: creating a checkout (`POST /api/v1/public/sites/{host}/checkout`).

Review Focus 3, cart tampering: the browser says WHAT is bought and how many; the server says what it
costs. Everything else is refused before an order exists or Paystack is called.
"""

import logging
from uuid import UUID, uuid4

import pytest

from app.core.config import settings
from app.db.models.offering import OfferingAvailability, OfferingPriceMode, OfferingStatus
from app.db.models.site import Site, SiteStatus
from app.db.models.site_commerce import OrderStatus, SiteOrder, SitePaymentSettings
from app.site_builder import orders
from app.utils import http_rate_limiter as limiters
from tests.site_builder.commerce_helpers import (
    BUYER,
    LIVE_SECRET,
    PUBLIC,
    SECRET,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    checkout_body,
    fresh_ip,
    get_config,
    make_offering,
    paystack,  # noqa: F401  (fixture)
    post_checkout,
    renderer_headers,
    set_keys,
)
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    host_of,
    public_api_settings,
    published_site,
    secure_host_of,
)


@pytest.fixture
def shop(pg_client, db_session, paystack):
    """A published site whose tenant has test keys and two priced offerings."""
    tenant, user, headers, site = published_site(pg_client, db_session)
    set_keys(db_session, tenant)
    rice = make_offering(db_session, tenant, name="Jollof rice (family pack)", price=2500)
    cake = make_offering(db_session, tenant, name="Birthday cake", price=15999)
    return tenant, site, secure_host_of(site), rice, cake


def orders_of(db, tenant):
    db.expire_all()
    return db.query(SiteOrder).filter(SiteOrder.tenant_id == tenant.id).all()


def refused(pg_client, db_session, paystack, tenant, host, body, code, status=422):
    r = post_checkout(pg_client, host, body)
    assert r.status_code == status, r.text
    assert r.json()["error"]["code"] == code, r.text
    assert orders_of(db_session, tenant) == [], "a refused cart must not leave an order"
    assert paystack.calls_to("/transaction/initialize") == [], "nor reach Paystack"
    return r


# --- the happy path -------------------------------------------------------------------------------------


def test_a_checkout_prices_from_the_catalogue_and_starts_a_paystack_payment(
    pg_client, db_session, shop, paystack
):
    tenant, site, host, rice, cake = shop
    r = post_checkout(pg_client, host, checkout_body((rice, 2), (cake, 1)))
    assert r.status_code == 201, r.text
    body = r.json()
    assert set(body) == {"authorization_url", "reference"}
    assert body["authorization_url"].startswith("https://checkout.paystack.com/")

    (order,) = orders_of(db_session, tenant)
    assert order.reference == body["reference"] and order.reference.startswith("lo-")
    assert order.status == OrderStatus.PENDING and order.paid_at is None
    # 2 x 2,500 + 15,999 naira = 20,999 naira = 2,099,900 kobo, as an integer
    assert order.amount_minor == 2_099_900 and order.currency == "NGN"
    assert order.mode.value == "test"
    assert order.items == [
        {
            "offering_id": str(rice.id),
            "name": "Jollof rice (family pack)",
            "qty": 2,
            "unit_amount_minor": 250_000,
            "line_amount_minor": 500_000,
        },
        {
            "offering_id": str(cake.id),
            "name": "Birthday cake",
            "qty": 1,
            "unit_amount_minor": 1_599_900,
            "line_amount_minor": 1_599_900,
        },
    ]
    assert order.buyer == BUYER and str(order.site_id) == site["id"]

    (init,) = paystack.calls_to("/transaction/initialize")
    assert init["secret"] == SECRET  # the tenant's own key, never the platform's
    assert init["secret"] != settings.PAYSTACK_SECRET_KEY
    sent = init["json"]
    assert sent["amount"] == 2_099_900 and isinstance(sent["amount"], int)
    assert sent["currency"] == "NGN" and sent["email"] == BUYER["email"]
    assert sent["reference"] == order.reference
    assert sent["callback_url"] == f"https://{host}/_luran/checkout/return"
    # nothing the buyer typed except their email goes to Paystack
    assert BUYER["name"] not in str(sent) and BUYER["phone"] not in str(sent)
    assert BUYER["address"] not in str(sent)


def test_the_buyers_details_are_stored_encrypted(pg_client, db_session, shop):
    from sqlalchemy import text

    tenant, site, host, rice, cake = shop
    post_checkout(pg_client, host, checkout_body((rice, 1)))
    raw = db_session.execute(
        text("SELECT buyer FROM site_orders WHERE tenant_id = :t"), {"t": tenant.id}
    ).scalar_one()
    assert BUYER["phone"] not in raw and "Ada" not in raw


def test_a_price_sent_by_the_browser_is_ignored(pg_client, db_session, shop, paystack):
    tenant, site, host, rice, cake = shop
    body = checkout_body((rice, 1))
    body["items"][0].update({"price": 1, "unit_amount": 1, "amount": 1, "amount_minor": 1})
    body.update({"total": 1, "amount": 1, "amount_minor": 1, "currency": "NGN"})
    r = post_checkout(pg_client, host, body)
    assert r.status_code == 201, r.text
    (order,) = orders_of(db_session, tenant)
    assert order.amount_minor == 250_000
    assert paystack.calls_to("/transaction/initialize")[0]["json"]["amount"] == 250_000


# --- the total the buyer was shown ----------------------------------------------------------------------

PRICE_CHANGED = "The price of something in your cart changed. Check the new total, then pay."


def test_the_total_the_buyer_saw_is_accepted_when_it_is_still_the_price(
    pg_client, db_session, shop
):
    tenant, site, host, rice, cake = shop
    r = post_checkout(pg_client, host, checkout_body((rice, 2), expected_total_minor=500_000))
    assert r.status_code == 201, r.text
    (order,) = orders_of(db_session, tenant)
    assert order.amount_minor == 500_000


@pytest.mark.parametrize("seen", [499_999, 500_001, 0, 10**30])
def test_a_total_that_is_no_longer_the_price_creates_nothing(
    pg_client, db_session, paystack, shop, seen
):
    tenant, site, host, rice, cake = shop
    body = checkout_body((rice, 2), expected_total_minor=seen)
    r = refused(pg_client, db_session, paystack, tenant, host, body, "price_changed", status=409)
    assert r.json() == {"error": {"code": "price_changed", "message": PRICE_CHANGED}}


@pytest.mark.parametrize("seen", ["500000", 500000.0, True, False, -1, None, [], {}])
def test_a_total_that_is_not_a_whole_number_is_refused(pg_client, db_session, paystack, shop, seen):
    tenant, site, host, rice, cake = shop
    body = checkout_body((rice, 2), expected_total_minor=seen)
    r = refused(pg_client, db_session, paystack, tenant, host, body, "validation_failed")
    assert r.json()["error"]["details"] == {"fields": {"expected_total_minor": "invalid"}}


@pytest.mark.parametrize("seen", ["NGN", "ngn"])
def test_the_currency_the_buyer_saw_is_accepted_in_either_case(pg_client, shop, seen):
    tenant, site, host, rice, cake = shop
    body = checkout_body((rice, 1), expected_total_minor=250_000, expected_currency=seen)
    r = post_checkout(pg_client, host, body)
    assert r.status_code == 201, r.text


def test_a_shop_that_changed_currency_creates_nothing(pg_client, db_session, paystack, shop):
    """The same number in another currency is another price."""
    tenant, site, host, rice, cake = shop
    body = checkout_body((rice, 1), expected_total_minor=250_000, expected_currency="USD")
    r = refused(pg_client, db_session, paystack, tenant, host, body, "price_changed", status=409)
    assert r.json() == {"error": {"code": "price_changed", "message": PRICE_CHANGED}}


@pytest.mark.parametrize(
    "seen", ["", "NG", "NGNN", " NGN", "N1N", "\u20a6\u20a6\u20a6", 566, True, None, []]
)
def test_a_currency_that_is_not_three_letters_is_refused(
    pg_client, db_session, paystack, shop, seen
):
    tenant, site, host, rice, cake = shop
    body = checkout_body((rice, 1), expected_currency=seen)
    r = refused(pg_client, db_session, paystack, tenant, host, body, "validation_failed")
    assert r.json()["error"]["details"] == {"fields": {"expected_currency": "invalid"}}


def test_a_repeat_of_an_order_is_answered_again_even_after_a_price_change(
    pg_client, db_session, shop, paystack
):
    """The order already exists at the price the buyer saw: a retry must lead back to it."""
    tenant, site, host, rice, cake = shop
    body = checkout_body((rice, 1), expected_total_minor=250_000, expected_currency="NGN")
    ip, key = fresh_ip(), {"Idempotency-Key": "buyer-attempt-0001"}
    first = post_checkout(pg_client, host, body, ip=ip, **key)
    assert first.status_code == 201, first.text
    rice.price = 9_000
    db_session.commit()
    again = post_checkout(pg_client, host, {**body, "expected_currency": "USD"}, ip=ip, **key)
    assert again.status_code == 201 and again.json() == first.json()
    assert again.headers["Idempotent-Replayed"] == "true"
    other_key = {"Idempotency-Key": "buyer-attempt-0002"}
    fresh = post_checkout(pg_client, host, body, ip=ip, **other_key)
    assert fresh.status_code == 409 and fresh.json()["error"]["code"] == "price_changed"
    assert len(orders_of(db_session, tenant)) == 1
    assert len(paystack.calls_to("/transaction/initialize")) == 1


def test_duplicate_lines_are_merged_and_the_total_is_exact(pg_client, db_session, shop):
    tenant, site, host, rice, cake = shop
    r = post_checkout(pg_client, host, checkout_body((cake, 3), (cake, 4)))
    assert r.status_code == 201
    (order,) = orders_of(db_session, tenant)
    assert len(order.items) == 1 and order.items[0]["qty"] == 7
    assert order.amount_minor == 7 * 1_599_900  # no rounding anywhere


def test_forty_lines_are_allowed_and_forty_one_are_not(pg_client, db_session, shop, paystack):
    tenant, site, host, rice, cake = shop
    many = [make_offering(db_session, tenant, name=f"Item {i}", price=100 + i) for i in range(41)]
    ok = post_checkout(pg_client, host, checkout_body(*[(o, 1) for o in many[:40]]))
    assert ok.status_code == 201, ok.text
    before = len(orders_of(db_session, tenant))
    r = post_checkout(pg_client, host, checkout_body(*[(o, 1) for o in many]))
    assert r.status_code == 422 and r.json()["error"]["code"] == "too_many_items"
    assert len(orders_of(db_session, tenant)) == before


def test_quantity_fifty_is_the_ceiling(pg_client, db_session, shop):
    tenant, site, host, rice, cake = shop
    assert post_checkout(pg_client, host, checkout_body((rice, 50))).status_code == 201


# --- Review Focus 3: cart tampering ---------------------------------------------------------------------


@pytest.mark.parametrize("qty", [0, -1, 51, 1000, 10**9, 10**30, 1.5, "2", True, None])
def test_a_bad_quantity_is_refused(pg_client, db_session, paystack, shop, qty):
    tenant, site, host, rice, cake = shop
    body = checkout_body((rice, 1))
    body["items"][0]["qty"] = qty
    refused(pg_client, db_session, paystack, tenant, host, body, "invalid_quantity")


def test_the_same_offering_twice_cannot_get_past_the_quantity_ceiling(
    pg_client, db_session, paystack, shop
):
    tenant, site, host, rice, cake = shop
    refused(
        pg_client,
        db_session,
        paystack,
        tenant,
        host,
        checkout_body((rice, 30), (rice, 30)),
        "invalid_quantity",
    )


def test_an_offering_of_another_tenant_is_refused_like_an_unknown_one(
    pg_client, db_session, paystack, shop
):
    from tests.site_builder.conftest import new_tenant

    tenant, site, host, rice, cake = shop
    other_tenant, _, _ = new_tenant(db_session, "professional")
    theirs = make_offering(db_session, other_tenant, name="Their secret item", price=1)
    refused(
        pg_client,
        db_session,
        paystack,
        tenant,
        host,
        checkout_body((theirs, 1)),
        "unknown_offering",
    )
    # indistinguishable from an id that does not exist at all
    body = checkout_body((rice, 1))
    body["items"][0]["offering_id"] = str(uuid4())
    a = post_checkout(pg_client, host, body)
    b = post_checkout(pg_client, host, checkout_body((theirs, 1)))
    assert a.status_code == b.status_code == 422 and a.json() == b.json()
    assert orders_of(db_session, other_tenant) == []


@pytest.mark.parametrize("bad_id", ["not-a-uuid", "", "1", None, 7])
def test_a_malformed_offering_id_is_refused(pg_client, db_session, paystack, shop, bad_id):
    tenant, site, host, rice, cake = shop
    body = checkout_body((rice, 1))
    body["items"][0]["offering_id"] = bad_id
    refused(pg_client, db_session, paystack, tenant, host, body, "unknown_offering")


def test_an_archived_offering_is_refused(pg_client, db_session, paystack, shop):
    tenant, site, host, rice, cake = shop
    gone = make_offering(db_session, tenant, name="Old stock", status=OfferingStatus.ARCHIVED)
    refused(
        pg_client, db_session, paystack, tenant, host, checkout_body((gone, 1)), "unknown_offering"
    )


def test_a_deleted_offering_is_refused(pg_client, db_session, paystack, shop):
    tenant, site, host, rice, cake = shop
    doomed = make_offering(db_session, tenant, name="Doomed", price=100)
    body = checkout_body((doomed, 1))
    db_session.delete(doomed)
    db_session.commit()
    refused(pg_client, db_session, paystack, tenant, host, body, "unknown_offering")


@pytest.mark.parametrize(
    "availability", [OfferingAvailability.OUT_OF_STOCK, OfferingAvailability.ON_REQUEST]
)
def test_an_unavailable_offering_is_refused(pg_client, db_session, paystack, shop, availability):
    tenant, site, host, rice, cake = shop
    nope = make_offering(db_session, tenant, name="Sold out", availability=availability)
    refused(
        pg_client,
        db_session,
        paystack,
        tenant,
        host,
        checkout_body((nope, 1)),
        "offering_unavailable",
    )


def test_limited_stock_can_still_be_bought(pg_client, db_session, shop):
    tenant, site, host, rice, cake = shop
    few = make_offering(
        db_session, tenant, name="Last few", availability=OfferingAvailability.LIMITED
    )
    assert post_checkout(pg_client, host, checkout_body((few, 1))).status_code == 201


@pytest.mark.parametrize("mode", [OfferingPriceMode.ON_REQUEST, OfferingPriceMode.FROM])
def test_an_offering_without_a_firm_price_cannot_be_bought_online(
    pg_client, db_session, paystack, shop, mode
):
    tenant, site, host, rice, cake = shop
    quote = make_offering(db_session, tenant, name="Custom order", price_mode=mode, price=5000)
    refused(
        pg_client, db_session, paystack, tenant, host, checkout_body((quote, 1)), "not_purchasable"
    )


def test_mixed_currencies_are_refused(pg_client, db_session, paystack, shop):
    tenant, site, host, rice, cake = shop
    body = checkout_body((rice, 1), (cake, 1))
    body["items"][0]["currency"] = "NGN"
    body["items"][1]["currency"] = "USD"
    refused(pg_client, db_session, paystack, tenant, host, body, "mixed_currency")


def test_a_currency_that_is_not_the_catalogues_is_refused(pg_client, db_session, paystack, shop):
    tenant, site, host, rice, cake = shop
    body = checkout_body((rice, 1))
    body["items"][0][
        "currency"
    ] = "USD"  # the catalogue is in naira: the browser cannot re-denominate
    refused(pg_client, db_session, paystack, tenant, host, body, "mixed_currency")


def test_offerings_priced_in_different_currencies_are_refused(
    pg_client, db_session, paystack, shop, monkeypatch
):
    """Today a tenant has one catalogue currency; the check must hold if that ever changes."""
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(
        orders,
        "offering_currency",
        lambda db, offering, default: "USD" if offering.id == cake.id else "NGN",
    )
    refused(
        pg_client,
        db_session,
        paystack,
        tenant,
        host,
        checkout_body((rice, 1), (cake, 1)),
        "mixed_currency",
    )


def test_a_currency_paystack_cannot_take_is_refused(pg_client, db_session, paystack, shop):
    from app.db.models.offering import TenantOfferingsSettings

    tenant, site, host, rice, cake = shop
    db_session.query(TenantOfferingsSettings).filter_by(tenant_id=tenant.id).one().currency = "JPY"
    db_session.commit()
    refused(
        pg_client,
        db_session,
        paystack,
        tenant,
        host,
        checkout_body((rice, 1)),
        "currency_not_supported",
    )


def test_an_empty_cart_is_refused(pg_client, db_session, paystack, shop):
    tenant, site, host, rice, cake = shop
    refused(pg_client, db_session, paystack, tenant, host, checkout_body(), "empty_cart")


def test_a_cart_that_is_not_a_list_is_refused(pg_client, db_session, paystack, shop):
    tenant, site, host, rice, cake = shop
    for bad in (
        {"items": "x", "buyer": BUYER},
        {"items": {"a": 1}, "buyer": BUYER},
        {"buyer": BUYER},
    ):
        r = post_checkout(pg_client, host, bad)
        assert r.status_code == 422, bad
    assert orders_of(db_session, tenant) == []


def test_a_total_beyond_the_ceiling_is_refused(pg_client, db_session, paystack, shop):
    tenant, site, host, rice, cake = shop
    huge = make_offering(db_session, tenant, name="Yacht", price=90_000_000)
    refused(
        pg_client, db_session, paystack, tenant, host, checkout_body((huge, 50)), "order_too_large"
    )


# --- the buyer ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "change,field",
    [
        ({"name": ""}, "name"),
        ({"name": "   "}, "name"),
        ({"name": None}, "name"),
        ({"name": "x" * 121}, "name"),
        ({"phone": ""}, "phone"),
        ({"phone": None}, "phone"),
        ({"phone": "call me maybe"}, "phone"),
        ({"phone": "1" * 40}, "phone"),
        ({"email": "not an email"}, "email"),
        ({"address": "x" * 501}, "address"),
        ({"note": "x" * 501}, "note"),
    ],
)
def test_a_bad_buyer_is_refused_naming_the_field(
    pg_client, db_session, paystack, shop, change, field
):
    tenant, site, host, rice, cake = shop
    r = refused(
        pg_client,
        db_session,
        paystack,
        tenant,
        host,
        checkout_body((rice, 1), buyer={**BUYER, **change}),
        "validation_failed",
    )
    assert field in r.json()["error"]["details"]["fields"]


def test_a_missing_buyer_is_refused(pg_client, db_session, paystack, shop):
    tenant, site, host, rice, cake = shop
    body = checkout_body((rice, 1))
    del body["buyer"]
    r = post_checkout(pg_client, host, body)
    assert r.status_code == 422 and orders_of(db_session, tenant) == []


def test_control_characters_are_stripped_from_what_the_buyer_typed(pg_client, db_session, shop):
    tenant, site, host, rice, cake = shop
    buyer = {**BUYER, "name": "Ada\x00 Obi\x07", "note": "Gate\x1b[31m 4"}
    assert post_checkout(pg_client, host, checkout_body((rice, 1), buyer=buyer)).status_code == 201
    (order,) = orders_of(db_session, tenant)
    assert order.buyer["name"] == "Ada Obi" and "\x1b" not in order.buyer["note"]


def test_the_buyer_text_is_stored_as_typed_not_as_markup(pg_client, db_session, shop):
    """Rendered as text by whoever shows it; stored verbatim (never silently rewritten)."""
    tenant, site, host, rice, cake = shop
    buyer = {**BUYER, "note": "<img src=x onerror=alert(1)>"}
    assert post_checkout(pg_client, host, checkout_body((rice, 1), buyer=buyer)).status_code == 201
    (order,) = orders_of(db_session, tenant)
    assert order.buyer["note"] == "<img src=x onerror=alert(1)>"


def test_email_and_address_and_note_are_optional_when_a_fallback_mailbox_is_configured(
    pg_client, db_session, shop, paystack, monkeypatch
):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(settings, "SITE_CHECKOUT_FALLBACK_EMAIL_DOMAIN", "orders.example.com")
    buyer = {"name": "Ada Obi", "phone": "08012345678"}
    r = post_checkout(pg_client, host, checkout_body((rice, 1), buyer=buyer))
    assert r.status_code == 201, r.text
    (order,) = orders_of(db_session, tenant)
    assert paystack.calls_to("/transaction/initialize")[0]["json"]["email"] == (
        f"{order.reference}@orders.example.com"
    )
    assert order.buyer.get("email") in (None, "")


def test_without_a_fallback_mailbox_an_email_is_required(pg_client, db_session, paystack, shop):
    tenant, site, host, rice, cake = shop
    buyer = {"name": "Ada Obi", "phone": "08012345678"}
    r = refused(
        pg_client,
        db_session,
        paystack,
        tenant,
        host,
        checkout_body((rice, 1), buyer=buyer),
        "validation_failed",
    )
    assert "email" in r.json()["error"]["details"]["fields"]


# --- the site and the keys ------------------------------------------------------------------------------


def test_a_site_whose_owner_has_no_keys_cannot_take_payment(pg_client, db_session, shop, paystack):
    from app.db.models.site_commerce import SitePaymentSettings

    tenant, site, host, rice, cake = shop
    db_session.delete(db_session.get(SitePaymentSettings, tenant.id))
    db_session.commit()
    refused(
        pg_client,
        db_session,
        paystack,
        tenant,
        host,
        checkout_body((rice, 1)),
        "payments_not_configured",
        status=409,
    )


def test_an_unknown_host_is_404(pg_client, db_session, shop, paystack):
    tenant, site, host, rice, cake = shop
    r = post_checkout(pg_client, "nobody.sites.test", checkout_body((rice, 1)))
    assert r.status_code == 404 and r.json()["error"]["code"] == "site_not_found"
    assert post_checkout(pg_client, "not a host", checkout_body((rice, 1))).status_code in (
        400,
        404,
    )


def test_an_unpublished_site_cannot_take_payment(pg_client, db_session, shop, paystack):
    tenant, site, host, rice, cake = shop
    row = db_session.get(Site, UUID(site["id"]))
    row.status = SiteStatus.SUSPENDED
    db_session.commit()
    refused(
        pg_client,
        db_session,
        paystack,
        tenant,
        host,
        checkout_body((rice, 1)),
        "site_not_found",
        404,
    )


def test_an_offering_is_priced_for_the_tenant_who_owns_the_host_only(
    pg_client, db_session, shop, paystack
):
    """Two shops, one catalogue each: shop B's host cannot be used to buy shop A's items."""
    tenant, site, host, rice, cake = shop
    tenant_b, _, _, site_b = published_site(pg_client, db_session, name="Other Shop")
    set_keys(db_session, tenant_b)
    r = post_checkout(pg_client, secure_host_of(site_b), checkout_body((rice, 1)))
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_offering"
    assert paystack.calls_to("/transaction/initialize") == []


def test_the_renderer_key_is_required(pg_client, shop):
    tenant, site, host, rice, cake = shop
    url = f"/api/v1/public/sites/{host}/checkout"
    assert pg_client.post(url, json=checkout_body((rice, 1))).status_code == 401
    assert (
        pg_client.post(
            url, json=checkout_body((rice, 1)), headers={"X-Renderer-Key": "wrong-key-" + "x" * 30}
        ).status_code
        == 401
    )


def test_the_visitor_address_is_required(pg_client, shop):
    tenant, site, host, rice, cake = shop
    headers = {k: v for k, v in renderer_headers().items() if k != "X-Luran-Client-Ip"}
    r = pg_client.post(
        f"/api/v1/public/sites/{host}/checkout", json=checkout_body((rice, 1)), headers=headers
    )
    assert r.status_code == 400


# --- Paystack trouble -----------------------------------------------------------------------------------


def test_when_paystack_refuses_to_start_the_payment_the_order_is_failed_not_left_pending(
    pg_client, db_session, shop, paystack
):
    tenant, site, host, rice, cake = shop
    paystack.init_status = 400
    r = post_checkout(pg_client, host, checkout_body((rice, 1)))
    assert r.status_code == 502 and r.json()["error"]["code"] == "payment_provider_error"
    (order,) = orders_of(db_session, tenant)
    assert order.status == OrderStatus.FAILED and order.status_note == "init_failed"


def test_a_refusal_by_paystack_says_trying_again_cannot_help(pg_client, db_session, shop, paystack):
    tenant, site, host, rice, cake = shop
    paystack.init_status = (
        400  # an amount under Paystack's minimum, or a currency the account lacks
    )
    err = post_checkout(pg_client, host, checkout_body((rice, 1))).json()["error"]
    assert err["code"] == "payment_provider_error"
    assert err["details"] == {"reason": "refused"}
    assert err["message"] == orders.CHECKOUT_MESSAGES["payment_provider_refused"]
    assert "contact the shop" in err["message"]


def test_a_key_paystack_rejects_at_checkout_is_a_503_for_the_buyer(
    pg_client, db_session, shop, paystack
):
    tenant, site, host, rice, cake = shop
    paystack.rejected_secrets.add(SECRET)
    r = post_checkout(pg_client, host, checkout_body((rice, 1)))
    assert r.status_code == 503 and r.json()["error"]["code"] == "payments_unavailable"
    (order,) = orders_of(db_session, tenant)
    assert order.status == OrderStatus.FAILED and order.status_note == "key_rejected"
    assert SECRET not in r.text


def test_paystack_being_down_is_a_502_and_the_order_is_failed(
    pg_client, db_session, shop, paystack
):
    tenant, site, host, rice, cake = shop
    paystack.down = True
    r = post_checkout(pg_client, host, checkout_body((rice, 1)))
    assert r.status_code == 502
    err = r.json()["error"]
    assert err["details"] == {"reason": "unreachable"}
    assert err["message"] == orders.CHECKOUT_MESSAGES["payment_provider_unreachable"]
    assert "not been charged" in err["message"] and "try again" in err["message"]
    assert orders_of(db_session, tenant)[0].status == OrderStatus.FAILED


# --- limits ---------------------------------------------------------------------------------------------


def test_checkout_is_limited_per_visitor_address(pg_client, db_session, shop, monkeypatch):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(limiters.site_checkout_ip_limiter, "max_calls", 2)
    ip = fresh_ip()
    codes = [
        post_checkout(pg_client, host, checkout_body((rice, 1)), ip=ip).status_code
        for _ in range(3)
    ]
    assert codes == [201, 201, 429]
    assert (
        post_checkout(pg_client, host, checkout_body((rice, 1)), ip=fresh_ip()).status_code == 201
    )
    monkeypatch.setattr(limiters.site_checkout_ip_limiter, "max_calls", 100)


def test_checkout_is_limited_per_site(pg_client, db_session, shop, monkeypatch):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(limiters.site_checkout_site_limiter, "max_calls", 2)
    codes = [
        post_checkout(pg_client, host, checkout_body((rice, 1)), ip=fresh_ip()).status_code
        for _ in range(3)
    ]
    assert codes == [201, 201, 429]
    monkeypatch.setattr(limiters.site_checkout_site_limiter, "max_calls", 100)


def test_one_visitor_cannot_leave_unlimited_unpaid_orders_open(
    pg_client, db_session, shop, monkeypatch
):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(settings, "SITE_CHECKOUT_MAX_PENDING_PER_VISITOR", 2)
    ip = fresh_ip()
    codes = [
        post_checkout(pg_client, host, checkout_body((rice, 1)), ip=ip).status_code
        for _ in range(3)
    ]
    assert codes == [201, 201, 429]
    assert len(orders_of(db_session, tenant)) == 2


def test_one_visitors_unpaid_orders_never_lock_other_buyers_out(
    pg_client, db_session, shop, monkeypatch
):
    """The cap is per visitor: an abuser who fills their own share leaves the shop open to everyone else."""
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(settings, "SITE_CHECKOUT_MAX_PENDING_PER_VISITOR", 2)
    abuser = fresh_ip()
    for _ in range(2):
        assert (
            post_checkout(pg_client, host, checkout_body((rice, 1)), ip=abuser).status_code == 201
        )
    assert post_checkout(pg_client, host, checkout_body((rice, 1)), ip=abuser).status_code == 429
    assert (
        post_checkout(pg_client, host, checkout_body((rice, 1)), ip=fresh_ip()).status_code == 201
    )
    assert (
        post_checkout(pg_client, host, checkout_body((cake, 1)), ip=fresh_ip()).status_code == 201
    )


def test_a_visitors_old_or_settled_orders_do_not_count_against_them(
    pg_client, db_session, shop, monkeypatch
):
    from datetime import UTC, datetime, timedelta

    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(settings, "SITE_CHECKOUT_MAX_PENDING_PER_VISITOR", 1)
    ip = fresh_ip()
    assert post_checkout(pg_client, host, checkout_body((rice, 1)), ip=ip).status_code == 201
    assert post_checkout(pg_client, host, checkout_body((rice, 1)), ip=ip).status_code == 429
    (order,) = orders_of(db_session, tenant)
    order.created_at = datetime.now(UTC) - timedelta(hours=2)  # past the one-hour window
    db_session.commit()
    assert post_checkout(pg_client, host, checkout_body((rice, 1)), ip=ip).status_code == 201


# --- the secret and the buyer's data stay out of the logs and the answer --------------------------------


def test_nothing_secret_or_personal_reaches_a_response_or_a_log_line(
    pg_client, db_session, shop, paystack, caplog
):
    from loguru import logger

    tenant, site, host, rice, cake = shop
    lines: list[str] = []
    sink = logger.add(lambda m: lines.append(str(m)), level="DEBUG")
    caplog.set_level(logging.DEBUG)
    try:
        ok = post_checkout(pg_client, host, checkout_body((rice, 1)))
        paystack.rejected_secrets.add(SECRET)
        bad = post_checkout(pg_client, host, checkout_body((rice, 1)))
        paystack.rejected_secrets.clear()
        paystack.init_status = 400
        worse = post_checkout(pg_client, host, checkout_body((rice, 1)))
    finally:
        logger.remove(sink)
    everything = "\n".join([ok.text, bad.text, worse.text, caplog.text, *lines])
    assert SECRET not in everything and SECRET[8:] not in everything
    for private in (BUYER["phone"], BUYER["address"], BUYER["email"], BUYER["name"]):
        assert private not in everything


# --- the backstop: junk is bounded in the database, and a flood never closes the shop ---------------------


def _fill_pending(db, tenant, site, n, *, visitor_hash, minutes_ago=5):
    from datetime import UTC, datetime, timedelta

    from tests.site_builder.commerce_helpers import make_order

    for _ in range(n):
        make_order(
            db,
            tenant,
            site,
            visitor_hash=visitor_hash,
            created_at=datetime.now(UTC) - timedelta(minutes=minutes_ago),
        )


def test_past_the_shop_wide_backstop_only_visitors_already_holding_orders_are_refused(
    pg_client, db_session, shop, monkeypatch
):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(settings, "SITE_CHECKOUT_BACKSTOP_PENDING_PER_HOUR", 6)
    monkeypatch.setattr(settings, "SITE_CHECKOUT_BACKSTOP_VISITOR_CAP", 2)
    for i in range(
        6
    ):  # six different junk visitors, one open order each: the shop is past the backstop
        _fill_pending(db_session, tenant, site, 1, visitor_hash=f"junk{i}")
    holder = fresh_ip()
    from app.site_builder import collections

    _fill_pending(db_session, tenant, site, 2, visitor_hash=collections.ip_hash(holder))
    # a visitor already holding the lower cap is refused ...
    assert post_checkout(pg_client, host, checkout_body((rice, 1)), ip=holder).status_code == 429
    # ... but a new buyer, and one with a single open order, still get through: the shop is not closed
    assert (
        post_checkout(pg_client, host, checkout_body((rice, 1)), ip=fresh_ip()).status_code == 201
    )


def test_below_the_backstop_the_lower_visitor_cap_does_not_apply(
    pg_client, db_session, shop, monkeypatch
):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(settings, "SITE_CHECKOUT_BACKSTOP_PENDING_PER_HOUR", 1000)
    monkeypatch.setattr(settings, "SITE_CHECKOUT_BACKSTOP_VISITOR_CAP", 1)
    ip = fresh_ip()
    codes = [
        post_checkout(pg_client, host, checkout_body((rice, 1)), ip=ip).status_code
        for _ in range(3)
    ]
    assert codes == [201, 201, 201]


def test_the_caps_hold_with_redis_down(pg_client, db_session, shop, monkeypatch):
    """The limiters fail open when Redis is unreachable: the database-side count is what still bounds junk."""
    from app.utils import http_rate_limiter as limiters_mod

    tenant, site, host, rice, cake = shop
    # what Redis being down amounts to: the limiters let everything through
    monkeypatch.setattr(limiters_mod.site_checkout_ip_limiter, "max_calls", 10_000)
    monkeypatch.setattr(limiters_mod.site_checkout_site_limiter, "max_calls", 10_000)
    monkeypatch.setattr(settings, "SITE_CHECKOUT_MAX_PENDING_PER_VISITOR", 3)
    ip = fresh_ip()
    codes = [
        post_checkout(pg_client, host, checkout_body((rice, 1)), ip=ip).status_code
        for _ in range(5)
    ]
    assert codes == [201, 201, 201, 429, 429]
    assert len(orders_of(db_session, tenant)) == 3


def test_a_visitor_over_the_cap_gets_no_paystack_call(
    pg_client, db_session, shop, paystack, monkeypatch
):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(settings, "SITE_CHECKOUT_MAX_PENDING_PER_VISITOR", 1)
    ip = fresh_ip()
    post_checkout(pg_client, host, checkout_body((rice, 1)), ip=ip)
    before = len(paystack.calls_to("/transaction/initialize"))
    assert post_checkout(pg_client, host, checkout_body((rice, 1)), ip=ip).status_code == 429
    assert len(paystack.calls_to("/transaction/initialize")) == before


def test_simultaneous_checkouts_from_one_visitor_cannot_both_slip_under_the_cap(
    pg_client, db_session, shop, monkeypatch
):
    """The count and the insert run under an advisory lock on (site, visitor)."""
    tenant, site, host, rice, cake = shop
    seen: list[str] = []
    real = db_session.execute

    def spy(statement, *args, **kwargs):
        if "pg_advisory_xact_lock" in str(statement):
            seen.append(str(statement))
        return real(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", spy)
    post_checkout(pg_client, host, checkout_body((rice, 1)), ip=fresh_ip())
    assert seen, "the cap check must take the advisory lock before it counts"


# --- test keys never take a "payment" from a real buyer in production --------------------------------------


def test_test_keys_on_a_production_site_refuse_checkout(
    pg_client, db_session, shop, paystack, monkeypatch
):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    r = post_checkout(pg_client, host, checkout_body((rice, 1)))
    assert r.status_code == 409 and r.json()["error"]["code"] == "payments_test_mode"
    assert orders_of(db_session, tenant) == [] and paystack.calls == []


@pytest.mark.parametrize("environment", ["staging", "development", "test"])
def test_test_keys_still_work_outside_production(
    pg_client, db_session, shop, monkeypatch, environment
):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(settings, "ENVIRONMENT", environment)
    assert post_checkout(pg_client, host, checkout_body((rice, 1))).status_code == 201


def test_live_keys_work_in_production_and_the_order_records_the_mode(
    pg_client, db_session, shop, paystack, monkeypatch
):
    from app.db.models.site_commerce import PaymentMode
    from tests.site_builder.commerce_helpers import LIVE_SECRET, set_keys

    tenant, site, host, rice, cake = shop
    set_keys(db_session, tenant, mode=PaymentMode.LIVE, secret=LIVE_SECRET)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert post_checkout(pg_client, host, checkout_body((rice, 1))).status_code == 201
    (order,) = orders_of(db_session, tenant)
    assert order.mode == PaymentMode.LIVE


# --- GET /checkout/config: should the renderer show a cart? ----------------------------------------------


def test_config_with_keys_is_enabled_and_names_the_currency(pg_client, shop):
    tenant, site, host, rice, cake = shop
    r = get_config(pg_client, host_of(site))
    assert r.status_code == 200
    assert r.json() == {
        "enabled": True,
        "currency": "NGN",
        "mode_ok": True,
        "checkout_url": f"https://{host}/_luran/checkout",
    }
    assert r.headers["cache-control"] == "public, max-age=60"


def test_config_without_keys_is_disabled(pg_client, db_session, shop):
    tenant, site, host, rice, cake = shop
    db_session.delete(db_session.get(SitePaymentSettings, tenant.id))
    db_session.commit()
    assert get_config(pg_client, host_of(site)).json() == {
        "enabled": False,
        "currency": None,
        "mode_ok": False,
        "checkout_url": None,
    }


def test_config_with_test_keys_in_production_is_disabled(pg_client, shop, monkeypatch):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert get_config(pg_client, host_of(site)).json() == {
        "enabled": False,
        "currency": None,
        "mode_ok": False,
        "checkout_url": None,
    }


def test_config_with_live_keys_in_production_is_enabled(pg_client, db_session, shop, monkeypatch):
    from app.db.models.site_commerce import PaymentMode

    tenant, site, host, rice, cake = shop
    set_keys(db_session, tenant, mode=PaymentMode.LIVE, secret=LIVE_SECRET)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert get_config(pg_client, host_of(site)).json() == {
        "enabled": True,
        "currency": "NGN",
        "mode_ok": True,
        "checkout_url": f"https://{host}/_luran/checkout",
    }


def test_config_cannot_tell_no_keys_from_test_keys_in_production(
    pg_client, db_session, shop, monkeypatch
):
    """Nothing about the key, not even its mode, is visible from outside."""
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with_test_keys = get_config(pg_client, host_of(site)).json()
    db_session.delete(db_session.get(SitePaymentSettings, tenant.id))
    db_session.commit()
    assert get_config(pg_client, host_of(site)).json() == with_test_keys


def test_config_for_an_unknown_host_is_404(pg_client, shop):
    r = get_config(pg_client, "nobody-here.luran.site")
    assert r.status_code == 404 and r.json()["error"]["code"] == "site_not_found"


def test_config_for_a_site_that_is_not_showing_is_404(pg_client, db_session, shop):
    tenant, site, host, rice, cake = shop
    row = db_session.get(Site, UUID(site["id"]))
    row.status = SiteStatus.SUSPENDED
    db_session.commit()
    assert get_config(pg_client, host_of(site)).status_code == 404


def test_config_needs_the_renderer_key(pg_client, shop):
    tenant, site, host, rice, cake = shop
    assert pg_client.get(f"/api/v1/public/sites/{host_of(site)}/checkout/config").status_code in (
        401,
        403,
    )


def test_config_body_holds_nothing_key_shaped(pg_client, shop):
    tenant, site, host, rice, cake = shop
    body = get_config(pg_client, host_of(site)).text
    fields = get_config(pg_client, host_of(site)).json()
    assert set(fields) == {"enabled", "currency", "mode_ok", "checkout_url"}
    # the URL is the secure host and nothing else (its test domain would trip the search below)
    url = f"https://{host}/_luran/checkout"
    assert fields["checkout_url"] == url and url in body
    for fragment in (SECRET, SECRET[-4:], PUBLIC, "sk_", "pk_", "test", "live", "paystack"):
        assert fragment not in body.replace(url, "")


def test_config_is_rate_limited_per_visitor(pg_client, shop, monkeypatch):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(limiters.site_checkout_return_ip_limiter, "max_calls", 2)
    ip = fresh_ip()
    codes = [get_config(pg_client, host_of(site), ip=ip).status_code for _ in range(3)]
    monkeypatch.setattr(limiters.site_checkout_return_ip_limiter, "max_calls", 100)
    assert codes == [200, 200, 429]


# --- Idempotency-Key: a double click makes one order ---------------------------------------------------------

KEY = "cart-7f3a9c1e-0b52-4d1a-9a77-5e2f6c8d4b10"


def test_the_same_key_returns_the_same_order_and_link(pg_client, db_session, shop, paystack):
    tenant, site, host, rice, cake = shop
    ip = fresh_ip()
    first = post_checkout(
        pg_client, host, checkout_body((rice, 2)), ip=ip, **{"Idempotency-Key": KEY}
    )
    second = post_checkout(
        pg_client, host, checkout_body((rice, 2)), ip=ip, **{"Idempotency-Key": KEY}
    )
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert "idempotent-replayed" not in first.headers
    assert second.headers["idempotent-replayed"] == "true"
    assert len(orders_of(db_session, tenant)) == 1
    assert len(paystack.calls_to("/transaction/initialize")) == 1


def test_without_a_key_two_clicks_make_two_orders(pg_client, db_session, shop):
    tenant, site, host, rice, cake = shop
    ip = fresh_ip()
    post_checkout(pg_client, host, checkout_body((rice, 1)), ip=ip)
    post_checkout(pg_client, host, checkout_body((rice, 1)), ip=ip)
    assert len(orders_of(db_session, tenant)) == 2


def test_a_replay_is_not_held_back_by_the_unpaid_order_cap(
    pg_client, db_session, shop, monkeypatch
):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(settings, "SITE_CHECKOUT_MAX_PENDING_PER_VISITOR", 1)
    ip = fresh_ip()
    first = post_checkout(
        pg_client, host, checkout_body((rice, 1)), ip=ip, **{"Idempotency-Key": KEY}
    )
    again = post_checkout(
        pg_client, host, checkout_body((rice, 1)), ip=ip, **{"Idempotency-Key": KEY}
    )
    other = post_checkout(
        pg_client, host, checkout_body((rice, 1)), ip=ip, **{"Idempotency-Key": KEY + "x"}
    )
    assert (first.status_code, again.status_code, other.status_code) == (201, 201, 429)


def test_the_same_key_with_a_different_cart_is_refused(pg_client, db_session, shop):
    tenant, site, host, rice, cake = shop
    ip = fresh_ip()
    post_checkout(pg_client, host, checkout_body((rice, 1)), ip=ip, **{"Idempotency-Key": KEY})
    for body in (
        checkout_body((rice, 2)),
        checkout_body((cake, 1)),
        checkout_body((rice, 1), (cake, 1)),
    ):
        r = post_checkout(pg_client, host, body, ip=ip, **{"Idempotency-Key": KEY})
        assert r.status_code == 422 and r.json()["error"]["code"] == "idempotency_key_reused"
    assert len(orders_of(db_session, tenant)) == 1


def test_another_visitor_cannot_fetch_a_payment_link_with_the_same_key(pg_client, db_session, shop):
    tenant, site, host, rice, cake = shop
    mine = post_checkout(
        pg_client, host, checkout_body((rice, 1)), ip=fresh_ip(), **{"Idempotency-Key": KEY}
    )
    theirs = post_checkout(
        pg_client, host, checkout_body((rice, 1)), ip=fresh_ip(), **{"Idempotency-Key": KEY}
    )
    assert theirs.status_code == 201
    assert theirs.json()["reference"] != mine.json()["reference"]
    assert len(orders_of(db_session, tenant)) == 2


def test_a_key_older_than_24_hours_starts_a_new_order(pg_client, db_session, shop):
    from datetime import UTC, datetime, timedelta

    tenant, site, host, rice, cake = shop
    ip = fresh_ip()
    first = post_checkout(
        pg_client, host, checkout_body((rice, 1)), ip=ip, **{"Idempotency-Key": KEY}
    )
    (order,) = orders_of(db_session, tenant)
    order.created_at = datetime.now(UTC) - timedelta(hours=25)
    db_session.commit()
    again = post_checkout(
        pg_client, host, checkout_body((rice, 1)), ip=ip, **{"Idempotency-Key": KEY}
    )
    assert again.status_code == 201 and again.json()["reference"] != first.json()["reference"]


def test_a_key_whose_first_attempt_failed_gets_a_fresh_attempt(
    pg_client, db_session, shop, paystack
):
    tenant, site, host, rice, cake = shop
    ip = fresh_ip()
    paystack.init_status = 400
    bad = post_checkout(
        pg_client, host, checkout_body((rice, 1)), ip=ip, **{"Idempotency-Key": KEY}
    )
    assert bad.status_code == 502
    paystack.init_status = 200
    good = post_checkout(
        pg_client, host, checkout_body((rice, 1)), ip=ip, **{"Idempotency-Key": KEY}
    )
    assert good.status_code == 201 and "authorization_url" in good.json()


def test_a_retry_while_the_first_is_still_starting_is_told_to_wait(pg_client, db_session, shop):
    """The order is committed before Paystack is called: a second request in that gap has no link yet."""
    import hashlib

    tenant, site, host, rice, cake = shop
    ip = fresh_ip()
    first = post_checkout(
        pg_client, host, checkout_body((rice, 1)), ip=ip, **{"Idempotency-Key": KEY}
    )
    (order,) = orders_of(db_session, tenant)
    order.authorization_url = None  # as if Paystack had not answered yet
    db_session.commit()
    r = post_checkout(pg_client, host, checkout_body((rice, 1)), ip=ip, **{"Idempotency-Key": KEY})
    assert r.status_code == 409 and r.json()["error"]["code"] == "checkout_in_progress"
    assert r.headers["retry-after"] == "2"
    assert (
        first.status_code == 201
        and order.idempotency_hash == hashlib.sha256(KEY.encode()).hexdigest()
    )


@pytest.mark.parametrize(
    "bad", ["short", "x" * 101, "has space in it", "semi;colon;key", "émoji-key-123456"]
)
def test_a_malformed_key_is_refused(pg_client, db_session, shop, bad):
    tenant, site, host, rice, cake = shop
    try:
        r = post_checkout(pg_client, host, checkout_body((rice, 1)), **{"Idempotency-Key": bad})
    except UnicodeEncodeError:  # a non-latin-1 header cannot even be sent
        return
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_idempotency_key"
    assert orders_of(db_session, tenant) == []


def test_the_key_itself_is_never_stored(pg_client, db_session, shop):
    tenant, site, host, rice, cake = shop
    post_checkout(pg_client, host, checkout_body((rice, 1)), **{"Idempotency-Key": KEY})
    (order,) = orders_of(db_session, tenant)
    assert KEY not in str(order.idempotency_hash) and len(order.idempotency_hash) == 64


def test_a_replay_does_not_bypass_the_limiter(pg_client, shop, monkeypatch):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(limiters.site_checkout_ip_limiter, "max_calls", 2)
    ip = fresh_ip()
    codes = [
        post_checkout(
            pg_client, host, checkout_body((rice, 1)), ip=ip, **{"Idempotency-Key": KEY}
        ).status_code
        for _ in range(3)
    ]
    monkeypatch.setattr(limiters.site_checkout_ip_limiter, "max_calls", 100)
    assert codes == [201, 201, 429]


# --- plain messages: what the buyer reads for each refusal --------------------------------------------------


def _message(r):
    return r.json()["error"]["message"]


def test_every_checkout_message_is_plain_short_and_says_what_to_do():
    # the renderer's checkout part shows at most 200 characters of a message
    for code, text in orders.CHECKOUT_MESSAGES.items():
        assert len(text) <= 200, (code, len(text))
        assert text[-1] in ".!?", code
        assert "_" not in text and "error" not in text.lower(), code
    assert len(orders.offering_unavailable_message("x" * 500)) <= 200
    assert len(orders.not_purchasable_message("x" * 500)) <= 200


def test_each_cart_refusal_keeps_its_code_and_status_and_gets_its_plain_message(
    pg_client, db_session, paystack, shop
):
    tenant, site, host, rice, cake = shop

    def check(body, code, text, status=422):
        r = refused(pg_client, db_session, paystack, tenant, host, body, code, status=status)
        assert _message(r) == text

    messages = orders.CHECKOUT_MESSAGES
    check(checkout_body(), "empty_cart", messages["empty_cart"])
    bad_qty = checkout_body((rice, 1))
    bad_qty["items"][0]["qty"] = 0
    check(bad_qty, "invalid_quantity", messages["invalid_quantity"])
    gone = checkout_body((rice, 1))
    gone["items"][0]["offering_id"] = str(uuid4())
    check(gone, "unknown_offering", messages["unknown_offering"])
    wrong_currency = checkout_body((rice, 1))
    wrong_currency["items"][0]["currency"] = "USD"
    check(wrong_currency, "mixed_currency", messages["mixed_currency"])
    many = checkout_body(*[(rice, 1)] * 1)
    many["items"] = [dict(many["items"][0], offering_id=str(uuid4())) for _ in range(41)]
    check(many, "too_many_items", messages["too_many_items"])
    sold_out = make_offering(
        db_session, tenant, name="Sold out cake", availability=OfferingAvailability.OUT_OF_STOCK
    )
    check(
        checkout_body((sold_out, 1)),
        "offering_unavailable",
        "Sold out cake is not available right now.",
    )
    quote = make_offering(
        db_session, tenant, name="Custom order", price_mode=OfferingPriceMode.ON_REQUEST
    )
    check(
        checkout_body((quote, 1)), "not_purchasable", orders.not_purchasable_message("Custom order")
    )


def test_a_shop_that_cannot_take_payments_says_so_in_plain_words(
    pg_client, db_session, paystack, shop, monkeypatch
):
    tenant, site, host, rice, cake = shop
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    r = post_checkout(pg_client, host, checkout_body((rice, 1)))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "payments_test_mode")
    assert _message(r) == orders.CHECKOUT_MESSAGES["payments_test_mode"]
    db_session.delete(db_session.get(SitePaymentSettings, tenant.id))
    db_session.commit()
    r = post_checkout(pg_client, host, checkout_body((rice, 1)))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "payments_not_configured")
    assert _message(r) == orders.CHECKOUT_MESSAGES["payments_not_configured"]


def test_the_rejected_key_message_does_not_blame_the_buyer(pg_client, db_session, shop, paystack):
    tenant, site, host, rice, cake = shop
    paystack.rejected_secrets.add(SECRET)
    r = post_checkout(pg_client, host, checkout_body((rice, 1)))
    assert (r.status_code, r.json()["error"]["code"]) == (503, "payments_unavailable")
    assert _message(r) == orders.CHECKOUT_MESSAGES["payments_unavailable"]
