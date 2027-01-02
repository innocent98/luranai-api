"""Stock under real concurrency: separate connections, committed rows, Postgres row locks (the
harness of `test_site_shop_concurrency`)."""

import threading
import time
from uuid import uuid4

import pytest
from sqlalchemy import delete
from sqlalchemy.orm import sessionmaker

from app.db.models.audit import AuditLog
from app.db.models.offering import OfferingVariant
from app.db.models.site import Site
from app.db.models.site_commerce import OrderStatus, SiteOrder
from app.db.models.tenant import Tenant
from app.services.account_purge_service import AccountPurgeService
from app.services.offering_options import OfferingOptionsService
from app.services.offering_service import OfferingService
from app.site_builder import option_stock, orders
from tests.entitlements.helpers import make_tenant
from tests.site_builder.commerce_helpers import (
    _checkout_settings,  # noqa: F401  (autouse fixture)
    make_offering,
    make_order,
    paystack,  # noqa: F401  (fixture)
    set_keys,
)
from tests.site_builder.option_helpers import set_options
from tests.site_builder.test_site_shop_concurrency import (
    ORDER_LOCK,
    race,
    verify,
    waiting_on_locks,
)

VARIANT_LOCK = "SELECT id FROM offering_variants WHERE id = :id FOR UPDATE"


def paid_line(offering, variant_id, qty=1) -> dict:
    return {
        "offering_id": str(offering),
        "variant_id": variant_id,
        "name": "Shirt (L)",
        "qty": qty,
        "unit_amount_minor": 500_000,
        "line_amount_minor": 500_000 * qty,
    }


@pytest.fixture
def world(pg_engine):
    """A committed tenant with one item of two combinations, one left of each; removed afterwards."""
    factory = sessionmaker(bind=pg_engine)
    db = factory()
    tenant = make_tenant(db, "professional")
    site = Site(id=uuid4(), tenant_id=tenant.id, name="Race", slug=f"race-{uuid4().hex[:12]}")
    db.add(site)
    db.commit()
    set_keys(db, tenant)
    shirt = make_offering(db, tenant, name="Shirt", price=5000)
    ids = set_options(
        db,
        tenant,
        shirt,
        ("Size",),
        [{"values": [v], "price": 5000, "stock": 1} for v in ("L", "M")],
    )

    class World:
        pass

    w = World()
    w.factory, w.tenant_id, w.shirt_id = factory, tenant.id, shirt.id
    w.large, w.medium = ids[("L",)], ids[("M",)]
    db.refresh(tenant)
    db.refresh(site)
    w.tenant, w.site, w.db = tenant, site, db
    yield w
    db.close()
    clean = factory()
    clean.execute(delete(AuditLog).where(AuditLog.tenant_id == w.tenant_id))
    clean.execute(delete(Tenant).where(Tenant.id == w.tenant_id))
    clean.commit()
    clean.close()


def order_for(world, paystack, *lines) -> str:
    amount = sum(line["line_amount_minor"] for line in lines)
    order = make_order(
        world.db,
        world.tenant,
        world.site,
        reference=f"lo-{uuid4().hex}",
        amount_minor=amount,
        items=list(lines),
    )
    paystack.set_paid(order.reference, amount)
    return order.reference


def after(world):
    db = world.factory()
    try:
        stocks = {
            str(v.id): v.stock
            for v in db.query(OfferingVariant).filter_by(tenant_id=world.tenant_id)
        }
        rows = db.query(SiteOrder).filter_by(tenant_id=world.tenant_id).all()
        return stocks, {o.reference: (o.status, o.oversold) for o in rows}
    finally:
        db.close()


def save_options(world, variants):
    def call():
        db = world.factory()
        try:
            shirt = type("Item", (), {"id": world.shirt_id})
            tenant = type("Owner", (), {"id": world.tenant_id})
            return set_options(db, tenant, shirt, ("Size",), variants)
        finally:
            db.close()

    return call


def test_two_payments_for_the_last_one(pg_engine, world, paystack):
    first = order_for(world, paystack, paid_line(world.shirt_id, world.large))
    second = order_for(world, paystack, paid_line(world.shirt_id, world.large))
    results = race(
        pg_engine,
        VARIANT_LOCK,
        {"id": world.large},
        [verify(world, first), verify(world, second)],
    )
    assert results == [OrderStatus.PAID, OrderStatus.PAID], results
    stocks, rows = after(world)
    assert stocks[world.large] == 0
    # nobody's payment is lost; exactly one of the two is told apart
    assert sorted(oversold for _, oversold in rows.values()) == [False, True]


