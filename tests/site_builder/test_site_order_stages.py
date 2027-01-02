"""Slice C: an order's stage. The paid step sets `received` and queues two emails; the owner moves a
paid order forward (or cancels it), and every move queues one."""

import csv
import io
import threading
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.orm import sessionmaker

from app.db.models.audit import AuditLog
from app.db.models.site import Site
from app.db.models.site_commerce import (
    OrderStage,
    OrderStatus,
    SiteOrder,
    SiteOrderEmail,
)
from app.db.models.tenant import Tenant
from app.db.models.user import UserRole
from app.site_builder import orders
from app.site_builder.errors import SiteError
from tests.entitlements.helpers import make_tenant, make_user
from tests.site_builder.commerce_helpers import (
    ORDERS_URL,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    make_code,
    make_order,
    paystack,  # noqa: F401  (fixture)
    set_keys,
)
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    public_api_settings,
    published_site,
)
from tests.site_builder.test_site_shop_concurrency import race

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


@pytest.fixture
def owner(pg_client, db_session):
    tenant, user, headers, site = published_site(pg_client, db_session)
    return tenant, user, headers, site


def queued(db, order_id) -> list[str]:
    rows = db.execute(
        select(SiteOrderEmail.kind).where(SiteOrderEmail.order_id == order_id)
    ).scalars()
    return sorted(kind.value for kind in rows)


def move(client, headers, order_id, stage):
    return client.post(f"{ORDERS_URL}/{order_id}/stage", json={"stage": stage}, headers=headers)


def paid_order(db, tenant, site, **kw):
    kw.setdefault("status", "paid")
    kw.setdefault("paid_at", NOW)
    return make_order(db, tenant, site, **kw)


# --- the paid step ------------------------------------------------------------------------------------


def test_paid_step_sets_received_and_queues_two_once(pg_client, db_session, owner, paystack):
    tenant, _, headers, site = owner
    set_keys(db_session, tenant)
    order = make_order(db_session, tenant, site)
    paystack.set_paid(order.reference, order.amount_minor)

    for _ in range(3):  # webhook, return page and poller all verify the same order
        orders.verify_order(db_session, order, now=NOW)

    db_session.refresh(order)
    assert order.status == OrderStatus.PAID
    assert order.stage == OrderStage.RECEIVED and order.stage_updated_at == NOW
    assert queued(db_session, order.id) == ["paid_buyer", "paid_owner"]
    rows = db_session.execute(
        select(SiteOrderEmail).where(SiteOrderEmail.order_id == order.id)
    ).scalars()
    for row in rows:
        assert row.status.value == "queued" and row.attempts == 0 and row.claimed_at is None
        assert row.tenant_id == tenant.id and str(row.site_id) == site["id"]
    body = pg_client.get(f"{ORDERS_URL}/{order.id}", headers=headers).json()["data"]
    assert body["stage"] == "received" and body["stage_updated_at"] == NOW.isoformat()


def test_unpaid_and_mismatch_cannot_move(pg_client, db_session, owner, paystack):
    tenant, _, headers, site = owner
    set_keys(db_session, tenant)
    short = make_order(db_session, tenant, site)
    paystack.set_paid(short.reference, short.amount_minor - 1)
    orders.verify_order(db_session, short, now=NOW)
    assert short.status == OrderStatus.MISMATCH
    assert short.stage is None and queued(db_session, short.id) == []

    others = [make_order(db_session, tenant, site, status=s) for s in ("pending", "expired")]
    for order in [short, *others]:
        r = move(pg_client, headers, order.id, "packed")
        assert r.status_code == 409, r.text
        assert r.json()["code"] == "order_not_paid"
        body = pg_client.get(f"{ORDERS_URL}/{order.id}", headers=headers).json()["data"]
        assert body["stage"] is None and body["stage_updated_at"] is None
        assert queued(db_session, order.id) == []


# --- the owner moves it -------------------------------------------------------------------------------


def test_forward_only_and_cancel(pg_client, db_session, owner):
    tenant, user, headers, site = owner
    order = paid_order(db_session, tenant, site, stage="received", stage_updated_at=NOW)

    r = move(pg_client, headers, order.id, "shipped")  # skipping ahead is allowed
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["id"] == str(order.id) and data["stage"] == "shipped"
    assert data["stage_updated_at"] != NOW.isoformat()

    r = move(pg_client, headers, order.id, "packed")
    assert r.status_code == 409 and r.json()["code"] == "stage_not_forward"
    assert move(pg_client, headers, order.id, "delivered").status_code == 200
    for stage in ("cancelled", "packed", "shipped"):
        r = move(pg_client, headers, order.id, stage)
        assert r.status_code == 409 and r.json()["code"] == "order_closed", r.text

    other = paid_order(db_session, tenant, site, stage="packed", stage_updated_at=NOW)
    assert move(pg_client, headers, other.id, "cancelled").status_code == 200
    r = move(pg_client, headers, other.id, "delivered")
    assert r.status_code == 409 and r.json()["code"] == "order_closed"

    assert queued(db_session, order.id) == ["delivered", "shipped"]
    assert queued(db_session, other.id) == ["cancelled"]
    audits = db_session.execute(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id, AuditLog.action == "site_order_stage_changed"
        )
    ).scalars()
    rows = list(audits)
    assert len(rows) == 3
    assert {a.user_id for a in rows} == {user.id}
    assert {a.resource_id for a in rows} == {order.id, other.id}


