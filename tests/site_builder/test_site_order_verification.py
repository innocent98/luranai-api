"""T4: verifying a payment (Review Focus 4: amount mismatch and replay).

"Paid" is only ever set by a server-side verify with the tenant's own secret key, and only when Paystack
says `success` AND the amount and currency equal what we stored. The return page, the poller and the
webhook all go through the same function; none is trusted on its own.
"""

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.db.models.audit import AuditLog
from app.db.models.site import Site, SiteStatus
from app.db.models.site_commerce import (
    OrderStatus,
    PaymentMode,
    SiteOrder,
    SitePaymentSettings,
)
from app.site_builder import order_links, orders, payments
from tests.site_builder.commerce_helpers import (
    BUYER,
    LIVE_SECRET,
    OTHER_SECRET,
    SECRET,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    get_return,
    make_order,
    paystack,  # noqa: F401  (fixture)
    renderer_headers,
    set_keys,
    verify_body,
)
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    host_of,
    public_api_settings,
    published_site,
    secure_host_of,
)

WEBHOOK = "/api/v1/public/site-checkout/webhook"


@pytest.fixture
def shop(pg_client, db_session, paystack):
    tenant, user, headers, site = published_site(pg_client, db_session)
    set_keys(db_session, tenant)
    return tenant, site, host_of(site)


def reload(db, order):
    db.expire_all()
    return db.get(SiteOrder, order.id)


def notices(db, tenant, kind=None):
    db.expire_all()
    q = db.query(AuditLog).filter(
        AuditLog.tenant_id == tenant.id, AuditLog.action.like("site_order_%")
    )
    if kind:
        q = q.filter(AuditLog.action == f"site_order_{kind}")
    return q.all()


# --- paid, exactly once ---------------------------------------------------------------------------------


def test_a_matching_successful_charge_marks_the_order_paid(db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, 500_000)
    done = orders.verify_order(db_session, order)
    assert done.status == OrderStatus.PAID and done.paid_at is not None
    assert paystack.calls_to("/transaction/verify/")[0]["secret"] == SECRET  # the tenant's own key
    (note,) = notices(db_session, tenant, "paid")
    # the owner's notice carries the order's money facts and never the buyer
    blob = json.dumps(note.changes)
    assert order.reference in blob and "500000" in blob
    for private in (BUYER["name"], BUYER["phone"], BUYER["email"], BUYER["address"]):
        assert private not in blob


def test_verifying_twice_is_a_no_op_paid_at_is_set_once_and_the_owner_hears_once(
    db_session, shop, paystack
):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, 500_000)
    first = orders.verify_order(db_session, order, now=datetime(2026, 1, 1, tzinfo=UTC))
    stamp = first.paid_at
    calls = len(paystack.calls)
    second = orders.verify_order(
        db_session, reload(db_session, order), now=datetime(2026, 6, 1, tzinfo=UTC)
    )
    assert second.status == OrderStatus.PAID and second.paid_at == stamp
    assert len(paystack.calls) == calls, "a settled order is not asked about again"
    assert len(notices(db_session, tenant, "paid")) == 1


def test_a_replayed_return_page_pays_nothing_twice(pg_client, db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, 500_000)
    a = get_return(pg_client, host, order.reference)
    stamp = reload(db_session, order).paid_at
    b = get_return(pg_client, host, order.reference)
    assert a.json()["order"]["status"] == b.json()["order"]["status"] == "paid"
    assert reload(db_session, order).paid_at == stamp
    assert len(notices(db_session, tenant, "paid")) == 1


def test_two_verifies_racing_still_pay_once(db_session, shop, paystack, monkeypatch):
    """The webhook and the return page land together: the second to commit finds it settled."""
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, 500_000)
    real = payments.verify_transaction
    raced: list[bool] = []

    def racing(secret, reference):
        result = real(secret, reference)
        if (
            not raced
        ):  # while the outer call is "talking to Paystack", the other path finishes first
            raced.append(True)
            orders.verify_order(db_session, order, now=datetime(2026, 1, 1, tzinfo=UTC))
        return result

    monkeypatch.setattr(payments, "verify_transaction", racing)
    outer = orders.verify_order(db_session, order, now=datetime(2026, 1, 2, tzinfo=UTC))
    assert outer.status == OrderStatus.PAID
    assert outer.paid_at.replace(tzinfo=UTC) == datetime(
        2026, 1, 1, tzinfo=UTC
    ), "set once, by the first"
    assert len(notices(db_session, tenant, "paid")) == 1


