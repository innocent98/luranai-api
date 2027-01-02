"""Capture REAL responses of the order stages and the tracking link against the app RUNNING on localhost.

Writes docs/fe-integration-captures/site-order-stages/. The order-stage and tracking sections of
docs/fe-integration-guide-site-payments.md are copied from these files; re-run to re-derive.

    DATABASE_URL=<empty, migrated, LOCAL database> REDIS_URL=<spare local db> \
        python scripts/capture_site_order_stages.py

It reuses the setup, the in-process API and the writer of `capture_site_secure_checkout.py` (same
fakes: Paystack is an `httpx.MockTransport`, no renderer is called, ids, references and tracking tokens
are replaced by numbered placeholders). A tracking token is only ever delivered by email, so this runs
the real email worker with the SMTP call faked and takes the link from the message it would have sent.

Where a state cannot be reached by waiting or by an API call, the local database is changed directly and
the capture's `note` says so.
"""

import hashlib
import re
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
from app.services.email_service import EmailService  # noqa: E402
from app.workers import site_order_emails  # noqa: E402

base.OUT = OUT = ROOT / "docs" / "fe-integration-captures" / "site-order-stages"
base._PATTERNS += (
    (
        re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])"),
        lambda n: f"PLACEHOLDER-TRACKING-TOKEN-{n}",
    ),
)
base._counts.append(0)
P, BASE, BUYER = base.P, base.BASE, base.BUYER
rec, call, paystack = base.rec, base.call, base.paystack
SHOP = "/api/v1/site-payments/shop-settings"
ORDERS = "/api/v1/site-orders"
LINK = re.compile(r"\?t=([A-Za-z0-9_-]{43})")

settings.SITE_ORDER_EMAILS_ENABLED = True
settings.FRONTEND_URL = "https://dashboard.example.test"
outbox: list[dict] = []


def _fake_smtp(self, to_email, subject, html_content, text_content=None, **kw) -> bool:
    outbox.append({"to": to_email, "subject": subject, "text": text_content, **kw})
    return True


EmailService._send_email = _fake_smtp

_ips = iter(range(1, 250))


def visitor() -> str:
    return f"198.51.100.{next(_ips)}"


def send_emails() -> list[dict]:
    """One run of the worker's job; returns what it sent."""
    from app.db.session import SessionLocal

    before = len(outbox)
    with SessionLocal() as s:
        site_order_emails.send_due(s)
    return outbox[before:]


def change(model, key, **values) -> None:
    """Stand in for time or for staff: write the local database directly."""
    from app.db.session import SessionLocal

    with SessionLocal() as s:
        row = s.get(model, key)
        for name, value in values.items():
            setattr(row, name, value)
        s.commit()


def raw(name, path, *, content, content_type, note=None, expect):
    """A request whose body is not the JSON the client would build."""
    ip = visitor()
    response = base.http.post(
        path,
        content=content,
        headers={
            "Content-Type": content_type,
            "X-Renderer-Key": base.RENDERER_KEY,
            "X-Luran-Client-Ip": ip,
        },
    )
    assert response.status_code == expect, (name, response.status_code, response.text)
    doc = {
        "request": {
            "method": "POST",
            "url": path,
            "headers": {
                "Content-Type": content_type,
                "X-Renderer-Key": "<renderer key>",
                "X-Luran-Client-Ip": "<visitor ip>",
            },
            "raw_body": content if len(content) < 200 else f"<{len(content)} characters>",
        },
        "status": response.status_code,
        "response_headers": {
            k: v for k, v in response.headers.items() if k in ("content-type", "cache-control")
        },
        "response": response.json(),
    }
    if note:
        doc["note"] = note
    base.write(name, doc)


