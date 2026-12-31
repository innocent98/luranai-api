"""Slice B under real concurrency: separate connections, committed rows, Postgres row locks.

Each race is made deterministic: a third connection holds the contested row lock, the callers are
started one at a time until each is waiting on a lock (so they queue in the order listed), then it lets
go.
"""

import threading
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.orm import sessionmaker

from app.db.models.audit import AuditLog
from app.db.models.site import Site
from app.db.models.site_commerce import OrderStatus, SiteDiscountCode, SiteOrder
from app.db.models.tenant import Tenant
from app.site_builder import orders
from app.site_builder.public_errors import PublicApiError
from tests.entitlements.helpers import make_tenant
from tests.site_builder.commerce_helpers import (
    BUYER,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    make_code,
    make_offering,
    make_order,
    paystack,  # noqa: F401  (fixture)
    set_keys,
)


@pytest.fixture
def world(pg_engine):
    """A committed tenant, site, keys, offering and one-use code; all removed afterwards."""
    factory = sessionmaker(bind=pg_engine)
    db = factory()
    tenant = make_tenant(db, "professional")
    site = Site(id=uuid4(), tenant_id=tenant.id, name="Race", slug=f"race-{uuid4().hex[:12]}")
    db.add(site)
    db.commit()
    set_keys(db, tenant)
    rice = make_offering(db, tenant, price=2500)
    code = make_code(db, tenant, "ONCE", max_uses=1)

    class World:
        pass

    w = World()
    w.factory, w.tenant_id, w.site_id, w.code_id, w.rice_id = (
        factory,
        tenant.id,
        site.id,
        code.id,
        rice.id,
    )
    w.tenant, w.site, w.db = tenant, site, db
    # attributes stay readable after commit, across threads
    db.refresh(tenant)
    db.refresh(site)
    db.refresh(code)
    w.code = code
    yield w
    db.close()
    clean = factory()
    clean.execute(delete(AuditLog).where(AuditLog.tenant_id == w.tenant_id))
    clean.execute(delete(Tenant).where(Tenant.id == w.tenant_id))
    clean.commit()
    clean.close()


def waiting_on_locks(engine) -> int:
    with engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )
        ).scalar_one()


def race(pg_engine, lock_sql: str, params: dict, callers: list):
    """Hold `lock_sql`'s row, queue every caller behind it, then release. Returns their results."""
    results: list = [None] * len(callers)

    def run(n, call):
        try:
            results[n] = call()
        except BaseException as exc:  # noqa: BLE001 - reported to the test thread
            results[n] = exc

    holder = pg_engine.connect()
    held = holder.begin()
    holder.execute(text(lock_sql), params)
    threads = [threading.Thread(target=run, args=(n, c)) for n, c in enumerate(callers)]
    try:
        for queued, t in enumerate(threads, start=1):
            t.start()
            deadline = time.monotonic() + 20
            while waiting_on_locks(pg_engine) < queued:
                assert time.monotonic() < deadline, f"a caller never blocked: {results}"
                time.sleep(0.05)
    finally:
        held.rollback()
        holder.close()
        for t in threads:
            t.join(timeout=30)
    assert not any(t.is_alive() for t in threads), "a caller never finished (deadlock?)"
    return results


def checkout(world, visitor: str, idempotency: str | None = None):
    def call():
        db = world.factory()
        try:
            site = db.get(Site, world.site_id)
            body = {
                "items": [{"offering_id": str(world.rice_id), "qty": 1}],
                "buyer": BUYER,
                "discount_code": "ONCE",
            }
            return orders.create_checkout(db, site, "race.example", body, visitor, idempotency)
        finally:
            db.close()

    return call


def verify(world, reference: str):
    def call():
        db = world.factory()
        try:
            return orders.verify_order(db, orders.get_by_reference(db, reference)).status
        finally:
            db.close()

    return call


def state(world):
    db = world.factory()
    try:
        used = db.get(SiteDiscountCode, world.code_id).used_count
        rows = db.execute(select(SiteOrder).where(SiteOrder.tenant_id == world.tenant_id)).scalars()
        return used, list(rows)
    finally:
        db.close()


CODE_LOCK = "SELECT id FROM site_discount_codes WHERE id = :id FOR UPDATE"
ORDER_LOCK = "SELECT id FROM site_orders WHERE reference = :ref FOR UPDATE"