# --- amount and currency must equal the stored total -----------------------------------------------------


@pytest.mark.parametrize("received", [1, 499_999, 500_001, 5_000_000, 50_000_000])
def test_a_charge_for_a_different_amount_is_a_mismatch_never_paid(
    db_session, shop, paystack, received
):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, received)
    done = orders.verify_order(db_session, order)
    assert done.status == OrderStatus.MISMATCH and done.paid_at is None
    assert done.status_note == "amount_mismatch"
    (note,) = notices(db_session, tenant, "mismatch")
    assert note.changes["metadata"]["received_amount_minor"] == received
    assert note.changes["severity"] == "high"
    assert notices(db_session, tenant, "paid") == []


def test_a_charge_in_another_currency_is_a_mismatch(db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000, currency="NGN")
    paystack.set_paid(order.reference, 500_000, currency="USD")
    done = orders.verify_order(db_session, order)
    assert done.status == OrderStatus.MISMATCH and done.status_note == "currency_mismatch"
    assert done.paid_at is None


def test_a_mismatch_stays_a_mismatch(db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, 100)
    orders.verify_order(db_session, order)
    paystack.set_paid(order.reference, 500_000)  # a later "correct" answer does not rescue it
    again = orders.verify_order(db_session, reload(db_session, order))
    assert again.status == OrderStatus.MISMATCH and again.paid_at is None
    assert len(notices(db_session, tenant, "mismatch")) == 1


# --- a verify that goes wrong leaves the order alone -----------------------------------------------------


def _leaves_pending(db, shop_, paystack, how):
    tenant, site, host = shop_
    order = make_order(db, tenant, site, amount_minor=500_000)
    how(paystack, order.reference)
    done = orders.verify_order(db, order)
    assert done.status == OrderStatus.PENDING and done.paid_at is None
    assert done.verify_attempts == 1 and done.last_checked_at is not None
    assert notices(db, tenant) == []


def test_a_network_error_leaves_the_order_pending(db_session, shop, paystack):
    _leaves_pending(db_session, shop, paystack, lambda p, ref: p.verify_raises.add(ref))


@pytest.mark.parametrize(
    "answer",
    [
        (500, {"status": False, "message": "boom"}),
        (503, {}),
        (401, {"status": False, "message": "Invalid key"}),
        (404, {"status": False, "message": "Transaction reference not found"}),
        (200, {"status": False, "message": "nope"}),
        (200, {"status": True, "data": None}),
        (200, {"status": True, "data": {"status": "success"}}),  # amount and reference missing
    ],
)
def test_an_unusable_answer_leaves_the_order_pending(db_session, shop, paystack, answer):
    _leaves_pending(db_session, shop, paystack, lambda p, ref: p.verify.__setitem__(ref, answer))


@pytest.mark.parametrize("amount", [5000.0, "500000", 500_000.5, True, None])
def test_an_amount_that_is_not_an_integer_is_never_good_enough(db_session, shop, paystack, amount):
    body = verify_body("x", 500_000)
    body["data"]["amount"] = amount
    _leaves_pending(
        db_session,
        shop,
        paystack,
        lambda p, ref: p.verify.__setitem__(
            ref, (200, {**body, "data": {**body["data"], "reference": ref}})
        ),
    )


def test_an_answer_for_another_reference_is_not_accepted(db_session, shop, paystack):
    def how(p, ref):
        p.verify[ref] = (200, verify_body("lo-someone-elses-order", 500_000))

    _leaves_pending(db_session, shop, paystack, how)


def test_a_non_json_answer_leaves_the_order_pending(db_session, shop, paystack, monkeypatch):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site)
    monkeypatch.setattr(
        payments,
        "TRANSPORT",
        httpx.MockTransport(lambda req: httpx.Response(200, text="<html>oops")),
    )
    assert orders.verify_order(db_session, order).status == OrderStatus.PENDING


def test_an_owner_who_removed_their_keys_cannot_be_verified(db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site)
    db_session.delete(db_session.get(SitePaymentSettings, tenant.id))
    db_session.commit()
    assert orders.verify_order(db_session, order).status == OrderStatus.PENDING
    assert paystack.calls_to("/transaction/verify/") == []


@pytest.mark.parametrize("status", ["abandoned", "ongoing", "pending", "processing", "queued"])
def test_a_charge_still_in_progress_stays_pending(db_session, shop, paystack, status):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.verify[order.reference] = (200, verify_body(order.reference, 500_000, status=status))
    assert orders.verify_order(db_session, order).status == OrderStatus.PENDING


