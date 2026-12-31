"""Captures for the gaps of `docs/fe-integration-guide-site-payments.md` and
`-site-naming-checkout.md` (not collected by CI).

    poetry run pytest tests/site_builder/capture_guide_gaps_c_commerce.py --no-cov -q -s

The real FastAPI app on Postgres. Paystack is an `httpx.MockTransport` shaped like its documented answers
(no real call); ages are set back in the database and the poller is called directly (no arq worker).
"""

from datetime import UTC, datetime, timedelta

from app.core.config import settings
from app.db.models.site_commerce import SiteOrder
from app.db.models.user import UserRole
from app.site_builder import orders
from app.site_builder.chat import events
from app.site_builder.chat.events import MemoryEventStore
from app.site_builder.chat.runner import set_runner
from app.utils import http_rate_limiter as limiters
from tests.site_builder.capture_guide_gaps_c_common import Recorder
from tests.site_builder.commerce_helpers import (
    BUYER,
    ORDERS_URL,
    OTHER_SECRET,
    PAY_URL,
    PUBLIC,
    SECRET,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    checkout_body,
    get_return,
    make_offering,
    paystack,  # noqa: F401  (fixture)
    post_checkout,
    set_keys,
)
from tests.entitlements.helpers import make_user
from tests.site_builder.conftest import new_tenant
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    public_api_settings,
    published_site,
    secure_host_of,
)
from tests.site_builder.test_chat_api import HoldingRunner, make_project

PAYSTACK = "Paystack is a mock. "
SHOWN = {"X-Renderer-Key": "<renderer key>", "X-Luran-Client-Ip": "<visitor ip>"}


def shop(client, db, **kw):
    tenant, _user, headers, site = published_site(client, db, **kw)
    set_keys(db, tenant)
    return tenant, headers, secure_host_of(site)  # checkout is refused on the public host


def test_return_states_and_status_notes(pg_client, db_session, paystack, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "SITE_CHECKOUT_FALLBACK_EMAIL_DOMAIN", "")
    cap = Recorder("site-payments/gaps")
    tenant, headers, host = shop(pg_client, db_session, name="Mama Nkechi Kitchen")
    rice = make_offering(db_session, tenant, name="Jollof rice (family pack)", price=2500)
    curl = (
        "/api/v1/public/sites/mama-tolu--secure.sites.test/checkout/return?reference=lo-<reference>"
    )

    def order():
        r = post_checkout(pg_client, host, checkout_body((rice, 2)))
        assert r.status_code == 201, r.text
        return r.json()["reference"]

    def back(name, ref, note):
        r = get_return(pg_client, host, ref)
        cap.save(name, "GET", curl, r, headers=SHOWN, note=PAYSTACK + note)

    failed = order()
    paystack.set_paid(failed, 500_000, status="failed")
    back("gaps-01-return-failed", failed, "Paystack's verify says `failed`.")
    paystack.set_paid(failed, 500_000)
    back(
        "gaps-02-return-failed-then-paid",
        failed,
        "The same order asked again after Paystack says `success`.",
    )
    mismatch = order()
    paystack.set_paid(mismatch, 100)
    back(
        "gaps-03-return-mismatch",
        mismatch,
        "Paystack reports a successful charge of another amount.",
    )
    stale = order()
    row = db_session.query(SiteOrder).filter_by(reference=stale).one()
    row.created_at = datetime.now(UTC) - timedelta(hours=25)
    row.next_check_at = None  # due for the poller now
    db_session.commit()
    stats = orders.poll_pending(db_session, now=datetime.now(UTC))
    assert stats["expired"] == 1, stats
    back(
        "gaps-04-return-expired",
        stale,
        "The order's age was set back 25 hours and the poller called directly.",
    )

    swapped = order()
    r = pg_client.put(
        PAY_URL, json={"public_key": PUBLIC, "secret_key": OTHER_SECRET}, headers=headers
    )
    assert r.status_code == 200, r.text
    back(
        "gaps-05-return-after-key-swap",
        swapped,
        "The owner saved a different secret key after this order was started.",
    )
    listing = pg_client.get(ORDERS_URL, headers=headers)
    rows = [
        {"status": o["status"], "status_note": o["status_note"], "paid_at": o["paid_at"]}
        for o in listing.json()["data"]
    ]
    cap.save("gaps-06-orders-status-notes", "GET", ORDERS_URL, listing, body={"data": rows},
             note=PAYSTACK + "The dashboard list after the states above, newest first, cut to status, status_note, paid_at.")  # fmt: skip
    removed = order()
    assert pg_client.delete(PAY_URL, headers=headers).status_code == 200
    back(
        "gaps-07-return-after-keys-removed",
        removed,
        "The owner removed their keys after this order was started.",
    )
    listing = pg_client.get(ORDERS_URL, headers=headers)
    top = listing.json()["data"][0]
    cap.save("gaps-08-order-keys-removed", "GET", ORDERS_URL, listing,
             body={"data": [{"status": top["status"], "status_note": top["status_note"]}]},
             note="The newest row, cut to status and status_note.")  # fmt: skip