def test_same_stage_queues_nothing(pg_client, db_session, owner):
    tenant, _, headers, site = owner
    order = paid_order(db_session, tenant, site, stage="received", stage_updated_at=NOW)
    first = move(pg_client, headers, order.id, "packed").json()["data"]
    again = move(pg_client, headers, order.id, "packed")
    assert again.status_code == 200, again.text
    assert again.json()["data"]["stage_updated_at"] == first["stage_updated_at"]
    assert queued(db_session, order.id) == ["packed"]
    # a closed order asked for the stage it is in is the same answer, not a refusal
    assert move(pg_client, headers, order.id, "cancelled").status_code == 200
    assert move(pg_client, headers, order.id, "cancelled").status_code == 200
    assert queued(db_session, order.id) == ["cancelled", "packed"]
    assert (
        db_session.query(AuditLog)
        .filter_by(tenant_id=tenant.id, action="site_order_stage_changed")
        .count()
        == 2
    )


def test_paid_with_no_stage_reads_received(pg_client, db_session, owner):
    """An old container may mark an order paid between the migration and the restart."""
    tenant, _, headers, site = owner
    order = paid_order(db_session, tenant, site)
    assert order.stage is None
    body = pg_client.get(f"{ORDERS_URL}/{order.id}", headers=headers).json()["data"]
    assert body["stage"] == "received" and body["stage_updated_at"] == NOW.isoformat()
    listed = pg_client.get(ORDERS_URL, headers=headers).json()["data"][0]
    assert listed["stage"] == "received"
    r = move(pg_client, headers, order.id, "packed")
    assert r.status_code == 200 and r.json()["data"]["stage"] == "packed"
    assert queued(db_session, order.id) == ["packed"]


def test_the_csv_ends_with_the_stage(pg_client, db_session, owner):
    tenant, _, headers, site = owner
    paid_order(db_session, tenant, site, stage="shipped", stage_updated_at=NOW, created_at=NOW)
    make_order(db_session, tenant, site)
    text_ = pg_client.get(f"{ORDERS_URL}/export.csv", headers=headers).text
    header, *rows = list(csv.reader(io.StringIO(text_)))
    assert header[-2:] == ["stage", "oversold"]  # new columns are added at the end
    assert sorted(row[-2] for row in rows) == ["", "shipped"]


def test_other_tenant_404(pg_client, db_session, owner):
    tenant, _, headers, site = owner
    other_tenant, _, other_headers, other_site = published_site(pg_client, db_session, name="Rival")
    theirs = paid_order(db_session, other_tenant, other_site)
    for order_id in (theirs.id, uuid4()):
        r = move(pg_client, headers, order_id, "cancelled")
        assert r.status_code == 404, r.text
        assert r.json() == {"code": "order_not_found", "message": "Order not found"}
    db_session.refresh(theirs)
    assert theirs.stage is None and queued(db_session, theirs.id) == []
    assert move(pg_client, other_headers, theirs.id, "packed").status_code == 200


def test_only_an_admin_moves_and_no_plan_or_switch_stops_them(
    pg_client, db_session, owner, monkeypatch
):
    from app.core.config import settings

    tenant, _, headers, site = owner
    order = paid_order(db_session, tenant, site)
    for role in (UserRole.SUPPORT_AGENT, UserRole.VIEWER):
        _, staff = make_user(db_session, tenant, role=role)
        assert move(pg_client, staff, order.id, "packed").status_code == 403
    assert move(pg_client, {}, order.id, "packed").status_code in (401, 403)
    assert queued(db_session, order.id) == []
    # money was taken: a lapsed plan or a switched-off builder must not stop fulfilment
    tenant.subscription_tier = "free"
    db_session.commit()
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    assert move(pg_client, headers, order.id, "packed").status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"stage": "received"},
        {"stage": "SECRET-VALUE"},
        {"stage": "packed", "note": "SECRET-VALUE"},
        {"stage": 3},
        ["SECRET-VALUE"],
    ],
)
def test_a_bad_body_is_422_and_nothing_is_echoed(pg_client, db_session, owner, body):
    tenant, _, headers, site = owner
    order = paid_order(db_session, tenant, site)
    r = pg_client.post(f"{ORDERS_URL}/{order.id}/stage", json=body, headers=headers)
    assert r.status_code == 422, r.text
    assert r.json() == {
        "code": "invalid_request",
        "message": "Send stage as one of packed, shipped, delivered or cancelled.",
    }


