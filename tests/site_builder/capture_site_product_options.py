"""Captures for `docs/fe-integration-guide-site-product-options.md` (not collected by CI).

    poetry run pytest tests/site_builder/capture_site_product_options.py --no-cov -q -s

The real FastAPI app on Postgres. Faked, and said so in each capture's note: Paystack is an
`httpx.MockTransport` shaped like its documented answers, and the item photos are rows with an example
address (nothing is uploaded to Cloudinary).
"""

from uuid import uuid4

from app.db.models.offering import Offering, OfferingImage, OfferingVariant
from app.db.models.site import Site
from app.db.models.site_commerce import EmailKind
from app.db.models.user import UserRole
from app.site_builder import order_emails, orders
from tests.entitlements.helpers import make_tenant, make_user
from tests.offerings.helpers import URL, body
from tests.site_builder.capture_guide_gaps_c_common import Recorder
from tests.site_builder.commerce_helpers import (
    BUYER,
    ORDERS_URL,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    paystack,  # noqa: F401  (fixture)
    post_checkout,
    post_quote,
    set_keys,
)
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    by_host,
    host_of,
    public_api_settings,
    published_site,
    secure_host_of,
)

PAYSTACK = "Paystack is a mock. "
OWNER = {"Authorization": "Bearer <tenant admin access token>"}
RENDERER = {"X-Renderer-Key": "<renderer key>", "X-Luran-Client-Ip": "<visitor ip>"}
PHOTO = "https://res.cloudinary.com/example/image/upload/v1/luran/offerings/shirt-red.jpg"
PUBLIC = "/api/v1/public/sites/mama-tolu--secure.sites.test/checkout"