@pytest.mark.parametrize("status", ["failed", "reversed"])
def test_a_failed_charge_is_failed_and_can_still_be_paid_later(db_session, shop, paystack, status):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.verify[order.reference] = (200, verify_body(order.reference, 500_000, status=status))
    done = orders.verify_order(db_session, order)
    assert done.status == OrderStatus.FAILED and done.paid_at is None
    paystack.set_paid(
        order.reference, 500_000
    )  # the buyer retried on Paystack's page and it went through
    assert orders.verify_order(db_session, reload(db_session, order)).status == OrderStatus.PAID


# --- the buyer's return page ----------------------------------------------------------------------------


def test_the_return_page_verifies_and_shows_the_state(pg_client, db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    pending = get_return(pg_client, host, order.reference)
    assert pending.status_code == 200
    assert pending.json()["order"]["status"] == "pending"  # Paystack: not found yet
    paystack.set_paid(order.reference, 500_000)
    r = get_return(pg_client, host, order.reference)
    assert r.status_code == 200
    view = r.json()["order"]
    assert view["status"] == "paid" and view["paid_at"] is not None
    assert set(view) == {
        "reference",
        "status",
        "currency",
        "amount_minor",
        "discount_minor",
        "delivery_name",
        "delivery_fee_minor",
        "items",
        "created_at",
        "paid_at",
    }
    assert view["amount_minor"] == 500_000 and isinstance(view["amount_minor"], int)
    assert view["items"][0].keys() == {"name", "qty", "unit_amount_minor", "line_amount_minor"}
    assert r.headers["cache-control"] == "no-store"


def test_the_return_and_tracking_answers_carry_no_buyer_field(
    pg_client, db_session, shop, paystack
):
    """The reference is printed in emails that get forwarded, and it is all the return page needs:
    neither it nor a tracking link may answer with anything about who ordered."""
    tenant, site, host = shop
    order = make_order(db_session, tenant, site)
    paystack.set_paid(order.reference, order.amount_minor)
    returned = get_return(pg_client, host, order.reference)
    token = order_links.mint(db_session, reload(db_session, order))
    db_session.commit()
    secure = f"{host.split('.', 1)[0]}--secure.{host.split('.', 1)[1]}"
    tracked = pg_client.post(
        f"/api/v1/public/sites/{secure}/orders/track",
        json={"token": token},
        headers=renderer_headers(),
    )
    for answer in (returned, tracked):
        assert answer.status_code == 200, answer.text
        assert not [key for key in answer.json()["order"] if key.startswith("buyer")]
        for private in BUYER.values():
            assert private not in answer.text
        assert str(order.id) not in answer.text and str(tenant.id) not in answer.text


def test_a_reference_of_another_host_is_a_404(pg_client, db_session, shop, paystack):
    tenant, site, host = shop
    tenant_b, _, _, site_b = published_site(pg_client, db_session, name="Other Shop")
    set_keys(db_session, tenant_b)
    order = make_order(db_session, tenant, site)
    r = get_return(pg_client, host_of(site_b), order.reference)
    assert r.status_code == 404 and r.json()["error"]["code"] == "order_not_found"
    assert paystack.calls_to("/transaction/verify/") == [], "not even a look at Paystack"
    # identical to a reference that does not exist anywhere
    nothing = get_return(pg_client, host_of(site_b), "lo-" + "0" * 32)
    assert nothing.status_code == 404 and nothing.json() == r.json()


@pytest.mark.parametrize(
    "reference", ["", "x", "lo-" + "a" * 200, "../../etc/passwd", "lo-1 OR 1=1", "%00"]
)
def test_a_malformed_reference_is_a_404(pg_client, shop, reference):
    tenant, site, host = shop
    assert get_return(pg_client, host, reference).status_code == 404


def test_the_return_page_for_an_unknown_host_is_a_404(pg_client, db_session, shop):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site)
    assert get_return(pg_client, "nobody.sites.test", order.reference).status_code == 404


def test_the_return_page_needs_the_renderer_key(pg_client, db_session, shop):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site)
    r = pg_client.get(
        f"/api/v1/public/sites/{host}/checkout/return", params={"reference": order.reference}
    )
    assert r.status_code == 401