# --- real concurrency ---------------------------------------------------------------------------------


@pytest.fixture
def world(pg_engine):
    """A committed tenant, site and keys on separate connections; all removed afterwards."""
    factory = sessionmaker(bind=pg_engine)
    db = factory()
    tenant = make_tenant(db, "professional")
    site = Site(id=uuid4(), tenant_id=tenant.id, name="Race", slug=f"race-{uuid4().hex[:12]}")
    db.add(site)
    db.commit()
    set_keys(db, tenant)
    db.refresh(tenant)
    db.refresh(site)

    class World:
        pass

    w = World()
    w.factory, w.db, w.tenant, w.site = factory, db, tenant, site
    w.tenant_id, w.site_id = tenant.id, site.id
    yield w
    db.close()
    clean = factory()
    clean.execute(delete(AuditLog).where(AuditLog.tenant_id == w.tenant_id))
    clean.execute(delete(Tenant).where(Tenant.id == w.tenant_id))
    clean.commit()
    clean.close()


def stage_call(world, order_id, stage: str):
    def call():
        db = world.factory()
        try:
            order, left = orders.set_stage(db, world.tenant_id, order_id, OrderStage(stage))
            return order.stage.value, left is not None
        except SiteError as exc:
            return exc.status_code, exc.code
        finally:
            db.close()

    return call


def test_two_moves_race_one_wins(pg_engine, world):
    order = make_order(world.db, world.tenant, world.site, status="paid", paid_at=NOW)
    order_id = order.id
    world.db.commit()
    lock = "SELECT id FROM site_orders WHERE id = :id FOR UPDATE"
    results = race(
        pg_engine,
        lock,
        {"id": order_id},
        [stage_call(world, order_id, "delivered"), stage_call(world, order_id, "cancelled")],
    )
    closed = (409, "order_closed")
    assert results in ([("delivered", True), closed], [closed, ("cancelled", True)]), results
    with world.factory() as db:
        won = db.get(SiteOrder, order_id).stage.value
        assert queued(db, order_id) == [won]

    # a double click on the same button: both are answered, one email is queued
    second = make_order(world.db, world.tenant, world.site, status="paid", paid_at=NOW)
    second_id = second.id
    world.db.commit()
    results = race(
        pg_engine,
        lock,
        {"id": second_id},
        [stage_call(world, second_id, "packed"), stage_call(world, second_id, "packed")],
    )
    assert sorted(results) == [("packed", False), ("packed", True)], results
    with world.factory() as db:
        assert queued(db, second_id) == ["packed"]


def test_paid_step_does_not_wait_on_a_locked_site(pg_engine, world, paystack):
    """A site delete holds the site row and then locks its orders. A paid step that needed the site
    row (a foreign key to `sites`, or a second update of the order row) would deadlock with it."""
    code = make_code(world.db, world.tenant, "ONCE", max_uses=5)
    order = make_order(world.db, world.tenant, world.site)
    order.discount_code_id = code.id  # the path that flushes in the middle of the paid step
    world.db.commit()
    order_id = order.id
    paystack.set_paid(order.reference, order.amount_minor)
    world.db.commit()
    result: list = []

    def verify():
        db = world.factory()
        try:
            db.execute(text("SET lock_timeout = '3s'"))
            orders.verify_order(db, db.get(SiteOrder, order_id))
            result.append(db.get(SiteOrder, order_id).status)
        except BaseException as exc:  # noqa: BLE001 - reported to the test thread
            result.append(exc)
        finally:
            db.close()

    holder = pg_engine.connect()
    held = holder.begin()
    holder.execute(text("SELECT id FROM sites WHERE id = :id FOR UPDATE"), {"id": world.site_id})
    thread = threading.Thread(target=verify)
    try:
        thread.start()
        thread.join(timeout=10)
        assert not thread.is_alive(), "the paid step waited on the site row"
    finally:
        held.rollback()
        holder.close()
        thread.join(timeout=30)
    assert result == [OrderStatus.PAID], result
    with world.factory() as db:
        assert queued(db, order_id) == ["paid_buyer", "paid_owner"]
        assert db.get(SiteOrder, order_id).stage == OrderStage.RECEIVED