@pytest.mark.parametrize("key", [None, "one-key-hash"])
def test_two_buyers_cannot_both_take_the_last_use(pg_engine, world, paystack, key):
    results = race(
        pg_engine,
        CODE_LOCK,
        {"id": world.code_id},
        [checkout(world, "visitor-a", key), checkout(world, "visitor-b", key)],
    )
    refusals = [r for r in results if isinstance(r, PublicApiError)]
    assert [r.code for r in refusals] == ["invalid_discount_code"], results
    _, rows = state(world)
    assert [o.discount_code for o in rows] == ["ONCE"]
    assert len(paystack.calls_to("/transaction/initialize")) == 1


def test_a_simultaneous_double_click_on_the_last_use_is_one_order(pg_engine, world, paystack):
    results = race(
        pg_engine,
        CODE_LOCK,
        {"id": world.code_id},
        [
            checkout(world, "visitor-a", "one-key-hash"),
            checkout(world, "visitor-a", "one-key-hash"),
        ],
    )
    first, second = results
    assert not isinstance(first, BaseException), results
    reference = first[0]["reference"]
    # the second gets the same payment, or is told to wait while the first is still being set up
    if isinstance(second, PublicApiError):
        assert second.code == "checkout_in_progress", results
    else:
        assert second[0]["reference"] == reference and second[1] is True, results
    _, rows = state(world)
    assert [o.reference for o in rows] == [reference]
    assert len(paystack.calls_to("/transaction/initialize")) == 1


def test_the_visitor_limit_is_checked_again_under_the_lock(pg_engine, world, paystack):
    """Both requests pass the first look (one hold); only one may make the visitor's second."""
    order = make_order(
        world.db, world.tenant, world.site, reference=f"lo-{uuid4().hex}", visitor_hash="visitor-a"
    )
    order.discount_code_id = world.code_id
    world.code.max_uses = 20  # a visitor's limit stays 2
    world.db.commit()
    results = race(
        pg_engine,
        CODE_LOCK,
        {"id": world.code_id},
        [checkout(world, "visitor-a"), checkout(world, "visitor-a")],
    )
    refusals = [r for r in results if isinstance(r, PublicApiError)]
    assert [r.code for r in refusals] == ["invalid_discount_code"], results
    _, rows = state(world)
    assert len(rows) == 2


def test_two_verifies_of_one_order_count_one_use(pg_engine, world, paystack):
    order = make_order(world.db, world.tenant, world.site, reference=f"lo-{uuid4().hex}")
    order.discount_code_id = world.code_id
    world.db.commit()
    reference = order.reference
    paystack.set_paid(reference, 500_000)
    results = race(
        pg_engine,
        ORDER_LOCK,
        {"ref": reference},
        [verify(world, reference), verify(world, reference)],
    )
    assert results == [OrderStatus.PAID, OrderStatus.PAID], results
    used, _ = state(world)
    assert used == 1


def test_two_orders_paid_at_once_are_both_counted(pg_engine, world, paystack):
    references = []
    for _ in range(2):
        order = make_order(world.db, world.tenant, world.site, reference=f"lo-{uuid4().hex}")
        order.discount_code_id = world.code_id
        world.db.commit()
        references.append(order.reference)
        paystack.set_paid(order.reference, 500_000)
    results = race(
        pg_engine, CODE_LOCK, {"id": world.code_id}, [verify(world, r) for r in references]
    )
    assert results == [OrderStatus.PAID, OrderStatus.PAID], results
    used, _ = state(world)
    assert used == 2


def test_a_checkout_that_waited_behind_a_payment_sees_the_new_count(pg_engine, world, paystack):
    """The pending order is past its hold, so the second buyer passes the first look; the payment then
    takes the lock first and the locked recheck must refuse them."""
    order = make_order(
        world.db,
        world.tenant,
        world.site,
        reference=f"lo-{uuid4().hex}",
        created_at=datetime.now(UTC) - timedelta(hours=30),
    )
    order.discount_code_id = world.code_id
    world.db.commit()
    reference = order.reference
    paystack.set_paid(reference, 500_000)
    results = race(
        pg_engine,
        CODE_LOCK,
        {"id": world.code_id},
        [verify(world, reference), checkout(world, "visitor-c")],
    )
    assert results[0] == OrderStatus.PAID, results
    assert isinstance(results[1], PublicApiError), results
    assert results[1].code == "invalid_discount_code"
    used, rows = state(world)
    assert used == 1 and len(rows) == 1
