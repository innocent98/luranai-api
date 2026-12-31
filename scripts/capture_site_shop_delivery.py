"""Capture REAL responses of delivery, pickup and discount codes against the app RUNNING on localhost.

Writes docs/fe-integration-captures/site-shop-delivery/. The delivery and discount sections of
docs/fe-integration-guide-site-payments.md are copied from these files; re-run to re-derive.

    DATABASE_URL=<empty, migrated, LOCAL database> REDIS_URL=<spare local db> \
        python scripts/capture_site_shop_delivery.py

It reuses the setup, the in-process API and the writer of `capture_site_secure_checkout.py` (same
fakes: Paystack is an `httpx.MockTransport`, so no request leaves the machine; no renderer is called;
ids, references and tokens are replaced by numbered placeholders).

Where a state cannot be reached by waiting or by an API call, the local database is changed directly
and the capture's `note` says so (an order's age is moved back 25 hours).
"""

import itertools
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Importing it checks the database is local, fixes the settings and installs the fakes.
from scripts import capture_site_secure_checkout as base  # noqa: E402

from app.core.config import settings  # noqa: E402

base.OUT = OUT = ROOT / "docs" / "fe-integration-captures" / "site-shop-delivery"
P, S, BASE, BUYER = base.P, base.S, base.BASE, base.BUYER
rec, call, paystack = base.rec, base.call, base.paystack
SHOP = "/api/v1/site-payments/shop-settings"
CODES = "/api/v1/site-payments/discount-codes"
ORDERS = "/api/v1/site-orders"
ENDS = "2027-12-31T23:59:59Z"
NO_ADDRESS = {k: v for k, v in BUYER.items() if k != "address"}

_ips = itertools.count(1)


def visitor() -> str:
    n = next(_ips)
    return f"198.51.{100 + n // 250}.{n % 250 + 1}"


def get(path, token):
    return call("GET", path, token=token)[0].json()


def put_shop(token, zones, pickup, currency="NGN"):
    body = {"delivery_zones": zones, "pickup_enabled": pickup, "currency": currency}
    r, _ = call("PUT", SHOP, token=token, body=body)
    assert r.status_code == 200, r.text
    return r.json()["data"]["delivery_zones"]


def make_code(token, code, kind="percent", value=10, max_uses=100, ends_at=ENDS):
    body = {"code": code, "kind": kind, "value": value, "ends_at": ends_at, "max_uses": max_uses}
    body["currency"] = "NGN"
    r, _ = call("POST", CODES, token=token, body=body)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def set_currency(token, currency: str) -> None:
    r, _ = call("PATCH", "/api/v1/offerings/settings", token=token, body={"currency": currency})
    assert r.status_code == 200, r.text


def age_order(reference: str) -> None:
    """Stand in for the wait: the order was made 25 hours ago."""
    from app.db.models.site_commerce import SiteOrder
    from app.db.session import SessionLocal

    with SessionLocal() as s:
        row = s.query(SiteOrder).filter(SiteOrder.reference == reference).one()
        row.created_at = datetime.now(UTC) - timedelta(hours=25)
        s.commit()


def support_agent(tenant_id) -> str:
    from app.db.models.user import UserRole
    from app.db.session import SessionLocal
    from app.schemas.user import UserCreate
    from app.services.auth_service import AuthService

    email = f"agent-{uuid.uuid4().hex[:6]}@example.com"
    with SessionLocal() as s:
        AuthService(s).create_user(
            UserCreate(
                email=email,
                full_name="Support Agent",
                role=UserRole.SUPPORT_AGENT,
                password=base.PASSWORD,
                tenant_id=tenant_id,
            )
        )
        s.commit()
    login = base.http.post("/api/v1/auth/login", json={"email": email, "password": base.PASSWORD})
    login.raise_for_status()
    return login.json()["access_token"]


def to_free_plan(tenant_id) -> None:
    from app.db.models.tenant import Tenant
    from app.db.session import SessionLocal
    from app.services.subscription_service import SubscriptionService

    with SessionLocal() as s:
        SubscriptionService(s)._update_capabilities_for_tier(tenant_id, "free")
        s.get(Tenant, tenant_id).subscription_tier = "free"
        s.commit()