def test_captures(pg_client, db_session, paystack, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.services.offering_images.destroy_assets", lambda ids: None)
    cap = Recorder("site-product-options")
    client, db = pg_client, db_session
    tenant, _user, owner, site = published_site(client, db)
    set_keys(db, tenant)
    secure = secure_host_of(site)

    def save(name, method, path, response, **kw):
        kw.setdefault("headers", OWNER)
        return cap.save(name, method, path, response, **kw)

    item = client.post(
        URL, json=body(name="Adire shirt", price=9000, description="Hand dyed"), headers=owner
    ).json()["data"]
    cap.ref(item["id"], "<item id>")
    photo = OfferingImage(
        offering_id=item["id"],
        tenant_id=tenant.id,
        url=PHOTO,
        cloudinary_public_id="luran/offerings/shirt-red",
        position=0,
        width=1200,
        height=900,
        bytes=240_000,
    )
    db.add(photo)
    db.commit()
    cap.ref(photo.id, "<photo id>")
    base = f"{URL}/<item id>"

    save(
        "01-item-without-options",
        "GET",
        base,
        client.get(f"{URL}/{item['id']}", headers=owner),
        note="The item photo is an inserted row, not an upload.",
    )

    def put(payload, who=owner, target=None):
        return client.put(f"{URL}/{target or item['id']}/options", json=payload, headers=who)

    first = {
        "names": ["Size", "Colour"],
        "variants": [
            {"values": ["L", "Red"], "price": 9500, "stock": 2, "image_id": str(photo.id)},
            {"values": ["M", "Red"], "price": 9000, "stock": 5},
            {"values": ["S", "Red"], "price": 8500, "stock": 0},
        ],
    }
    r = put(first)
    assert r.status_code == 200, r.text
    ids = {tuple(v["values"]): v["id"] for v in r.json()["data"]["options"]["variants"]}
    large, medium, small = ids[("L", "Red")], ids[("M", "Red")], ids[("S", "Red")]
    for value, label in ((large, "<L variant id>"), (medium, "<M variant id>")):
        cap.ref(value, label)
    cap.ref(small, "<S variant id>")
    shown = {**first, "variants": [{**v} for v in first["variants"]]}
    shown["variants"][0]["image_id"] = "<photo id>"
    save("02-put-options", "PUT", f"{base}/options", r, request=shown)

    save(
        "03-patch-price-refused",
        "PATCH",
        base,
        client.patch(f"{URL}/{item['id']}", json={"price": 100}, headers=owner),
        request={"price": 100},
    )
    wrong = {
        "names": ["Size"],
        "variants": [
            {"values": ["L"], "price": 0, "stock": -1},
            {"values": ["l"], "price": 5, "image_id": str(uuid4())},
        ],
    }
    save(
        "04-put-validation",
        "PUT",
        f"{base}/options",
        put(wrong),
        request={**wrong, "variants": [wrong["variants"][0], {**wrong["variants"][1]}]},
    )
    many = {
        "names": ["Size"],
        "variants": [{"values": [str(n)], "price": 100} for n in range(61)],
    }
    save(
        "05-put-too-many",
        "PUT",
        f"{base}/options",
        put(many),
        note="The request held 61 combinations.",
    )

    filler = Offering(
        tenant_id=tenant.id,
        seq=9000,
        kind="product",
        name="Filler",
        price_mode="from",
        price=1,
        availability="in_stock",
        option_names=["N"],
    )
    db.add(filler)
    db.flush()
    db.add_all(
        OfferingVariant(
            tenant_id=tenant.id,
            offering_id=filler.id,
            value1=str(n),
            price=1,
            position=n,
        )
        for n in range(998)
    )
    db.commit()
    save(
        "06-put-tenant-limit",
        "PUT",
        f"{base}/options",
        put(first),
        note="Another item held 998 combinations (inserted rows) and the request sent 3.",
    )
    db.delete(filler)
    db.commit()

    stranger = make_user(db, make_tenant(db, "professional"))[1]
    agent = make_user(db, tenant, role=UserRole.SUPPORT_AGENT)[1]
    save("07-put-another-tenant", "PUT", f"{base}/options", put(first, stranger))
    save("08-put-agent-role", "PUT", f"{base}/options", put(first, agent))
    save("09-put-no-token", "PUT", f"{base}/options", put(first, {}), headers={})

    csv = "name,price,description\nAdire shirt,100,Hand dyed adire\n"
    request = {"format": "csv", "content": csv, "mode": "upsert"}
    save(
        "10-import-preview",
        "POST",
        f"{URL}/import/preview",
        client.post(f"{URL}/import/preview", json=request, headers=owner),
        request=request,
    )
    save(
        "11-import-apply",
        "POST",
        f"{URL}/import",
        client.post(f"{URL}/import", json=request, headers=owner),
        request=request,
    )

    host = host_of(site)
    path = "/api/v1/public/sites/by-host?host=mama-tolu.sites.test"

    def bound(name, note, **headers):
        r = by_host(client, host, **headers)
        save(
            name,
            "GET",
            path,
            r,
            body={"bound": {"offerings": r.json()["bound"]["offerings"]}},
            headers={"X-Renderer-Key": "<renderer key>", **headers},
            note=note + " Only `bound.offerings` of the answer is kept.",
        )

    bound("12-bound-with-header", "", **{"X-Renderer-Features": "options"})
    bound("13-bound-without-header", "A renderer from before options.")

    # a second photo, for the gallery: every photo of the item, the cover first
    back = OfferingImage(
        offering_id=item["id"],
        tenant_id=tenant.id,
        url=PHOTO.replace("shirt-red", "shirt-back"),
        cloudinary_public_id="luran/offerings/shirt-back",
        position=1,
        width=1200,
        height=900,
        bytes=180_000,
    )
    db.add(back)
    db.commit()
    bound(
        "31-bound-with-gallery",
        "The second photo is an inserted row.",
        **{"X-Renderer-Features": "options, gallery"},
    )
    db.delete(back)
    db.commit()

    def cart(*lines, **extra):
        return {
            "items": [{"offering_id": i, "qty": q} for i, q in lines],
            "buyer": BUYER,
            **extra,
        }

    def buy(name, payload, note="", route="", post=post_checkout):
        r = post(client, secure, payload)
        shown = {**payload, "buyer": "<buyer: name, phone, email, address, note>"}
        save(name, "POST", PUBLIC + route, r, request=shown, headers=RENDERER, note=note or None)
        return r

    buy("14-quote", cart((large, 2), (medium, 1)), route="/quote", post=post_quote)
    first_order = buy("15-checkout", cart((large, 2)), PAYSTACK).json()["reference"]
    second_order = buy("16-checkout-second-buyer", cart((large, 1)), PAYSTACK).json()["reference"]
    buy("17-checkout-item-id", cart((item["id"], 1)))
    buy("18-checkout-out-of-stock", cart((large, 3)))
    buy("19-checkout-sold-out", cart((small, 1)))
    buy("20-checkout-unknown-id", cart((str(uuid4()), 1)))
    buy(
        "21-checkout-price-changed",
        cart((medium, 1), expected_total_minor=1, expected_currency="NGN"),
    )

    def pay(reference, amount):
        paystack.set_paid(reference, amount)
        return orders.verify_order(db, orders.get_by_reference(db, reference))

    pay(first_order, 1_900_000)
    late = pay(second_order, 950_000)
    assert late.oversold
    cap.ref(late.id, "<order id>")
    cap.ref(site["id"], "<site id>")
    detail = client.get(f"{ORDERS_URL}/{late.id}", headers=owner)
    body_ = detail.json()
    body_["data"]["buyer"] = "<buyer: name, phone, email, address, note>"
    save(
        "22-order-oversold",
        "GET",
        f"{ORDERS_URL}/<order id>",
        detail,
        body=body_,
        note=PAYSTACK + "The second buyer of the last two paid after the first.",
    )
    export = client.get(f"{ORDERS_URL}/export.csv", headers=owner)
    save(
        "23-orders-csv",
        "GET",
        f"{ORDERS_URL}/export.csv",
        export,
        body=export.text.replace(BUYER["phone"], "<phone>")
        .replace(BUYER["email"], "<email>")
        .splitlines(),
        note="One string per line of the file.",
    )
    mail = order_emails.compose(EmailKind.PAID_OWNER, late, db.get(Site, late.site_id), None)
    save(
        "24-owner-email-text",
        "-",
        "(the owner's paid-order email)",
        None,
        status=0,
        body=mail.text.splitlines(),
        headers={},
        note="Composed by the app, not sent. Not an HTTP response.",
    )

    save(
        "25-get-options-after-payment",
        "GET",
        base,
        client.get(f"{URL}/{item['id']}", headers=owner),
        note="The L count is 0; it stopped at zero.",
    )
    forgot = {
        "names": ["Size", "Colour"],
        "variants": [{"values": ["Large", "Red"], "price": 9900}],
    }
    save("29-put-rename-without-id", "PUT", f"{base}/options", put(forgot), request=forgot,
         note="A rename sent without the row's id is a new row, and must say its stock.")  # fmt: skip
    twice = {"id": large, "values": ["L", "Red"], "price": 9900}
    wrong_ids = {
        "names": ["Size", "Colour"],
        "variants": [
            twice,
            {**twice, "values": ["M", "Red"]},
            {"id": str(uuid4()), "values": ["S", "Red"], "price": 9900},
        ],
    }
    save("30-put-wrong-ids", "PUT", f"{base}/options", put(wrong_ids), request=wrong_ids)
    keep = {
        "names": ["Size", "Colour"],
        "variants": [
            {"id": large, "values": ["Large", "Red"], "price": 9900},
            {"values": ["XL", "Red"], "price": 9900, "stock": 4},
        ],
    }
    save("26-put-edit", "PUT", f"{base}/options", put(keep), request=keep,
         note="L is renamed and keeps its id, stock and photo; M and S are gone; XL is new.")  # fmt: skip
    buy("27-checkout-removed-variant", cart((medium, 1)))
    remove = {"names": [], "variants": [], "price_mode": "fixed", "price": 9000}
    save("28-put-remove-options", "PUT", f"{base}/options", put(remove), request=remove)