def test_the_return_page_still_works_after_the_site_goes_offline(
    pg_client, db_session, shop, paystack
):
    """The buyer already paid: they must still see their order if the owner unpublished meanwhile."""
    from uuid import UUID

    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, 500_000)
    db_session.get(Site, UUID(site["id"])).status = SiteStatus.DRAFT
    db_session.commit()
    assert get_return(pg_client, host, order.reference).json()["order"]["status"] == "paid"


def test_when_paystack_is_down_the_return_page_says_pending(pg_client, db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site)
    paystack.down = True
    r = get_return(pg_client, host, order.reference)
    assert r.status_code == 200 and r.json()["order"]["status"] == "pending"


def test_the_return_page_cannot_be_used_to_hammer_paystack(
    pg_client, db_session, shop, paystack, monkeypatch
):
    from app.core.config import settings

    tenant, site, host = shop
    monkeypatch.setattr(settings, "SITE_CHECKOUT_RETURN_MIN_INTERVAL_S", 60)
    order = make_order(db_session, tenant, site)
    for _ in range(5):
        assert get_return(pg_client, host, order.reference).status_code == 200
    assert len(paystack.calls_to("/transaction/verify/")) == 1


def test_the_return_page_is_limited_per_visitor(pg_client, db_session, shop, monkeypatch):
    from app.utils import http_rate_limiter as limiters

    tenant, site, host = shop
    order = make_order(db_session, tenant, site)
    monkeypatch.setattr(limiters.site_checkout_return_ip_limiter, "max_calls", 2)
    codes = [
        get_return(pg_client, host, order.reference, ip="203.0.113.9").status_code for _ in range(3)
    ]
    assert codes == [200, 200, 429]
    monkeypatch.setattr(limiters.site_checkout_return_ip_limiter, "max_calls", 100)


# --- the poller ----------------------------------------------------------------------------------------


NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def test_the_poller_pays_recent_orders_and_leaves_the_rest(db_session, shop, paystack):
    tenant, site, host = shop
    paying = make_order(
        db_session, tenant, site, amount_minor=500_000, created_at=NOW - timedelta(minutes=10)
    )
    waiting = make_order(db_session, tenant, site, created_at=NOW - timedelta(minutes=5))
    paystack.set_paid(paying.reference, 500_000)
    stats = orders.poll_pending(db_session, now=NOW)
    assert stats == {"checked": 2, "paid": 1, "expired": 0}
    assert reload(db_session, paying).status == OrderStatus.PAID
    assert reload(db_session, waiting).status == OrderStatus.PENDING


def test_the_poller_does_not_recheck_an_order_it_just_looked_at(db_session, shop, paystack):
    tenant, site, host = shop
    make_order(
        db_session,
        tenant,
        site,
        created_at=NOW - timedelta(minutes=5),
        last_checked_at=NOW - timedelta(seconds=30),
        next_check_at=NOW + timedelta(minutes=1),
    )
    assert orders.poll_pending(db_session, now=NOW)["checked"] == 0
    assert paystack.calls == []


def test_the_poller_expires_an_order_unpaid_after_24_hours(db_session, shop, paystack):
    tenant, site, host = shop
    old = make_order(db_session, tenant, site, created_at=NOW - timedelta(hours=24, minutes=1))
    stats = orders.poll_pending(db_session, now=NOW)
    assert stats["expired"] == 1
    done = reload(db_session, old)
    assert done.status == OrderStatus.EXPIRED and done.paid_at is None
    assert len(paystack.calls_to("/transaction/verify/")) == 1, "one last look before giving up"


def test_an_order_paid_late_is_paid_not_expired(db_session, shop, paystack):
    tenant, site, host = shop
    old = make_order(
        db_session, tenant, site, amount_minor=500_000, created_at=NOW - timedelta(hours=30)
    )
    paystack.set_paid(old.reference, 500_000)
    stats = orders.poll_pending(db_session, now=NOW)
    assert stats["paid"] == 1 and stats["expired"] == 0
    assert reload(db_session, old).status == OrderStatus.PAID


def test_an_expired_order_that_is_paid_afterwards_is_still_recorded(db_session, shop, paystack):
    """The buyer paid on a stale Paystack page after we gave up: the money must not go unnoticed."""
    tenant, site, host = shop
    old = make_order(
        db_session, tenant, site, amount_minor=500_000, created_at=NOW - timedelta(hours=30)
    )
    orders.poll_pending(db_session, now=NOW)
    assert reload(db_session, old).status == OrderStatus.EXPIRED
    paystack.set_paid(old.reference, 500_000)
    assert orders.verify_order(db_session, reload(db_session, old)).status == OrderStatus.PAID
    assert len(notices(db_session, tenant, "paid")) == 1