# --- the owner ----------------------------------------------------------------------------------------


def settings_scenarios(tenant, token) -> list[dict]:
    """GET/PUT shop-settings and its refusals. Returns the two saved zones."""
    rec(
        "05-shop-settings-put-new-zones",
        "PUT",
        SHOP,
        token=token,
        expect=200,
        body={
            "delivery_zones": [
                {"name": "Island", "fee_minor": 250000},
                {"name": "Mainland", "fee_minor": 150000},
            ],
            "pickup_enabled": True,
            "currency": "NGN",
        },
    )
    zones = get(SHOP, token)["data"]["delivery_zones"]
    island, mainland = zones
    rec("06-shop-settings-get", "GET", SHOP, token=token, expect=200)
    rec(
        "07-shop-settings-put-edit-keep-remove-add",
        "PUT",
        SHOP,
        token=token,
        expect=200,
        body={
            "delivery_zones": [
                {**island, "name": "Lagos Island", "fee_minor": 300000},
                {"name": "Ikorodu", "fee_minor": 0},
            ],
            "pickup_enabled": True,
            "currency": "NGN",
        },
        note="Island kept by id and changed, Mainland left out (removed), Ikorodu sent without id.",
    )
    # back to the two zones the rest of the run uses (Mainland is new again, so it has a new id)
    zones = put_shop(token, [island, {"name": "Mainland", "fee_minor": 150000}], True)
    island, mainland = zones

    def refuse(name, body, status=422, **kw):
        rec(name, "PUT", SHOP, token=token, body=body, expect=status, **kw)

    ok = {"delivery_zones": zones, "pickup_enabled": True, "currency": "NGN"}
    refuse(
        "08-shop-settings-put-duplicate-name-422",
        {**ok, "delivery_zones": [island, {"name": "island", "fee_minor": 1}]},
    )
    refuse(
        "09-shop-settings-put-blank-name-422",
        {**ok, "delivery_zones": [{"name": "   ", "fee_minor": 1}]},
    )
    refuse(
        "10-shop-settings-put-negative-fee-422",
        {**ok, "delivery_zones": [{"name": "Island", "fee_minor": -1}]},
    )
    refuse(
        "11-shop-settings-put-decimal-fee-422",
        {**ok, "delivery_zones": [{"name": "Island", "fee_minor": 2500.5}]},
    )
    refuse("12-shop-settings-put-no-pickup-field-422", {"delivery_zones": zones, "currency": "NGN"})
    refuse(
        "12a-shop-settings-put-no-currency-422",
        {"delivery_zones": zones, "pickup_enabled": True},
    )
    refuse(
        "13-shop-settings-put-unknown-zone-id-422",
        {**ok, "delivery_zones": [{"id": str(uuid.uuid4()), "name": "Gone", "fee_minor": 1}]},
    )
    refuse(
        "14-shop-settings-put-21-zones-422",
        {**ok, "delivery_zones": [{"name": f"Zone {n}", "fee_minor": 1} for n in range(21)]},
    )
    settings.SITE_BUILDER_ENABLED = False
    refuse("16-shop-settings-put-builder-off-503", ok, status=503)
    settings.SITE_BUILDER_ENABLED = True
    rec(
        "17-shop-settings-support-agent-403",
        "GET",
        SHOP,
        token=support_agent(tenant),
        expect=403,
    )
    rec("18-shop-settings-no-token", "GET", SHOP)

    free, free_token = base.make_tenant("free")
    to_free_plan(free)
    base.flush_limits()
    rec(
        "15-shop-settings-put-plan-cannot-publish-403",
        "PUT",
        SHOP,
        token=free_token,
        body={"delivery_zones": [], "pickup_enabled": True, "currency": "NGN"},
        expect=403,
    )
    rec("15a-shop-settings-get-on-that-plan-200", "GET", SHOP, token=free_token, expect=200)
    rec(
        "19-discount-code-create-plan-cannot-publish-403",
        "POST",
        CODES,
        token=free_token,
        body={
            "code": "SAVE10",
            "kind": "percent",
            "value": 10,
            "ends_at": ENDS,
            "max_uses": 5,
            "currency": "NGN",
        },
        expect=403,
    )
    return zones