def scenarios() -> None:
    from app.db.models.site import Site, SiteStatus
    from app.db.models.site_commerce import SiteOrderLink

    base.seed_plans()
    tenant, token = base.make_tenant("a")
    tenant_b, token_b = base.make_tenant("b")
    site = base.publish(tenant, token, "Mama Nkechi Kitchen")
    other = base.publish(tenant_b, token_b, "Second Shop")
    rice = base.offering(tenant, "Jollof rice (family pack)", 2500)
    base.keys(token)
    r, _ = call(
        "PUT",
        SHOP,
        token=token,
        body={
            "delivery_zones": [{"name": "Island", "fee_minor": 250000}],
            "pickup_enabled": True,
            "currency": "NGN",
        },
    )
    assert r.status_code == 200, r.text
    island = r.json()["data"]["delivery_zones"][0]["id"]

    secure = f"{site['slug']}--secure.{BASE}"
    public = f"{site['slug']}.{BASE}"
    track = f"{P}/{secure}/orders/track"
    cart = {"items": [{"offering_id": rice, "qty": 2}], "buyer": BUYER, "delivery": island}

    def buy() -> str:
        r, _ = call("POST", f"{P}/{secure}/checkout", body=cart, ip=visitor())
        assert r.status_code == 201, r.text
        return r.json()["reference"]

    def back(reference) -> str:
        return f"{P}/{secure}/checkout/return?reference={reference}"

    first, second, unpaid = buy(), buy(), buy()
    rec("01-return-pending", "GET", back(unpaid), ip=visitor(), expect=200)
    paystack.set_paid(first, 750000)
    rec("02-return-paid", "GET", back(first), ip=visitor(), expect=200)
    paid_emails = send_emails()
    paystack.set_paid(second, 750000)
    call("GET", back(second), ip=visitor())
    second_token = LINK.search(send_emails()[0]["text"]).group(1)
    first_token = LINK.search(paid_emails[0]["text"]).group(1)

    listed = call("GET", f"{ORDERS}?limit=100", token=token)[0].json()["data"]
    ids = {row["reference"]: row["id"] for row in listed}

    def stage_url(reference=None, order_id=None) -> str:
        return f"{ORDERS}/{order_id or ids[reference]}/stage"

    def move(name, reference, stage, status=200, **kw):
        kw.setdefault("token", token)
        kw.setdefault("body", {"stage": stage})
        url = kw.pop("url", None) or stage_url(reference)
        return rec(name, "POST", url, expect=status, **kw)

    def look(name, body, status=200, path=track, **kw):
        kw.setdefault("ip", visitor())
        return rec(name, "POST", path, body=body, expect=status, **kw)

    rec("10-order-get-paid", "GET", f"{ORDERS}/{ids[first]}", token=token, expect=200)
    rec("11-order-get-unpaid", "GET", f"{ORDERS}/{ids[unpaid]}", token=token, expect=200)
    move("12-stage-not-paid-409", unpaid, "packed", 409)
    look("13-track-received", {"token": first_token})

    move("20-stage-packed", first, "packed")
    move("21-stage-packed-again", first, "packed", note="A double click: 200, no second email.")
    packed_emails = send_emails()
    move("22-stage-shipped", first, "shipped")
    move("23-stage-backwards-409", first, "packed", 409)
    look("24-track-shipped", {"token": first_token})
    move("25-stage-delivered", first, "delivered")
    move("26-stage-after-delivered-409", first, "cancelled", 409)
    move("27-stage-cancelled", second, "cancelled")
    move("28-stage-after-cancelled-409", second, "shipped", 409)
    move("29-stage-unknown-order-404", first, "packed", 404, url=stage_url(order_id=uuid.uuid4()))
    move("30-stage-another-shops-404", first, "packed", 404, token=token_b)
    move("31-stage-received-422", first, "received", 422)
    move(
        "32-stage-extra-field-422",
        first,
        "packed",
        422,
        body={"stage": "packed", "note": "handed to the rider"},
    )
    rec(
        "34-stage-no-token",
        "POST",
        stage_url(first),
        body={"stage": "packed"},
    )
    rec(
        "35-orders-list",
        "GET",
        f"{ORDERS}?limit=100",
        token=token,
        expect=200,
        note="Three orders: delivered, cancelled and unpaid.",
    )
    rec(
        "36-orders-export-csv",
        "GET",
        f"{ORDERS}/export.csv",
        token=token,
        expect=200,
        trim=lambda body: body.splitlines(),
        note="The CSV body, one list entry per line. `stage` is the last column.",
    )
    late_emails = send_emails()

    base.flush_limits()
    look("40-track-delivered", {"token": first_token})
    look("41-track-cancelled", {"token": second_token})
    look("42-track-unknown-token-404", {"token": "A" * 43}, 404)
    look("43-track-not-a-token-404", {"token": "../../etc"}, 404)
    look("44-track-no-token-404", {}, 404)
    look(
        "45-track-another-shops-link-404",
        {"token": first_token},
        404,
        path=f"{P}/{other['slug']}--secure.{BASE}/orders/track",
    )
    look(
        "46-track-on-the-public-host-404", {"token": first_token}, 404, f"{P}/{public}/orders/track"
    )
    look("47-track-invalid-host-400", {"token": first_token}, 400, f"{P}/bad_host!/orders/track")
    rec("48-track-no-renderer-key-401", "POST", track, body={"token": first_token}, expect=401)
    raw(
        "49-track-not-json-content-type-415",
        track,
        content=f"token={first_token}",
        content_type="application/x-www-form-urlencoded",
        expect=415,
    )
    raw("50-track-bad-json-422", track, content="{", content_type="application/json", expect=422)

    change(Site, uuid.UUID(site["id"]), status=SiteStatus.SUSPENDED)
    look(
        "51-track-suspended-site-200",
        {"token": first_token},
        note="The site's status was set to suspended in the local database. Like the return page, the "
        "API still answers a buyer who paid; no further order email is sent for such a site.",
    )
    change(Site, uuid.UUID(site["id"]), status=SiteStatus.PUBLISHED)

    change(
        SiteOrderLink,
        hashlib.sha256(second_token.encode()).hexdigest(),
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    look(
        "52-track-expired-link-404",
        {"token": second_token},
        404,
        note="The link's expiry was moved into the past in the local database.",
    )
    base.flush_limits()
    ip = visitor()
    for _ in range(settings.SITE_CHECKOUT_RETURN_IP_PER_MINUTE):
        assert call("POST", track, body={"token": first_token}, ip=ip)[0].status_code == 200
    look("53-track-rate-limited-429", {"token": first_token}, 429, ip=ip)

    base.write(
        "60-emails-as-sent",
        {
            "note": "NOT LIVE: the SMTP call was faked. Subject, sender name and plain-text body of "
            "what the worker handed to it (each also has an HTML part).",
            "emails": [
                {k: m[k] for k in ("to", "from_name", "subject", "text")}
                for m in paid_emails + packed_emails + late_emails
            ],
        },
    )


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
        scenarios()
    finally:
        server.should_exit = True
        thread.join(timeout=15)


if __name__ == "__main__":
    main()