def test_the_poller_ignores_orders_that_are_already_settled(db_session, shop, paystack):
    tenant, site, host = shop
    for status in ("paid", "failed", "mismatch", "expired"):
        make_order(db_session, tenant, site, status=status, created_at=NOW - timedelta(hours=1))
    assert orders.poll_pending(db_session, now=NOW) == {"checked": 0, "paid": 0, "expired": 0}
    assert paystack.calls == []


def test_the_poller_is_bounded_per_run(db_session, shop, paystack):
    tenant, site, host = shop
    for i in range(5):
        make_order(db_session, tenant, site, created_at=NOW - timedelta(minutes=10 + i))
    assert orders.poll_pending(db_session, now=NOW, batch=3)["checked"] == 3


def test_a_paystack_outage_changes_nothing_for_the_poller(db_session, shop, paystack):
    tenant, site, host = shop
    old = make_order(db_session, tenant, site, created_at=NOW - timedelta(hours=30))
    paystack.down = True
    stats = orders.poll_pending(db_session, now=NOW)
    # an outage must never expire a sale: the last look failed, so the order waits for a look that works
    assert stats["expired"] == 0
    kept = reload(db_session, old)
    assert kept.status == OrderStatus.PENDING and kept.check_failed is True
    paystack.down = False
    paystack.set_paid(old.reference, 500_000)
    later = NOW + timedelta(hours=2)
    assert orders.poll_pending(db_session, now=later)["paid"] == 1
    assert reload(db_session, old).status == OrderStatus.PAID


def test_once_paystack_answers_again_an_unpaid_old_order_expires(db_session, shop, paystack):
    tenant, site, host = shop
    old = make_order(db_session, tenant, site, created_at=NOW - timedelta(hours=30))
    paystack.down = True
    orders.poll_pending(db_session, now=NOW)
    paystack.down = False  # answers 404 "not found": the buyer never reached Paystack
    assert orders.poll_pending(db_session, now=NOW + timedelta(hours=2))["expired"] == 1
    assert reload(db_session, old).status == OrderStatus.EXPIRED


def test_the_worker_registers_the_poll_every_two_minutes():
    from app.workers.site_builder import WorkerSettings, poll_site_orders

    job = next(c for c in WorkerSettings.cron_jobs if c.coroutine is poll_site_orders)
    assert job.minute == set(range(0, 60, 2))


# --- the webhook ---------------------------------------------------------------------------------------


def signed(secret: str, event: dict) -> tuple[bytes, dict]:
    raw = json.dumps(event, separators=(",", ":")).encode()
    sig = hmac.new(secret.encode(), raw, hashlib.sha512).hexdigest()
    return raw, {"x-paystack-signature": sig, "content-type": "application/json"}


def charge_success(reference: str, amount: int = 500_000) -> dict:
    return {
        "event": "charge.success",
        "data": {
            "id": 1,
            "status": "success",
            "reference": reference,
            "amount": amount,
            "currency": "NGN",
        },
    }


def test_a_correctly_signed_event_triggers_a_verify_and_pays(pg_client, db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, 500_000)
    raw, headers = signed(SECRET, charge_success(order.reference))
    r = pg_client.post(WEBHOOK, content=raw, headers=headers)
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert reload(db_session, order).status == OrderStatus.PAID
    assert len(paystack.calls_to("/transaction/verify/")) == 1


def test_the_webhook_is_never_trusted_for_paid_by_itself(pg_client, db_session, shop, paystack):
    """A correctly signed event that claims success, while Paystack's own verify says otherwise."""
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.verify[order.reference] = (
        200,
        verify_body(order.reference, 500_000, status="abandoned"),
    )
    raw, headers = signed(SECRET, charge_success(order.reference))
    assert pg_client.post(WEBHOOK, content=raw, headers=headers).status_code == 200
    done = reload(db_session, order)
    assert done.status == OrderStatus.PENDING and done.paid_at is None


def test_a_signed_event_with_the_wrong_amount_cannot_make_a_wrong_amount_paid(
    pg_client, db_session, shop, paystack
):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, 100)  # Paystack: only 1 naira taken
    raw, headers = signed(SECRET, charge_success(order.reference, amount=500_000))  # the event lies
    pg_client.post(WEBHOOK, content=raw, headers=headers)
    assert reload(db_session, order).status == OrderStatus.MISMATCH