def code_scenarios(token, token_b) -> None:
    rec("20-discount-codes-empty", "GET", CODES, token=token, expect=200)
    base_body = {
        "kind": "percent",
        "value": 10,
        "ends_at": ENDS,
        "max_uses": 100,
        "currency": "NGN",
    }
    rec(
        "21-discount-code-create-percent-201",
        "POST",
        CODES,
        token=token,
        body={"code": "save10", **base_body},
        expect=201,
        note="Sent in lower case: stored and returned in upper case.",
    )
    fixed = rec(
        "22-discount-code-create-fixed-201",
        "POST",
        CODES,
        token=token,
        body={**base_body, "code": "NAIRA1000", "kind": "fixed", "value": 100000},
        expect=201,
    ).json()["data"]

    def refuse(name, body, status=422, **kw):
        rec(name, "POST", CODES, token=token, body=body, expect=status, **kw)

    good = {"code": "OTHER", **base_body}
    refuse("23-discount-code-duplicate-409", {**good, "code": "Save10"}, status=409)
    refuse("24-discount-code-bad-characters-422", {**good, "code": "10% off"})
    refuse("25-discount-code-percent-91-422", {**good, "value": 91})
    refuse("26-discount-code-fixed-zero-422", {**good, "kind": "fixed", "value": 0})
    refuse("27-discount-code-max-uses-zero-422", {**good, "max_uses": 0})
    refuse("28-discount-code-year-1999-422", {**good, "ends_at": "1999-01-01T00:00:00Z"})
    refuse("29-discount-code-no-time-zone-422", {**good, "ends_at": "2027-12-31T23:59:59"})
    refuse("30-discount-code-decimal-value-422", {**good, "value": 10.5})
    refuse(
        "39-discount-code-create-already-ended-201",
        {**good, "code": "LASTYEAR", "ends_at": "2026-01-01T00:00:00Z"},
        status=201,
        note="A past end date is accepted: the code is saved and no buyer can use it.",
    )
    rec("31-discount-codes-list", "GET", CODES, token=token, expect=200)

    one = f"{CODES}/{fixed['id']}"
    rec(
        "32-discount-code-patch-switch-off",
        "PATCH",
        one,
        token=token,
        body={"active": False},
        expect=200,
    )
    rec(
        "33-discount-code-patch-end-date-and-max-uses",
        "PATCH",
        one,
        token=token,
        body={"active": True, "ends_at": "2027-06-30T23:00:00+01:00", "max_uses": 50},
        expect=200,
    )
    rec(
        "34-discount-code-patch-value-422",
        "PATCH",
        one,
        token=token,
        body={"value": 5},
        expect=422,
    )
    rec(
        "35-discount-code-patch-null-422",
        "PATCH",
        one,
        token=token,
        body={"active": None},
        expect=422,
    )
    rec(
        "36-discount-code-patch-unknown-404",
        "PATCH",
        f"{CODES}/{uuid.uuid4()}",
        token=token,
        body={"active": False},
        expect=404,
    )
    rec(
        "37-discount-code-patch-another-shops-404",
        "PATCH",
        one,
        token=token_b,
        body={"active": False},
        expect=404,
    )
    for n in range(100):
        make_code(token_b, f"BULK-{n:03d}")
    rec(
        "38-discount-code-101st-409",
        "POST",
        CODES,
        token=token_b,
        body={"code": "ONE-MORE", **base_body},
        expect=409,
        note="The shop already has 100 codes.",
    )


# --- the buyer ----------------------------------------------------------------------------------------


