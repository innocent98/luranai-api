"""Deleting a website must not destroy the record of money: `site_orders` cascades from `sites`."""

import threading
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import Site, SiteRetiredSlug
from app.db.models.site_commerce import OrderStatus, SiteOrder
from app.db.models.tenant import Tenant
from app.site_builder import orders
from app.site_builder.errors import SiteError
from app.site_builder.service import SiteService
from tests.entitlements.helpers import make_tenant
from tests.site_builder.commerce_helpers import (
    _checkout_settings,  # noqa: F401  (autouse fixture)
    get_return,
    make_order,
)
from tests.site_builder.conftest import URL, create_site
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    host_of,
    public_api_settings,
    published_site,
)

RECENT = timedelta(minutes=5)


def _old() -> timedelta:
    return timedelta(hours=settings.SITE_CHECKOUT_PENDING_TTL_HOURS + 1)


@pytest.fixture
def shop(pg_client, db_session):
    """A site that was published (so it could take orders) and is now unpublished."""
    tenant, _, headers, site = published_site(pg_client, db_session)
    r = pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers)
    assert r.status_code == 200, r.text
    return tenant, headers, site


def _order(db, tenant, site, age=RECENT, mode="live", **fields):
    return make_order(db, tenant, site, mode=mode, created_at=datetime.now(UTC) - age, **fields)


@pytest.mark.parametrize(
    "status, note, old",
    [
        ("paid", None, True),
        ("mismatch", "amount_mismatch", True),
        ("pending", None, False),
        ("pending", None, True),  # the poller could not check it yet
        ("pending", "key_changed", True),  # nobody can tell whether it was paid
        ("pending", "keys_removed", True),
        ("failed", "reversed", True),  # the money arrived and was sent back
        ("failed", "failed", False),  # the buyer may still retry on Paystack's page
    ],
)
def test_a_site_with_money_on_record_cannot_be_deleted(
    pg_client, db_session, shop, status, note, old
):
    tenant, headers, site = shop
    order = _order(
        db_session, tenant, site, age=_old() if old else RECENT, status=status, status_note=note
    )
    order_id = order.id

    r = pg_client.delete(f"{URL}/{site['id']}", headers=headers)

    assert r.status_code == 409, r.text
    assert r.json() == {
        "code": "site_has_orders",
        "message": "This site has orders with a payment made or still in progress, "
        "so it cannot be deleted. You can keep it unpublished.",
    }
    db_session.expire_all()
    assert db_session.get(SiteOrder, order_id) is not None
    assert pg_client.get(f"{URL}/{site['id']}", headers=headers).status_code == 200


def test_the_buyers_return_page_still_works_after_a_refused_delete(pg_client, db_session, shop):
    tenant, headers, site = shop
    order = _order(db_session, tenant, site, status="paid")
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 409

    r = get_return(pg_client, host_of(site), order.reference)

    assert r.status_code == 200, r.text
    assert r.json()["order"]["status"] == "paid"


@pytest.mark.parametrize(
    "status, note, old, mode",
    [
        ("expired", "unpaid_after_ttl", True, "live"),
        ("failed", "init_failed", False, "live"),  # the buyer never got a payment link
        ("failed", "key_rejected", False, "live"),
        ("failed", "failed", True, "live"),
        ("paid", None, False, "test"),  # no money moved
        ("pending", None, False, "test"),
    ],
)
def test_orders_that_never_held_money_do_not_block_the_delete(
    pg_client, db_session, shop, status, note, old, mode
):
    tenant, headers, site = shop
    _order(
        db_session,
        tenant,
        site,
        age=_old() if old else RECENT,
        mode=mode,
        status=status,
        status_note=note,
    )

    r = pg_client.delete(f"{URL}/{site['id']}", headers=headers)

    assert r.status_code == 204, r.text


def test_another_sites_orders_do_not_block(pg_client, db_session, shop):
    tenant, headers, site = shop
    other = create_site(pg_client, headers, name="Second Shop")
    _order(db_session, tenant, site, status="paid")

    r = pg_client.delete(f"{URL}/{other['id']}", headers=headers)

    assert r.status_code == 204, r.text


def test_a_payment_being_recorded_is_waited_for_not_deleted(pg_engine):
    """Real concurrency on Postgres: a verify holds an `expired` order (dead, so it would not block)
    and is about to record it `paid` while the owner deletes the site."""
    setup, payer = Session(pg_engine), Session(pg_engine)
    tenant_id = None
    slug = f"race-{uuid4().hex[:8]}"
    try:
        tenant = make_tenant(setup, "professional")
        site = Site(tenant_id=tenant.id, name="Race Shop", slug=slug)
        setup.add(site)
        setup.commit()
        tenant_id, site_id = tenant.id, site.id
        order_id = make_order(setup, tenant, site, mode="live", status="expired").id

        locked = orders._locked(payer, payer.get(SiteOrder, order_id))
        locked.status = OrderStatus.PAID
        payer.flush()
        outcome = []

        def delete_the_site():
            with Session(pg_engine) as session:
                try:
                    SiteService(session).delete(tenant_id, site_id)
                    session.commit()
                    outcome.append("deleted")
                except SiteError as exc:
                    outcome.append(exc.code)

        deleting = threading.Thread(target=delete_the_site)
        deleting.start()
        deleting.join(timeout=1)
        assert deleting.is_alive(), outcome  # waiting on the payment
        payer.commit()
        deleting.join(timeout=10)

        assert outcome == ["site_has_orders"]
        setup.expire_all()
        assert setup.get(SiteOrder, order_id).status == OrderStatus.PAID
    finally:
        payer.close()  # releases the row if an assert above failed
        setup.rollback()
        if tenant_id is not None:
            setup.query(Tenant).filter(Tenant.id == tenant_id).delete()
        setup.query(SiteRetiredSlug).filter(SiteRetiredSlug.slug == slug).delete()
        setup.commit()
        setup.close()