@pytest.mark.parametrize("sig", [None, "", "deadbeef", "A" * 128])
def test_a_missing_or_wrong_signature_is_refused_and_verifies_nothing(
    pg_client, db_session, shop, paystack, sig
):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, 500_000)
    raw, headers = signed(SECRET, charge_success(order.reference))
    headers = {k: v for k, v in headers.items() if k != "x-paystack-signature"}
    if sig is not None:
        headers["x-paystack-signature"] = sig
    r = pg_client.post(WEBHOOK, content=raw, headers=headers)
    assert r.status_code == 200 and r.json() == {"status": "ignored"}
    assert paystack.calls_to("/transaction/verify/") == []
    assert reload(db_session, order).status == OrderStatus.PENDING


def test_a_signature_made_with_another_tenants_key_is_refused(
    pg_client, db_session, shop, paystack
):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, 500_000)
    raw, headers = signed(OTHER_SECRET, charge_success(order.reference))
    assert pg_client.post(WEBHOOK, content=raw, headers=headers).json() == {"status": "ignored"}
    assert reload(db_session, order).status == OrderStatus.PENDING


def test_a_body_changed_after_signing_is_refused(pg_client, db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    raw, headers = signed(SECRET, charge_success(order.reference, amount=500_000))
    tampered = raw.replace(b"500000", b"100")
    assert pg_client.post(WEBHOOK, content=tampered, headers=headers).json() == {
        "status": "ignored"
    }


def test_an_event_for_an_unknown_reference_is_quietly_ignored(pg_client, shop, paystack):
    raw, headers = signed(SECRET, charge_success("lo-" + "f" * 32))
    r = pg_client.post(WEBHOOK, content=raw, headers=headers)
    assert r.status_code == 200 and r.json() == {"status": "ignored"}
    assert paystack.calls == []


@pytest.mark.parametrize(
    "body", [b"", b"not json", b"[]", b'{"event":"charge.success"}', b'{"data":{"reference":5}}']
)
def test_junk_is_ignored_not_an_error(pg_client, shop, body):
    r = pg_client.post(WEBHOOK, content=body, headers={"content-type": "application/json"})
    assert r.status_code == 200 and r.json() == {"status": "ignored"}


def test_other_events_are_acknowledged_without_a_verify(pg_client, db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site)
    raw, headers = signed(
        SECRET, {"event": "transfer.success", "data": {"reference": order.reference}}
    )
    r = pg_client.post(WEBHOOK, content=raw, headers=headers)
    assert r.status_code == 200 and r.json() == {"status": "ignored"}
    assert paystack.calls == []


def test_a_replayed_event_pays_once(pg_client, db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, 500_000)
    raw, headers = signed(SECRET, charge_success(order.reference))
    for _ in range(3):
        assert pg_client.post(WEBHOOK, content=raw, headers=headers).status_code == 200
    assert len(notices(db_session, tenant, "paid")) == 1
    assert len(paystack.calls_to("/transaction/verify/")) == 1


def test_the_webhook_needs_no_renderer_key(pg_client, shop):
    """Paystack has no renderer key: the signature is the credential."""
    raw, headers = signed(SECRET, charge_success("lo-" + "e" * 32))
    assert pg_client.post(WEBHOOK, content=raw, headers=headers).status_code == 200


def test_the_signature_check_is_hmac_sha512_of_the_raw_body():
    raw = b'{"event":"charge.success"}'
    good = hmac.new(b"sk_test_abc", raw, hashlib.sha512).hexdigest()
    assert payments.signature_valid("sk_test_abc", raw, good)
    assert payments.signature_valid("sk_test_abc", raw, good.upper())
    assert not payments.signature_valid("sk_test_abc", raw + b" ", good)
    assert not payments.signature_valid("sk_test_abd", raw, good)
    assert not payments.signature_valid("sk_test_abc", raw, None)
    assert not payments.signature_valid("sk_test_abc", raw, hashlib.sha256(raw).hexdigest())


def test_the_webhook_url_is_in_the_settings_answer(pg_client, db_session):
    from tests.site_builder.conftest import new_tenant
    from tests.site_builder.commerce_helpers import PAY_URL

    _, _, headers = new_tenant(db_session, "professional")
    url = pg_client.get(PAY_URL, headers=headers).json()["data"]["webhook_url"]
    assert url.endswith("/api/v1/public/site-checkout/webhook")
    assert renderer_headers()  # (the helper stays importable for the renderer-side tests)


def test_a_bad_signature_and_an_unknown_reference_get_the_identical_answer(
    pg_client, db_session, shop, paystack
):
    """Nothing on the wire tells a caller whether a reference exists."""
    tenant, site, host = shop
    order = make_order(db_session, tenant, site)
    bad_raw, bad_headers = signed(OTHER_SECRET, charge_success(order.reference))
    unknown_raw, unknown_headers = signed(SECRET, charge_success("lo-" + "e" * 32))
    a = pg_client.post(WEBHOOK, content=bad_raw, headers=bad_headers)
    b = pg_client.post(WEBHOOK, content=unknown_raw, headers=unknown_headers)
    assert (a.status_code, a.json(), dict(a.headers).get("cache-control")) == (
        b.status_code,
        b.json(),
        dict(b.headers).get("cache-control"),
    )


# --- Paystack fees: the customer may be charged more than the price ---------------------------------------


def test_a_fee_passed_to_the_customer_still_pays_the_order(db_session, shop, paystack):
    """Fee pass-through: `amount` (charged) includes the fee, `requested_amount` is the price."""
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, 507_500, requested_amount=500_000)
    done = orders.verify_order(db_session, order)
    assert done.status == OrderStatus.PAID
    (notice,) = notices(db_session, tenant, "paid")
    assert notice.changes["metadata"]["charged_amount_minor"] == 507_500