class Shop:
    def __init__(self, slug: str, rice: str, catering: str, zones: list[dict]):
        self.public = f"{slug}.{BASE}"
        self.secure = f"{slug}--secure.{BASE}"
        self.quote = f"{P}/{self.secure}/checkout/quote"
        self.checkout = f"{P}/{self.secure}/checkout"
        self.rice, self.catering = rice, catering
        self.island, self.mainland = (z["id"] for z in zones)

    def items(self, qty=2, offering=None):
        return {"items": [{"offering_id": offering or self.rice, "qty": qty}]}

    def cart(self, buyer=BUYER, **extra):
        return {**self.items(), "buyer": buyer, **extra}

    def back(self, reference):
        return f"{P}/{self.secure}/checkout/return?reference={reference}"

    def buy(self, ip=None, extra=None, **body) -> str:
        r, _ = call("POST", self.checkout, body=self.cart(**body), ip=ip or visitor(), extra=extra)
        assert r.status_code == 201, r.text
        return r.json()["reference"]


def quote_scenarios(shop: Shop) -> None:
    def quote(name, body, status=200, **kw):
        return rec(name, "POST", shop.quote, body=body, ip=visitor(), expect=status, **kw)

    cart = shop.items()
    quote("40-quote-nothing-chosen", cart)
    r = quote(
        "41-quote-zone-and-percent-code",
        {**cart, "delivery": shop.island, "discount_code": "save10"},
    )
    assert r.json()["total_minor"] == 700000, r.text
    quote(
        "42-quote-pickup-and-fixed-code",
        {**cart, "delivery": "pickup", "discount_code": "NAIRA1000"},
    )
    quote(
        "43-quote-unknown-code",
        {**cart, "delivery": shop.mainland, "discount_code": "NOPE"},
    )
    quote(
        "44-quote-ended-code",
        {**cart, "delivery": shop.mainland, "discount_code": "LASTYEAR"},
    )
    quote("45-quote-unknown-delivery", {**cart, "delivery": "no-such-zone"})
    r = quote(
        "46-quote-total-zero",
        {**cart, "delivery": "pickup", "discount_code": "FREEMEAL"},
        note="A fixed code bigger than the cart, collected: nothing to pay. Checkout refuses it.",
    )
    assert r.json()["total_minor"] == 0, r.text
    quote("47-quote-unknown-offering-422", shop.items(offering=str(uuid.uuid4())), status=422)
    quote(
        "48-quote-over-the-order-ceiling-422",
        {**shop.items(qty=50, offering=shop.catering), "delivery": shop.island},
        status=422,
        note="The items are exactly the ceiling; the delivery fee takes the total over it.",
    )
    rec(
        "49-quote-on-the-public-host-404",
        "POST",
        f"{P}/{shop.public}/checkout/quote",
        body=cart,
        ip=visitor(),
        expect=404,
    )
    base.flush_limits()
    ip = visitor()
    for _ in range(30):
        assert call("POST", shop.quote, body=cart, ip=ip)[0].status_code == 200
    rec(
        "50-quote-rate-limited-429",
        "POST",
        shop.quote,
        body=cart,
        ip=ip,
        expect=429,
        note="The 31st quote in a minute from one visitor.",
    )


def checkout_scenarios(shop: Shop, token) -> str:
    """The new refusals, the 201s and idempotency. Returns the reference of the discounted order."""
    base.flush_limits()

    def post(name, status, ip=None, buyer=BUYER, **extra):
        return rec(
            name,
            "POST",
            shop.checkout,
            body=shop.cart(buyer, **extra),
            ip=ip or visitor(),
            expect=status,
        )

    zone = {"delivery": shop.island}
    post(
        "60-checkout-no-email-422",
        422,
        buyer={k: v for k, v in BUYER.items() if k != "email"},
        **zone,
    )
    post("61-checkout-delivery-required-422", 422)
    post("62-checkout-unknown-delivery-422", 422, delivery="no-such-zone")
    post("63-checkout-zone-without-address-422", 422, buyer=NO_ADDRESS, **zone)
    post("64-checkout-pickup-without-address-201", 201, buyer=NO_ADDRESS, delivery="pickup")
    post("65-checkout-unknown-code-422", 422, **zone, discount_code="NOPE")
    post("66-checkout-ended-code-422", 422, **zone, discount_code="LASTYEAR")
    post(
        "67-checkout-total-without-delivery-409",
        409,
        **zone,
        expected_total_minor=500000,
        expected_currency="NGN",
    )
    reference = post(
        "68-checkout-zone-and-code-201",
        201,
        **zone,
        discount_code="save10",
        expected_total_minor=700000,
        expected_currency="NGN",
    ).json()["reference"]
    base.callback("68a-amount-sent-to-paystack")
    post("69-checkout-total-too-small-422", 422, delivery="pickup", discount_code="FREEMEAL")

    ip, key = visitor(), {"Idempotency-Key": str(uuid.uuid4())}
    seen = {**zone, "discount_code": "SAVE10", "expected_total_minor": 700000}

    def again(name, status, **body):
        rec(
            name,
            "POST",
            shop.checkout,
            body=shop.cart(**body),
            ip=ip,
            extra=key,
            expect=status,
        )

    again("70-idempotent-first-201", 201, **seen)
    again("71-idempotent-replay-201", 201, **seen)
    again(
        "72-idempotent-another-delivery-422",
        422,
        delivery=shop.mainland,
        discount_code="SAVE10",
    )
    again("73-idempotent-code-removed-422", 422, **zone)
    base.flush_limits()
    again("74-idempotent-another-shown-total-422", 422, **{**seen, "expected_total_minor": 1})
    return reference