def test_dashboard_refusals(pg_client, db_session, paystack, monkeypatch):  # noqa: F811
    cap = Recorder("site-payments/gaps")
    body = {"public_key": PUBLIC, "secret_key": SECRET}
    sent = {"public_key": "<test public key>", "secret_key": "<secret key, never echoed>"}
    _t, _u, free = new_tenant(db_session, "free")
    r = pg_client.put(PAY_URL, json=body, headers=free)
    cap.save("gaps-10-settings-put-plan-without-publishing", "PUT", PAY_URL, r, request=sent)
    tenant, _u2, headers = new_tenant(db_session)
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    r = pg_client.put(PAY_URL, json=body, headers=headers)
    cap.save("gaps-11-settings-put-builder-off", "PUT", PAY_URL, r, request=sent)
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", True)
    last = None
    for _ in range(12):
        last = pg_client.put(PAY_URL, json=body, headers=headers)
        if last.status_code == 429:
            break
    cap.save("gaps-12-settings-put-rate-limited", "PUT", PAY_URL, last, request=sent,
             note=PAYSTACK + "Repeated saves until the hourly limit answered.")  # fmt: skip
    for role, label in ((UserRole.SUPPORT_AGENT, "support-agent"), (UserRole.VIEWER, "viewer")):
        _user, h = make_user(db_session, tenant, role)
        cap.save(
            f"gaps-13-settings-get-as-{label}", "GET", PAY_URL, pg_client.get(PAY_URL, headers=h)
        )
        cap.save(
            f"gaps-14-orders-get-as-{label}",
            "GET",
            ORDERS_URL,
            pg_client.get(ORDERS_URL, headers=h),
        )
    cap.save("gaps-15-orders-bad-cursor", "GET", f"{ORDERS_URL}?cursor=nonsense",
             pg_client.get(f"{ORDERS_URL}?cursor=nonsense", headers=headers))  # fmt: skip
    missing = "00000000-0000-0000-0000-000000000000"
    cap.save("gaps-16-order-not-found", "GET", f"{ORDERS_URL}/<unknown id>",
             pg_client.get(f"{ORDERS_URL}/{missing}", headers=headers))  # fmt: skip


