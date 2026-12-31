"""Writes the real response bodies the FE integration guide quotes (not collected by CI: the name does
not start with `test_`). Run it explicitly against a scratch Postgres:

    poetry run pytest tests/site_builder/capture_site_payments.py --no-cov -q

It drives the real FastAPI app (routing, auth, validation, encryption, the Postgres schema) end to end.
Only Paystack's own HTTP API is replaced (`httpx.MockTransport`, shaped like Paystack's documented
answers), so `authorization_url` hosts and Paystack error texts are NOT live captures. Every value is a
throwaway local placeholder. Captures land in `docs/fe-integration-captures/site-payments/`.
"""

import hashlib
import hmac
import json
import re
from pathlib import Path

import pytest

from app.core.config import settings
from app.db.models.site_commerce import SiteOrder
from app.utils import http_rate_limiter as limiters
from tests.site_builder.commerce_helpers import (
    BUYER,
    LIVE_PUBLIC,
    ORDERS_URL,
    PAY_URL,
    PUBLIC,
    REJECTED_SECRET,
    SECRET,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    checkout_body,
    get_config,
    make_order,
    get_return,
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

OUT = Path(__file__).resolve().parents[2] / "docs" / "fe-integration-captures" / "site-payments"
HOST_RE = re.compile(r"[a-z0-9-]+\.sites\.test")


def _scrub(text: str, host: str) -> str:
    """`host` is the public host: its secure host is relabelled with it."""
    if not host:
        return text
    slug = host.split(".", 1)[0]
    text = text.replace(f"{slug}--secure.", "mama-nkechi--secure.")
    return text.replace(host, "mama-nkechi.sites.test")


def _mask_keys(body):
    """Keys in a captured request are shown as labels: the guide never quotes a key-shaped string."""
    if not isinstance(body, dict):
        return body
    shown = dict(body)
    if "public_key" in shown and shown["public_key"] not in ("x",):
        shown["public_key"] = (
            "<" + ("live" if "live" in shown["public_key"][:8] else "test") + " public key>"
        )
    if "secret_key" in shown and shown["secret_key"] not in ("y",):
        shown["secret_key"] = "<secret key, never echoed>"
    return shown


def rec(name, response, *, method, url, body=None, headers=None, host=""):
    OUT.mkdir(parents=True, exist_ok=True)
    body = _mask_keys(body)
    keep = {
        k: v
        for k, v in response.headers.items()
        if k
        in (
            "content-type",
            "cache-control",
            "retry-after",
            "content-disposition",
            "idempotent-replayed",
        )
    }
    shown_headers = {
        k: ("<renderer key>" if k.lower() == "x-renderer-key" else v)
        for k, v in (headers or {}).items()
    }
    try:
        payload = response.json()
    except ValueError:
        payload = response.text
    doc = {
        "request": {
            "method": method,
            "url": _scrub(url, host),
            "headers": shown_headers,
            "body": body,
        },
        "status": response.status_code,
        "response_headers": keep,
        "response": payload,
    }
    (OUT / f"{name}.json").write_text(
        _scrub(json.dumps(doc, indent=2, ensure_ascii=False), host) + "\n"
    )
    return response


def test_capture(pg_client, db_session, paystack, monkeypatch):
    monkeypatch.setattr(settings, "SITE_CHECKOUT_FALLBACK_EMAIL_DOMAIN", "")
    tenant, user, headers, site = published_site(pg_client, db_session, name="Mama Nkechi Kitchen")
    host = host_of(site)
    secure = secure_host_of(site)  # checkout is made there; the public host refuses it
    auth = {"Authorization": "Bearer <tenant admin token>"}

    # --- settings ---------------------------------------------------------------------------------
    rec(
        "01-settings-get-unconfigured",
        pg_client.get(PAY_URL, headers=headers),
        method="GET",
        url=PAY_URL,
        headers=auth,
    )
    body = {"public_key": PUBLIC, "secret_key": SECRET}
    rec(
        "02-settings-put-test-keys",
        pg_client.put(PAY_URL, json=body, headers=headers),
        method="PUT",
        url=PAY_URL,
        body={**body, "secret_key": "<secret key, never echoed>"},
        headers=auth,
    )
    rec(
        "03-settings-get-configured",
        pg_client.get(PAY_URL, headers=headers),
        method="GET",
        url=PAY_URL,
        headers=auth,
    )
    bad = {"public_key": LIVE_PUBLIC, "secret_key": SECRET}
    rec(
        "04-settings-put-mode-mismatch-422",
        pg_client.put(PAY_URL, json=bad, headers=headers),
        method="PUT",
        url=PAY_URL,
        body={**bad, "secret_key": "<secret key>"},
        headers=auth,
    )
    rec(
        "05-settings-put-bad-format-422",
        pg_client.put(PAY_URL, json={"public_key": "x", "secret_key": "y"}, headers=headers),
        method="PUT",
        url=PAY_URL,
        body={"public_key": "x", "secret_key": "y"},
        headers=auth,
    )
    oversized = {"public_key": PUBLIC, "secret_key": "<a 500-character secret key>"}
    rec(
        "08-settings-put-oversized-secret-422",
        pg_client.put(
            PAY_URL,
            json={"public_key": PUBLIC, "secret_key": "sk" + "_test_" + "Z" * 500},
            headers=headers,
        ),
        method="PUT",
        url=PAY_URL,
        body=oversized,
        headers=auth,
    )
    paystack.rejected_secrets.add(REJECTED_SECRET)
    rej = {"public_key": PUBLIC, "secret_key": REJECTED_SECRET}
    rec(
        "06-settings-put-paystack-rejects-422",
        pg_client.put(PAY_URL, json=rej, headers=headers),
        method="PUT",
        url=PAY_URL,
        body={**rej, "secret_key": "<secret key>"},
        headers=auth,
    )
    paystack.down = True
    rec(
        "07-settings-put-paystack-down-502",
        pg_client.put(PAY_URL, json=body, headers=headers),
        method="PUT",
        url=PAY_URL,
        body={**body, "secret_key": "<secret key>"},
        headers=auth,
    )
    paystack.down = False

    # --- checkout ---------------------------------------------------------------------------------
    set_keys(db_session, tenant)
    rice = make_offering(db_session, tenant, name="Jollof rice (family pack)", price=2500)
    cake = make_offering(db_session, tenant, name="Birthday cake", price=15999)
    url = f"/api/v1/public/sites/{secure}/checkout"
    req = checkout_body((rice, 2), (cake, 1))
    hdr = renderer_headers("203.0.113.7")
    shown = {**hdr}
    ok = rec(
        "10-checkout-201",
        post_checkout(pg_client, secure, req, ip="203.0.113.7"),
        method="POST",
        url=url,
        body=req,
        headers=shown,
        host=host,
    )
    reference = ok.json()["reference"]

    def refuse(name, body_, status=None, **kw):
        r = rec(
            name,
            post_checkout(pg_client, secure, body_, ip=kw.get("ip")),
            method="POST",
            url=url,
            body=body_,
            headers=shown,
            host=host,
        )
        return r

    refuse("11-checkout-invalid-quantity-422", checkout_body((rice, 0)))
    refuse(
        "12-checkout-unknown-offering-422",
        {
            **checkout_body((rice, 1)),
            "items": [{"offering_id": "00000000-0000-0000-0000-000000000000", "qty": 1}],
        },
    )
    mixed = checkout_body((rice, 1), (cake, 1))
    mixed["items"][0]["currency"] = "NGN"
    mixed["items"][1]["currency"] = "USD"
    refuse("13-checkout-mixed-currency-422", mixed)
    refuse(
        "14-checkout-buyer-invalid-422",
        checkout_body((rice, 1), buyer={"name": "", "phone": "call me", "email": "nope"}),
    )
    refuse("15-checkout-empty-cart-422", checkout_body())
    sold_out = make_offering(
        db_session,
        tenant,
        name="Sold out",
        availability=__import__(
            "app.db.models.offering", fromlist=["x"]
        ).OfferingAvailability.OUT_OF_STOCK,
    )
    refuse("16-checkout-offering-unavailable-422", checkout_body((sold_out, 1)))
    monkeypatch.setattr(limiters.site_checkout_ip_limiter, "max_calls", 1)
    refuse("17-checkout-rate-limited-429", checkout_body((rice, 1)), ip="203.0.113.7")
    monkeypatch.setattr(limiters.site_checkout_ip_limiter, "max_calls", 100)
    monkeypatch.setattr(settings, "SITE_CHECKOUT_MAX_PENDING_PER_VISITOR", 1)
    refuse("18-checkout-too-many-unpaid-429", checkout_body((rice, 1)), ip="203.0.113.7")
    monkeypatch.setattr(settings, "SITE_CHECKOUT_MAX_PENDING_PER_VISITOR", 10)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    refuse("19-checkout-test-keys-in-production-409", checkout_body((rice, 1)), ip="203.0.113.9")
    monkeypatch.setattr(settings, "ENVIRONMENT", "test")
    # the cart's visibility check, and a double-clicked cart
    curl = f"/api/v1/public/sites/{host}/checkout/config"
    rec(
        "60-checkout-config-enabled-200",
        get_config(pg_client, host, ip="203.0.113.50"),
        method="GET",
        url=curl,
        headers=shown,
        host=host,
    )
    rec(
        "62-checkout-config-unknown-host-404",
        get_config(pg_client, "nobody-here.luran.site", ip="203.0.113.50"),
        method="GET",
        url="/api/v1/public/sites/nobody-here.luran.site/checkout/config",
        headers=shown,
    )
    idem = {"Idempotency-Key": "cart-7f3a9c1e-0b52-4d1a-9a77-5e2f6c8d4b10"}
    one = checkout_body((rice, 1))
    sent = {**shown, **idem}
    rec(
        "63-checkout-idempotent-first-201",
        post_checkout(pg_client, secure, one, ip="203.0.113.51", **idem),
        method="POST",
        url=url,
        body=one,
        headers=sent,
        host=host,
    )
    rec(
        "64-checkout-idempotent-replay-201",
        post_checkout(pg_client, secure, one, ip="203.0.113.51", **idem),
        method="POST",
        url=url,
        body=one,
        headers=sent,
        host=host,
    )
    other_cart = checkout_body((cake, 1))
    rec(
        "65-checkout-idempotent-different-cart-422",
        post_checkout(pg_client, secure, other_cart, ip="203.0.113.51", **idem),
        method="POST",
        url=url,
        body=other_cart,
        headers=sent,
        host=host,
    )
    badkey = {"Idempotency-Key": "short"}
    rec(
        "66-checkout-idempotent-invalid-key-422",
        post_checkout(pg_client, secure, one, ip="203.0.113.52", **badkey),
        method="POST",
        url=url,
        body=one,
        headers={**shown, **badkey},
        host=host,
    )
    for o in db_session.query(SiteOrder).filter(SiteOrder.idempotency_hash.isnot(None)).all():
        o.authorization_url = None  # as if the first request were still talking to Paystack
    db_session.commit()
    rec(
        "67-checkout-idempotent-in-progress-409",
        post_checkout(pg_client, secure, one, ip="203.0.113.51", **idem),
        method="POST",
        url=url,
        body=one,
        headers=sent,
        host=host,
    )
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    rec(
        "61-checkout-config-test-keys-in-production-200",
        get_config(pg_client, host, ip="203.0.113.50"),
        method="GET",
        url=curl,
        headers=shown,
        host=host,
    )
    monkeypatch.setattr(settings, "ENVIRONMENT", "test")

    # --- return page ------------------------------------------------------------------------------
    rurl = f"/api/v1/public/sites/{secure}/checkout/return"
    rec(
        "20-return-pending",
        get_return(pg_client, secure, reference),
        method="GET",
        url=f"{rurl}?reference={reference}",
        headers=shown,
        host=host,
    )
    paystack.set_paid(reference, 2_099_900)
    rec(
        "21-return-paid",
        get_return(pg_client, secure, reference),
        method="GET",
        url=f"{rurl}?reference={reference}",
        headers=shown,
        host=host,
    )
    rec(
        "22-return-unknown-reference-404",
        get_return(pg_client, secure, "lo-" + "0" * 32),
        method="GET",
        url=f"{rurl}?reference=lo-{'0' * 32}",
        headers=shown,
        host=host,
    )

    # --- owner's orders ---------------------------------------------------------------------------
    listing = pg_client.get(ORDERS_URL, headers=headers)
    rec("30-orders-list", listing, method="GET", url=ORDERS_URL, headers=auth, host=host)
    order_id = listing.json()["data"][0]["id"]
    rec(
        "31-orders-get",
        pg_client.get(f"{ORDERS_URL}/{order_id}", headers=headers),
        method="GET",
        url=f"{ORDERS_URL}/{order_id}",
        headers=auth,
        host=host,
    )
    rec(
        "32-orders-export-csv",
        pg_client.get(f"{ORDERS_URL}/export.csv", headers=headers),
        method="GET",
        url=f"{ORDERS_URL}/export.csv",
        headers=auth,
        host=host,
    )

    # --- webhook ----------------------------------------------------------------------------------
    event = {
        "event": "charge.success",
        "data": {
            "reference": reference,
            "status": "success",
            "amount": 2_099_900,
            "currency": "NGN",
        },
    }
    raw = json.dumps(event, separators=(",", ":")).encode()
    good = {
        "x-paystack-signature": hmac.new(SECRET.encode(), raw, hashlib.sha512).hexdigest(),
        "content-type": "application/json",
    }
    wurl = "/api/v1/public/site-checkout/webhook"
    rec(
        "40-webhook-valid-200",
        pg_client.post(wurl, content=raw, headers=good),
        method="POST",
        url=wurl,
        body=event,
        headers={"x-paystack-signature": "<hmac-sha512 of the raw body>"},
    )
    rec(
        "41-webhook-bad-signature-200-ignored",
        pg_client.post(wurl, content=raw, headers={**good, "x-paystack-signature": "0" * 128}),
        method="POST",
        url=wurl,
        body=event,
        headers={"x-paystack-signature": "<wrong>"},
    )
    other = json.dumps(
        {"event": "charge.success", "data": {"reference": "lo-" + "0" * 32}}
    ).encode()
    rec(
        "42-webhook-unknown-reference-200",
        pg_client.post(wurl, content=other, headers={"content-type": "application/json"}),
        method="POST",
        url=wurl,
        body=json.loads(other),
    )

    # --- remove the keys --------------------------------------------------------------------------
    rec(
        "50-settings-delete",
        pg_client.delete(PAY_URL, headers=headers),
        method="DELETE",
        url=PAY_URL,
        headers=auth,
    )
    gone = post_checkout(pg_client, secure, checkout_body((rice, 1)), ip="203.0.113.8")
    rec(
        "51-checkout-payments-not-configured-409",
        gone,
        method="POST",
        url=url,
        body=checkout_body((rice, 1)),
        headers=shown,
        host=host,
    )
    assert gone.status_code == 409


def test_capture_csv_formula_guard(pg_client, db_session, monkeypatch):
    """Capture `33`: the CSV export when buyer text would run as a formula in a spreadsheet. Run alone:
    `pytest tests/site_builder/capture_site_payments.py::test_capture_csv_formula_guard`."""
    tenant, user, headers, site = published_site(pg_client, db_session, name="Mama Nkechi Kitchen")
    host = host_of(site)
    auth = {"Authorization": "Bearer <tenant admin token>"}
    hostile = {
        "name": " =1+1",
        "phone": "\t+2348012345678",
        "email": "ada@example.com",
        "address": "\r@SUM(1)",
        "note": "-2+3",
    }
    make_order(db_session, tenant, site, buyer=hostile)
    rec(
        "33-orders-export-csv-formula-guard",
        pg_client.get(f"{ORDERS_URL}/export.csv", headers=headers),
        method="GET",
        url=f"{ORDERS_URL}/export.csv",
        headers=auth,
        host=host,
    )