def view_scenarios(shop: Shop, token, reference: str, plain: str) -> None:
    rec("80-return-pending", "GET", shop.back(reference), ip=visitor(), expect=200)
    paystack.set_paid(reference, 700000)
    rec("81-return-paid", "GET", shop.back(reference), ip=visitor(), expect=200)
    rec(
        "82-discount-codes-after-a-paid-order",
        "GET",
        CODES,
        token=token,
        expect=200,
        trim=lambda b: {"data": [c for c in b["data"] if c["code"] == "SAVE10"]},
        note="Cut to SAVE10. Its unpaid orders are not in used_count.",
    )
    rec("83-return-no-delivery-no-code", "GET", shop.back(plain), ip=visitor(), expect=200)

    listed = get(f"{ORDERS}?limit=100", token)["data"]
    wanted = {reference: None, plain: None}
    for row in listed:
        if row["reference"] in wanted:
            wanted[row["reference"]] = row
    rec(
        "90-orders-list",
        "GET",
        f"{ORDERS}?limit=100",
        token=token,
        expect=200,
        trim=lambda b: {
            "data": [r for r in b["data"] if r["reference"] in wanted],
            "next_cursor": b["next_cursor"],
        },
        note="Cut to two orders: one with a zone and a code, one from before the shop had either.",
    )
    rec("91-orders-get", "GET", f"{ORDERS}/{wanted[reference]['id']}", token=token, expect=200)
    rec(
        "92-orders-export-csv",
        "GET",
        f"{ORDERS}/export.csv",
        token=token,
        expect=200,
        # as lines, so the writer's placeholder patterns see the start of each reference
        trim=lambda body: [
            line
            for line in body.splitlines()
            if line.startswith(("reference,", f"{reference},", f"{plain},"))
        ],
        note="The CSV body, one list entry per line, cut to the header and the two orders above.",
    )


