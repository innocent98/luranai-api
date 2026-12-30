"""Deleting a website must not destroy the record of money: `site_orders` cascades from `sites`."""

from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import settings
from app.db.models.site_commerce import SiteOrder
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