@pytest.mark.parametrize(
    "charged, requested",
    [
        (507_500, 400_000),  # the price Paystack recorded is not ours
        (507_500, 600_000),
        (450_000, 500_000),  # charged less than the price
        (499_999, 500_000),
    ],
)
def test_a_requested_amount_that_is_not_ours_or_a_short_charge_is_a_mismatch(
    db_session, shop, paystack, charged, requested
):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, charged, requested_amount=requested)
    assert orders.verify_order(db_session, order).status == OrderStatus.MISMATCH


def test_without_a_requested_amount_the_charge_must_equal_the_price(db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    paystack.set_paid(order.reference, 507_500)  # no requested_amount: strict equality, as before
    assert orders.verify_order(db_session, order).status == OrderStatus.MISMATCH


@pytest.mark.parametrize("requested", ["500000", 5e5, True])
def test_an_unreadable_requested_amount_is_not_accepted(db_session, shop, paystack, requested):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000)
    body = verify_body(order.reference, 500_000)
    body["data"]["requested_amount"] = requested
    paystack.verify[order.reference] = (200, body)
    assert orders.verify_order(db_session, order).status == OrderStatus.PENDING


# --- the poller: backoff, fairness, keys that changed -----------------------------------------------------


@pytest.mark.parametrize(
    "attempts, minutes", [(1, 1), (2, 2), (3, 5), (4, 15), (5, 30), (6, 60), (40, 60)]
)
def test_the_backoff_schedule(attempts, minutes):
    assert orders.next_check_delay(attempts) == timedelta(minutes=minutes)


def test_each_look_moves_the_next_look_out(db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, created_at=NOW - timedelta(minutes=3))
    seen = []
    t = NOW
    for _ in range(4):
        orders.poll_pending(db_session, now=t)
        seen.append(reload(db_session, order).next_check_at - t)
        t = reload(db_session, order).next_check_at
    assert seen == [timedelta(minutes=m) for m in (1, 2, 5, 15)]


def test_an_order_is_not_looked_at_before_it_is_due(db_session, shop, paystack):
    tenant, site, host = shop
    make_order(
        db_session,
        tenant,
        site,
        created_at=NOW - timedelta(minutes=3),
        next_check_at=NOW + timedelta(minutes=10),
    )
    assert orders.poll_pending(db_session, now=NOW)["checked"] == 0
    assert orders.poll_pending(db_session, now=NOW + timedelta(minutes=11))["checked"] == 1


def make_other_shop(pg_client, db_session):
    tenant, user, headers, site = published_site(pg_client, db_session, name="Other Kitchen")
    set_keys(db_session, tenant)
    return tenant, site


def test_one_noisy_tenant_cannot_starve_the_others(pg_client, db_session, shop, paystack):
    from tests.site_builder.commerce_helpers import make_order as mk

    tenant, site, host = shop
    for i in range(12):  # a flood of old, never-looked-at orders on one shop
        mk(db_session, tenant, site, created_at=NOW - timedelta(hours=5, minutes=i))
    other = make_other_shop(pg_client, db_session)
    quiet = mk(db_session, other[0], other[1], created_at=NOW - timedelta(minutes=1))
    stats = orders.poll_pending(db_session, now=NOW, batch=5, per_tenant=3)
    assert stats["checked"] == 4  # 3 from the noisy shop, then the quiet one's single order
    assert reload(db_session, quiet).verify_attempts == 1
    paths = [c["path"] for c in paystack.calls_to("/transaction/verify/")]
    assert len(paths) == 4