def hold_scenarios(shop: Shop, token) -> None:
    """A use limit while orders are unpaid, declined or late."""
    base.flush_limits()
    make_code(token, "ONCE", max_uses=1)
    with_once = {"delivery": "pickup", "discount_code": "ONCE"}
    first = visitor()
    shop.buy(ip=first, **with_once)
    rec(
        "100-quote-the-only-use-is-held-by-an-unpaid-order",
        "POST",
        shop.quote,
        body={**shop.items(), **with_once},
        ip=visitor(),
        expect=200,
        note="Another visitor has an unpaid order with ONCE (max_uses 1, used_count 0).",
    )
    rec(
        "101-checkout-the-only-use-is-held-422",
        "POST",
        shop.checkout,
        body=shop.cart(**with_once),
        ip=visitor(),
        expect=422,
    )
    rec(
        "102-checkout-by-the-buyer-who-holds-it-422",
        "POST",
        shop.checkout,
        body=shop.cart(**with_once),
        ip=first,
        expect=422,
        note="The same visitor, without the first order's Idempotency-Key.",
    )

    make_code(token, "FIVE", max_uses=5)
    with_five = {"delivery": "pickup", "discount_code": "FIVE"}
    ip = visitor()
    for _ in range(2):
        shop.buy(ip=ip, **with_five)
    rec(
        "103-checkout-third-unpaid-order-with-one-code-422",
        "POST",
        shop.checkout,
        body=shop.cart(**with_five),
        ip=ip,
        expect=422,
        note="max_uses 5, two unpaid orders of this visitor: a third reads as a bad code. "
        "Three uses are still free for other visitors.",
    )

    base.flush_limits()
    make_code(token, "DECLINE", max_uses=1)
    with_decline = {"delivery": "pickup", "discount_code": "DECLINE"}
    ip, key = visitor(), {"Idempotency-Key": str(uuid.uuid4())}
    reference = shop.buy(ip=ip, extra=key, **with_decline)
    paystack.set_paid(reference, 450000, status="failed")
    rec(
        "110-return-declined",
        "GET",
        shop.back(reference),
        ip=ip,
        expect=200,
        note="The fake Paystack's verify answers `failed`.",
    )
    rec(
        "111-checkout-again-after-a-decline-422",
        "POST",
        shop.checkout,
        body=shop.cart(**with_decline),
        ip=ip,
        extra=key,
        expect=422,
        note="Same visitor, same Idempotency-Key, a one-use code: the declined order still holds it.",
    )

    base.flush_limits()
    make_code(token, "LATE", max_uses=1)
    with_late = {"delivery": "pickup", "discount_code": "LATE"}
    old = shop.buy(**with_late)
    age_order(old)
    new = shop.buy(**with_late)
    for reference in (new, old):
        paystack.set_paid(reference, 450000)
        r, _ = call("GET", shop.back(reference), ip=visitor())
        assert r.json()["order"]["status"] == "paid", r.text
    rec(
        "120-discount-code-used-more-than-its-maximum",
        "GET",
        CODES,
        token=token,
        expect=200,
        trim=lambda b: {"data": [c for c in b["data"] if c["code"] == "LATE"]},
        note="One order was made, then 25 hours passed (its age was moved back in the local "
        "database), a second buyer took the use, and both paid. Cut to LATE.",
    )


def currency_scenarios(shop: Shop, token) -> None:
    """The owner changes the catalogue's currency under saved zones and codes."""
    base.flush_limits()
    cart = shop.items()

    def quote(name, body, **kw):
        return rec(name, "POST", shop.quote, body=body, ip=visitor(), expect=200, **kw)

    def post(name, status, **extra):
        rec(
            name,
            "POST",
            shop.checkout,
            body=shop.cart(**extra),
            ip=visitor(),
            expect=status,
        )

    set_currency(token, "USD")
    rec(
        "130-shop-settings-after-a-currency-change",
        "GET",
        SHOP,
        token=token,
        expect=200,
        note="The catalogue's currency was changed from NGN to USD (PATCH /api/v1/offerings/settings).",
    )
    rec(
        "131-discount-codes-after-a-currency-change",
        "GET",
        CODES,
        token=token,
        expect=200,
        trim=lambda b: {"data": [c for c in b["data"] if c["code"] in ("SAVE10", "NAIRA1000")]},
        note="Cut to one percentage code and one fixed code.",
    )
    quote("132-quote-zones-in-the-old-currency-pickup-on", cart)
    quote(
        "133-quote-fixed-code-in-the-old-currency",
        {**cart, "delivery": "pickup", "discount_code": "NAIRA1000"},
    )
    quote(
        "134-quote-percent-code-still-works",
        {**cart, "delivery": "pickup", "discount_code": "SAVE10"},
    )
    post("135-checkout-old-zone-422", 422, delivery=shop.island)

    set_currency(token, "NGN")
    zones = get(SHOP, token)["data"]["delivery_zones"]
    put_shop(token, zones, False)
    base.flush_limits()
    rec(
        "69a-checkout-pickup-when-off-422",
        "POST",
        shop.checkout,
        body=shop.cart(delivery="pickup"),
        ip=visitor(),
        expect=422,
    )
    set_currency(token, "USD")
    r = quote("136-quote-delivery-unavailable", cart, note="Pickup was off before the change.")
    assert r.json()["delivery_unavailable"] is True, r.text
    post("137-checkout-delivery-unavailable-409", 409)
    rec(
        "137a-config-while-delivery-is-unavailable",
        "GET",
        f"{P}/{shop.public}/checkout/config",
        ip=visitor(),
        expect=200,
        note="Every checkout answers 409 at this moment.",
    )
    rec(
        "138-shop-settings-put-from-a-stale-page-409",
        "PUT",
        SHOP,
        token=token,
        body={"delivery_zones": zones, "pickup_enabled": True, "currency": "NGN"},
        expect=409,
        note="The page was loaded before the change: the owner only switched pickup on and saved.",
    )
    rec(
        "138a-discount-code-create-from-a-stale-page-409",
        "POST",
        CODES,
        token=token,
        body={
            "code": "STALE",
            "kind": "fixed",
            "value": 100000,
            "ends_at": ENDS,
            "max_uses": 5,
            "currency": "NGN",
        },
        expect=409,
    )
    rec(
        "139-shop-settings-put-after-reload-with-unchanged-numbers",
        "PUT",
        SHOP,
        token=token,
        body={"delivery_zones": zones, "pickup_enabled": True, "currency": "usd"},
        expect=200,
        note="A reloaded page that sends the old numbers as they are: the zones are now USD.",
    )
    quote(
        "139a-quote-after-that-save",
        {**cart, "delivery": shop.island},
        note="The 2,500 naira fee is now charged as 2,500 dollars.",
    )
    set_currency(token, "NGN")