def test_checkout_refusals(pg_client, db_session, paystack, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "SITE_CHECKOUT_FALLBACK_EMAIL_DOMAIN", "")
    cap = Recorder("site-naming-checkout/gaps")
    tenant, _headers, host = shop(pg_client, db_session, name="Glow Salon")
    rice = make_offering(db_session, tenant, name="Hair oil", price=2500)
    cake = make_offering(db_session, tenant, name="Shea butter", price=1500)
    url = "/api/v1/public/sites/mama-tolu--secure.sites.test/checkout"
    cart = checkout_body((rice, 1))

    def refuse(name, r, note=None, request=None, headers=None):
        cap.save(name, "POST", url, r, request=request, headers=headers or SHOWN, note=note)

    real = limiters.site_checkout_ip_limiter.max_calls
    ip = "203.0.113.20"
    for _ in range(real + 1):
        r = post_checkout(pg_client, host, cart, ip=ip)
        if r.status_code == 429:
            break
    assert r.status_code == 429, r.text
    refuse(
        "gaps-01-checkout-rate-limited",
        r,
        note=PAYSTACK + f"Request {real + 1} of one visitor inside a minute.",
    )
    monkeypatch.setattr(settings, "SITE_CHECKOUT_MAX_PENDING_PER_VISITOR", 1)
    ip = "203.0.113.21"
    assert post_checkout(pg_client, host, cart, ip=ip).status_code == 201
    refuse("gaps-02-checkout-busy", post_checkout(pg_client, host, cart, ip=ip),
           note=PAYSTACK + "The per-visitor cap of unpaid orders was lowered to 1 for this capture.")  # fmt: skip
    monkeypatch.setattr(settings, "SITE_CHECKOUT_MAX_PENDING_PER_VISITOR", 10)
    key = {"Idempotency-Key": "cart-7f3a9c1e-0b52-4d1a-9a77-5e2f6c8d4b10"}
    ip = "203.0.113.22"
    assert post_checkout(pg_client, host, cart, ip=ip, **key).status_code == 201
    other = checkout_body((cake, 1))
    refuse("gaps-03-checkout-idempotency-key-reused", post_checkout(pg_client, host, other, ip=ip, **key),
           headers={**SHOWN, **key}, note=PAYSTACK + "The same key with a different cart.")  # fmt: skip
    for o in db_session.query(SiteOrder).filter(SiteOrder.idempotency_hash.isnot(None)).all():
        o.authorization_url = None
    db_session.commit()
    refuse("gaps-04-checkout-in-progress", post_checkout(pg_client, host, cart, ip=ip, **key), headers={**SHOWN, **key},
           note=PAYSTACK + "Forced: the first order's payment address was cleared, as while the first call still waits for Paystack.")  # fmt: skip

    bad = {"X-Renderer-Key": "wrong", "X-Luran-Client-Ip": "203.0.113.23"}
    r = pg_client.post(f"/api/v1/public/sites/{host}/checkout", json=cart, headers=bad)
    refuse("gaps-05-checkout-wrong-renderer-key", r)
    from tests.site_builder.public_helpers import KEY

    good = {"X-Renderer-Key": KEY, "X-Luran-Client-Ip": "203.0.113.24"}
    r = pg_client.post(
        f"/api/v1/public/sites/{host}/checkout", json=cart, headers={"X-Renderer-Key": KEY}
    )
    refuse("gaps-06-checkout-missing-visitor-ip", r, headers={"X-Renderer-Key": "<renderer key>"})
    r = pg_client.post(f"/api/v1/public/sites/{host}/checkout", content=b"a=1",
                       headers={**good, "Content-Type": "application/x-www-form-urlencoded"})  # fmt: skip
    refuse("gaps-07-checkout-unsupported-media-type", r)
    r = pg_client.post(f"/api/v1/public/sites/{host}/checkout", content=b"{not json",
                       headers={**good, "Content-Type": "application/json"})  # fmt: skip
    refuse("gaps-08-checkout-invalid-json", r)
    r = post_checkout(
        pg_client,
        host,
        checkout_body((rice, 1), buyer={**BUYER, "note": "x" * 17000}),
        ip="203.0.113.25",
    )
    refuse("gaps-09-checkout-payload-too-large", r)


def test_naming_fallback(pg_client, db_session):
    cap = Recorder("site-naming-checkout/gaps")
    events.set_store(MemoryEventStore())
    set_runner(HoldingRunner())
    try:
        for n, (label, shown_name) in enumerate(
            (("blank-name", ""), ("emoji-only-name", "\U0001f355\U0001f355")), start=20
        ):
            tenant, _u, headers = new_tenant(db_session)
            tenant.display_name = shown_name
            db_session.commit()
            data = make_project(pg_client, headers, key=f"gaps-naming-{n}")
            r = pg_client.get(f"/api/v1/projects/{data['site_id']}", headers=headers)
            got = r.json()["data"]
            cap.save(f"gaps-{n}-project-name-from-request-{label}", "GET", "/api/v1/projects/<site id>", r,
                     body={"data": {"name": got["name"], "slug": got["slug"]}},
                     note="The company's display name is unusable, so the request text names the site. Cut to name and slug.")  # fmt: skip
    finally:
        set_runner(None)
        events.set_store(None)