def test_the_per_tenant_quota_applies_per_run(db_session, shop, paystack):
    tenant, site, host = shop
    for i in range(7):
        make_order(db_session, tenant, site, created_at=NOW - timedelta(minutes=10 + i))
    assert orders.poll_pending(db_session, now=NOW, per_tenant=3)["checked"] == 3
    assert orders.poll_pending(db_session, now=NOW, per_tenant=3)["checked"] == 3  # the next three


def test_swapped_keys_stop_the_poller_and_flag_the_order_instead_of_expiring_it(
    db_session, shop, paystack
):
    tenant, site, host = shop
    old = make_order(
        db_session,
        tenant,
        site,
        created_at=NOW - timedelta(hours=30),
        key_fingerprint=payments.key_fingerprint(SECRET),
    )
    set_keys(db_session, tenant, secret=OTHER_SECRET)  # the tenant rotated their key
    stats = orders.poll_pending(db_session, now=NOW)
    assert stats["expired"] == 0
    flagged = reload(db_session, old)
    assert flagged.status == OrderStatus.PENDING and flagged.status_note == "key_changed"
    assert paystack.calls_to("/transaction/verify/") == []  # never asked with the wrong key
    assert orders.poll_pending(db_session, now=NOW + timedelta(days=2))["checked"] == 0
    assert reload(db_session, old).status == OrderStatus.PENDING


def test_removed_keys_stop_the_poller_and_flag_the_order(db_session, shop, paystack):
    tenant, site, host = shop
    old = make_order(db_session, tenant, site, created_at=NOW - timedelta(hours=30))
    db_session.delete(db_session.get(SitePaymentSettings, tenant.id))
    db_session.commit()
    assert orders.poll_pending(db_session, now=NOW)["expired"] == 0
    assert reload(db_session, old).status_note == "keys_removed"


def test_an_order_started_with_the_current_key_is_checked_normally(db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(
        db_session,
        tenant,
        site,
        key_fingerprint=payments.key_fingerprint(SECRET),
        amount_minor=500_000,
    )
    paystack.set_paid(order.reference, 500_000)
    assert orders.verify_order(db_session, order).status == OrderStatus.PAID


def test_the_fingerprint_never_contains_the_key():
    tag = payments.key_fingerprint(SECRET)
    assert len(tag) == 16 and SECRET not in tag and SECRET[-4:] not in tag
    assert payments.key_fingerprint(SECRET) != payments.key_fingerprint(OTHER_SECRET)


def test_a_new_order_records_the_key_and_a_first_check_time(pg_client, db_session, shop, paystack):
    from tests.site_builder.commerce_helpers import checkout_body, make_offering, post_checkout

    tenant, site, host = shop
    rice = make_offering(db_session, tenant)
    post_checkout(pg_client, secure_host_of(site), checkout_body((rice, 1)))
    order = db_session.query(SiteOrder).filter_by(tenant_id=tenant.id).one()
    assert order.key_fingerprint == payments.key_fingerprint(SECRET)
    assert order.next_check_at is not None and order.visitor_hash


def test_the_owner_notice_says_when_it_was_a_test_payment(db_session, shop, paystack):
    tenant, site, host = shop
    order = make_order(db_session, tenant, site, amount_minor=500_000, mode="test")
    paystack.set_paid(order.reference, 500_000)
    orders.verify_order(db_session, order)
    (notice,) = notices(db_session, tenant, "paid")
    assert notice.changes["description"].startswith("[TEST] ")
    assert notice.changes["metadata"]["mode"] == "test"


def test_a_live_payment_notice_carries_no_test_label(db_session, shop, paystack):
    tenant, site, host = shop
    set_keys(db_session, tenant, mode=PaymentMode.LIVE, secret=LIVE_SECRET)
    order = make_order(db_session, tenant, site, amount_minor=500_000, mode="live")
    paystack.set_paid(order.reference, 500_000)
    orders.verify_order(db_session, order)
    (notice,) = notices(db_session, tenant, "paid")
    assert not notice.changes["description"].startswith("[TEST]")