def main() -> None:
    server = base.uvicorn.Server(
        base.uvicorn.Config(base.app, host="127.0.0.1", port=base.PORT, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.1)
        assert server.started and thread.is_alive(), "the API did not start (is the port free?)"
        for old in OUT.glob("*.json"):
            old.unlink()
        base.seed_plans()
        tenant, token = base.make_tenant("a")
        _, token_b = base.make_tenant("b")
        site = base.publish(tenant, token, "Mama Nkechi Kitchen")
        rice = base.offering(tenant, "Jollof rice (family pack)", 2500)
        catering = base.offering(tenant, "Event catering", 2_000_000)
        slug = site["slug"]
        secure = f"{P}/{slug}--secure.{BASE}"

        # before the shop has keys, zones, pickup or codes
        rec("01-shop-settings-get-empty", "GET", SHOP, token=token, expect=200)
        rec(
            "02-quote-shop-without-delivery-or-keys",
            "POST",
            f"{secure}/checkout/quote",
            body={"items": [{"offering_id": rice, "qty": 2}], "delivery": "pickup"},
            ip=visitor(),
            expect=200,
            note="No Paystack keys saved, no zones, no pickup.",
        )
        base.keys(token)
        plain = rec(
            "03-checkout-without-delivery-settings-201",
            "POST",
            f"{secure}/checkout",
            body={
                "items": [{"offering_id": rice, "qty": 2}],
                "buyer": NO_ADDRESS,
                "delivery": "pickup",
            },
            ip=visitor(),
            expect=201,
            note="The shop has no zones and no pickup: `delivery` is ignored, no address needed.",
        ).json()["reference"]
        rec(
            "04-checkout-buyer-empty-422",
            "POST",
            f"{secure}/checkout",
            body={"items": [{"offering_id": rice, "qty": 2}], "buyer": {}},
            ip=visitor(),
            expect=422,
        )

        zones = settings_scenarios(tenant, token)
        code_scenarios(token, token_b)
        make_code(token, "FREEMEAL", kind="fixed", value=1_000_000)
        shop = Shop(slug, rice, catering, zones)
        quote_scenarios(shop)
        reference = checkout_scenarios(shop, token)
        view_scenarios(shop, token, reference, plain)
        hold_scenarios(shop, token)
        currency_scenarios(shop, token)
    finally:
        server.should_exit = True
        thread.join(timeout=15)


if __name__ == "__main__":
    main()
