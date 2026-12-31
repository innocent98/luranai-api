"""Writes the real response bodies the FE integration guide quotes for the naming, checkout-message and
delivery-address changes (not collected by CI: the name does not start with `test_`). Run it explicitly
against a scratch Postgres:

    poetry run pytest tests/site_builder/capture_site_naming_checkout.py --no-cov -q

It drives the real FastAPI app (routing, auth, validation, the Postgres schema) end to end over the
TestClient. Only Paystack's own HTTP API is replaced (`httpx.MockTransport`), so Paystack's answers are NOT
live captures; the engine is a holding stand-in (no model call). Every value is a throwaway placeholder.
Captures land in `docs/fe-integration-captures/site-naming-checkout/`.
"""

import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.api.v1.endpoints import site_chat as router_module
from app.core.config import settings
from app.db.models.offering import OfferingAvailability, OfferingPriceMode
from app.site_builder import orders
from app.site_builder.chat import events
from app.site_builder.chat.events import MemoryEventStore
from app.site_builder.chat.runner import set_runner
from tests.site_builder.commerce_helpers import (
    SECRET,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    checkout_body,
    fresh_ip,
    make_offering,
    paystack,  # noqa: F401  (fixture)
    post_checkout,
    set_keys,
)
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    public_api_settings,
    published_site,
    secure_host_of,
)
from tests.site_builder.test_bundle_form_intake import (
    ORDER,
    doc_with,
    live,
    save,
)
from tests.site_builder.test_chat_api import HoldingRunner, make_project  # noqa: F401
from tests.site_builder.test_collections import submit

OUT = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "fe-integration-captures"
    / "site-naming-checkout"
)
AUTH = {"Authorization": "Bearer <tenant admin token>"}


def rec(name, response, *, method, url, body=None, headers=None, host="", note=None):
    OUT.mkdir(parents=True, exist_ok=True)
    keep = {
        k: v
        for k, v in response.headers.items()
        if k in ("content-type", "cache-control", "retry-after", "content-disposition")
    }
    try:
        payload = response.json()
    except ValueError:
        payload = response.text
    doc = {
        "request": {"method": method, "url": url, "headers": headers or {}, "body": body},
        "status": response.status_code,
        "response_headers": keep,
        "response": payload,
        **({"note": note} if note else {}),
    }
    text = json.dumps(doc, indent=2, ensure_ascii=False)
    if host:
        text = text.replace(host, "glow-salon--secure.sites.test")  # only checkout passes a host
    (OUT / f"{name}.json").write_text(text + "\n")
    return response


@pytest.fixture
def engine(monkeypatch, db_session):
    from contextlib import contextmanager

    events.set_store(MemoryEventStore())
    set_runner(HoldingRunner())

    @contextmanager
    def shared_session():
        yield db_session

    monkeypatch.setattr(router_module, "_open_session", shared_session)
    yield
    events.set_store(None)
    set_runner(None)


def test_capture_naming(pg_client, db_session, engine):
    tenant, user, headers = new_tenant(db_session, "professional")
    tenant.display_name = "Glow Salon & Spa"
    db_session.flush()
    prompt = "A modern website for my hair salon in Lagos with booking and a gallery"
    created = pg_client.post(
        "/api/v1/projects",
        json={"prompt": prompt},
        headers={**headers, "Idempotency-Key": "capture-naming-0001"},
    )
    rec(
        "01-create-project",
        created,
        method="POST",
        url="/api/v1/projects",
        body={"prompt": prompt},
        headers={**AUTH, "Idempotency-Key": "<uuid>"},
        note=f"The tenant's display name was set to {tenant.display_name!r}; the prompt is the request text.",
    )
    site_id = created.json()["data"]["site_id"]
    rec(
        "02-site-after-create",
        pg_client.get(f"{URL}/{site_id}", headers=headers),
        method="GET",
        url=f"{URL}/{{site_id}}",
        headers=AUTH,
    )
    second = pg_client.post(
        "/api/v1/projects",
        json={"prompt": "A second site for the same business"},
        headers={**headers, "Idempotency-Key": "capture-naming-0002"},
    )
    rec(
        "03-second-site-for-the-same-business",
        pg_client.get(f"{URL}/{second.json()['data']['site_id']}", headers=headers),
        method="GET",
        url=f"{URL}/{{second_site_id}}",
        headers=AUTH,
        note="Same business name, so the address is numbered.",
    )
    rec(
        "04-rename-address-before-publish",
        pg_client.patch(f"{URL}/{site_id}", json={"slug": "glow-salon-lagos"}, headers=headers),
        method="PATCH",
        url=f"{URL}/{{site_id}}",
        body={"slug": "glow-salon-lagos"},
        headers=AUTH,
    )
    rec(
        "05-address-taken",
        pg_client.patch(f"{URL}/{site_id}", json={"slug": "glow-salon-spa-2"}, headers=headers),
        method="PATCH",
        url=f"{URL}/{{site_id}}",
        body={"slug": "glow-salon-spa-2"},
        headers=AUTH,
    )

    # publish a site (a prepared bundle: the engine is a stand-in here) and try to change its address
    pub_tenant, _, pub_headers, pub = published_site(pg_client, db_session, name="Glow Salon & Spa")
    rec(
        "06-address-after-publish-is-locked",
        pg_client.patch(f"{URL}/{pub['id']}", json={"slug": "other-name"}, headers=pub_headers),
        method="PATCH",
        url=f"{URL}/{{site_id}}",
        body={"slug": "other-name"},
        headers=AUTH,
        note="The site was published first. A name change is still allowed (next capture).",
    )
    rec(
        "07-rename-title-after-publish-is-allowed",
        pg_client.patch(f"{URL}/{pub['id']}", json={"name": "Glow Salon"}, headers=pub_headers),
        method="PATCH",
        url=f"{URL}/{{site_id}}",
        body={"name": "Glow Salon"},
        headers=AUTH,
    )
    assert (
        pub["slug"]
        == pg_client.get(f"{URL}/{pub['id']}", headers=pub_headers).json()["data"]["slug"]
    )