def test_two_orders_naming_the_combinations_in_opposite_orders(pg_engine, world, paystack):
    lines = [paid_line(world.shirt_id, i) for i in (world.large, world.medium)]
    first = order_for(world, paystack, *lines)
    second = order_for(world, paystack, *reversed(lines))
    results = race(
        pg_engine,
        VARIANT_LOCK,
        {"id": max(world.large, world.medium)},
        [verify(world, first), verify(world, second)],
    )
    assert results == [OrderStatus.PAID, OrderStatus.PAID], results
    stocks, _ = after(world)
    assert set(stocks.values()) == {0}


def test_two_verifies_of_one_order_take_the_stock_once(pg_engine, world, paystack):
    reference = order_for(world, paystack, paid_line(world.shirt_id, world.large))
    results = race(
        pg_engine,
        ORDER_LOCK,
        {"ref": reference},
        [verify(world, reference), verify(world, reference)],
    )
    assert results == [OrderStatus.PAID, OrderStatus.PAID], results
    stocks, rows = after(world)
    assert stocks[world.large] == 0 and rows[reference] == (OrderStatus.PAID, False)


@pytest.mark.parametrize("payment_first", [True, False])
def test_a_save_without_stock_never_puts_back_what_a_payment_took(
    pg_engine, world, paystack, payment_first
):
    reference = order_for(world, paystack, paid_line(world.shirt_id, world.large))
    callers = [
        verify(world, reference),
        save_options(world, [{"values": ["L"], "price": 7000}, {"values": ["M"], "price": 5000}]),
    ]
    results = race(  # both need the large one: whoever queues first goes first
        pg_engine,
        VARIANT_LOCK,
        {"id": world.large},
        callers if payment_first else callers[::-1],
    )
    assert not any(isinstance(r, BaseException) for r in results), results
    stocks, rows = after(world)
    assert stocks == {world.large: 0, world.medium: 1}
    assert rows[reference] == (OrderStatus.PAID, False)
    assert orders.get_by_reference(world.db, reference).amount_minor == 500_000


def test_deleting_the_item_while_its_options_are_being_saved(pg_engine, world, monkeypatch):
    """Both take the item row before its combinations, so one waits for the other: no deadlock."""
    holding, carry_on = threading.Event(), threading.Event()
    check = OfferingOptionsService._check_tenant_limit

    def pause(self, item, adding):
        holding.set()  # the save holds the item row and has not asked for the combinations yet
        assert carry_on.wait(20)
        check(self, item, adding)

    monkeypatch.setattr(OfferingOptionsService, "_check_tenant_limit", pause)
    results = {}

    def delete_item():
        db = world.factory()
        try:
            OfferingService(db).hard_delete(world.tenant_id, world.shirt_id)
        finally:
            db.close()

    def run(name, call):
        try:
            results[name] = call()
        except BaseException as exc:  # noqa: BLE001 - reported to the test thread
            results[name] = exc

    save = save_options(world, [{"values": ["L"], "price": 7000}])
    saver = threading.Thread(target=run, args=("save", save))
    deleter = threading.Thread(target=run, args=("delete", delete_item))
    saver.start()
    assert holding.wait(20), results
    deleter.start()
    deadline = time.monotonic() + 20
    while waiting_on_locks(pg_engine) < 1:
        assert time.monotonic() < deadline, f"the delete never blocked: {results}"
        time.sleep(0.05)
    carry_on.set()
    saver.join(timeout=30)
    deleter.join(timeout=30)
    assert not any(isinstance(r, BaseException) for r in results.values()), results
    stocks, _ = after(world)
    assert stocks == {}


def test_purging_the_account_while_a_payment_is_confirmed(pg_engine, world, paystack, monkeypatch):
    """The purge takes the orders before the combinations, as the paid step does: no deadlock."""
    reference = order_for(world, paystack, paid_line(world.shirt_id, world.large))
    holding, carry_on = threading.Event(), threading.Event()
    take = option_stock.take

    def pause(db, tenant_id, items):
        holding.set()  # the order row is locked and the combinations are not asked for yet
        assert carry_on.wait(20)
        return take(db, tenant_id, items)

    monkeypatch.setattr(option_stock, "take", pause)
    results = {}

    def purge():
        db = world.factory()
        try:
            AccountPurgeService(db).purge_tenant(world.tenant_id)
        finally:
            db.close()

    def run(name, call):
        try:
            results[name] = call()
        except BaseException as exc:  # noqa: BLE001 - reported to the test thread
            results[name] = exc

    payer = threading.Thread(target=run, args=("verify", verify(world, reference)))
    purger = threading.Thread(target=run, args=("purge", purge))
    payer.start()
    assert holding.wait(20), results
    purger.start()
    deadline = time.monotonic() + 20
    while waiting_on_locks(pg_engine) < 1:
        assert time.monotonic() < deadline, f"the purge never blocked: {results}"
        time.sleep(0.05)
    carry_on.set()
    payer.join(timeout=30)
    purger.join(timeout=30)
    assert not any(isinstance(r, BaseException) for r in results.values()), results
    assert results["verify"] == OrderStatus.PAID
    assert after(world) == ({}, {})