def test_capture_checkout_messages(pg_client, db_session, paystack, monkeypatch):
    monkeypatch.setattr(settings, "SITE_CHECKOUT_FALLBACK_EMAIL_DOMAIN", "")
    tenant, user, headers, site = published_site(pg_client, db_session, name="Glow Salon")
    set_keys(db_session, tenant)
    host = secure_host_of(site)  # checkout is refused on the public host
    rice = make_offering(db_session, tenant, name="Hair oil (200ml)", price=2500)
    sold_out = make_offering(
        db_session, tenant, name="Silk bonnet", availability=OfferingAvailability.OUT_OF_STOCK
    )
    quote = make_offering(
        db_session, tenant, name="Custom wig", price_mode=OfferingPriceMode.ON_REQUEST
    )
    url = f"/api/v1/public/sites/{host}/checkout"
    public_headers = {"X-Renderer-Key": "<renderer key>", "X-Luran-Client-Ip": "<visitor ip>"}

    def go(name, body, note=None, **kw):
        rec(
            name,
            post_checkout(pg_client, host, body, **kw),
            method="POST",
            url=url,
            body=body,
            headers=public_headers,
            host=host,
            note=note,
        )

    def item(offering, qty=1, **extra):
        body = checkout_body((offering, qty))
        body["items"][0].update(extra)
        return body

    go("10-empty-cart", checkout_body())
    go("11-invalid-quantity", item(rice, 0))
    go("12-unknown-offering", item(rice, 1, offering_id=str(uuid4())))
    go("13-offering-unavailable", item(sold_out))
    go("14-not-purchasable", item(quote))
    go("15-currency-mismatch", item(rice, 1, currency="USD"))
    many = checkout_body((rice, 1))
    many["items"] = [dict(many["items"][0], offering_id=str(uuid4())) for _ in range(41)]
    go("16-too-many-items", many)
    paystack.init_status = 400
    go(
        "17-paystack-refused",
        item(rice),
        note="Paystack is a MockTransport answering 400: the real Paystack text is not captured.",
    )
    paystack.init_status = 200
    paystack.down = True
    go("18-paystack-unreachable", item(rice), note="MockTransport: the connection fails.")
    paystack.down = False
    paystack.rejected_secrets.add(SECRET)
    go("19-payment-account-rejected", item(rice), note="MockTransport: Paystack answers 401.")
    paystack.rejected_secrets.clear()
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    go("20-test-keys-in-production", item(rice))
    monkeypatch.setattr(settings, "ENVIRONMENT", "test")
    from app.db.models.site_commerce import SitePaymentSettings

    db_session.delete(db_session.get(SitePaymentSettings, tenant.id))
    db_session.commit()
    go("21-payments-not-configured", item(rice))
    # the table the SOP and the guide list
    (OUT / "checkout-messages.json").write_text(
        json.dumps(orders.CHECKOUT_MESSAGES, indent=2, ensure_ascii=False) + "\n"
    )


def test_capture_delivery_address_form(pg_client, db_session):
    tenant, headers, site = live(pg_client, db_session, doc_with(ORDER))
    site_id = site["id"]
    rec(
        "30-collection-with-address-field",
        pg_client.get(f"{URL}/{site_id}/collections/order", headers=headers),
        method="GET",
        url=f"{URL}/{{site_id}}/collections/order",
        headers=AUTH,
        note='Provisioned at publish from <luran-form name="order" fields="name,phone,address,message">.',
    )
    sent = {
        "name": "Ada Example",
        "phone": "+2348012345678",
        "address": "12 Example Street\nIkeja, Lagos",
    }
    rec(
        "31-submit-with-address",
        submit(pg_client, site, key="order", fields=sent),
        method="POST",
        url=f"/api/v1/public/sites/{{site_id}}/collections/order/entries",
        body={"fields": sent, "startedAt": "<signed startedAt>"},
        headers={"X-Renderer-Key": "<renderer key>"},
    )
    rec(
        "32-submit-address-too-long",
        submit(pg_client, site, key="order", fields={"name": "Ada", "address": "x" * 501}),
        method="POST",
        url=f"/api/v1/public/sites/{{site_id}}/collections/order/entries",
        body={"fields": {"name": "Ada", "address": "<501 characters>"}},
        headers={"X-Renderer-Key": "<renderer key>"},
    )
    formula = {"name": "Bola", "phone": "+2348012345679", "address": '=HYPERLINK("http://x")'}
    submit(pg_client, site, key="order", fields=formula)
    rec(
        "33-inbox-entry",
        pg_client.get(f"{URL}/{site_id}/entries", headers=headers),
        method="GET",
        url=f"{URL}/{{site_id}}/entries",
        headers=AUTH,
    )
    export = pg_client.get(f"{URL}/{site_id}/collections/order/export", headers=headers)
    rec(
        "34-csv-export-formula-guard",
        export,
        method="GET",
        url=f"{URL}/{{site_id}}/collections/order/export",
        headers=AUTH,
        note="Entry ids and times in the CSV are generated; the address '=HYPERLINK(...)' is exported with a leading apostrophe.",
    )
