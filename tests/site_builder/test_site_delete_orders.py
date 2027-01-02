"""Deleting a website must not destroy the record of money: `site_orders` cascades from `sites`."""

import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.db.models.site import Site, SiteRetiredSlug
from app.db.models.site_commerce import (
    OrderStatus,
    SiteAccount,
    SiteLoginLink,
    SiteOrder,
    SiteSession,
)
from app.db.models.tenant import Tenant
from app.site_builder import buyer_signin, orders
from app.site_builder.errors import SiteError
from app.site_builder.public_errors import PublicApiError
from app.site_builder.service import SiteService
from tests.entitlements.helpers import make_tenant
from tests.site_builder.buyer_helpers import PEPPER, make_link, new_shop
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

MESSAGE = (
    "This site has orders with a payment made, in progress or recently attempted, "
    "so it cannot be deleted. You can keep it unpublished."
)


@pytest.fixture
def shop(pg_client, db_session):
    """A site that was published (so it could take orders) and is now unpublished."""
    tenant, _, headers, site = published_site(pg_client, db_session)
    r = pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers)
    assert r.status_code == 200, r.text
    return tenant, headers, site


def _order(db, tenant, site, *, days=0, looked=None, mode="live", **fields):
    """An order made `days` ago, last checked with Paystack `looked` days ago (None: never)."""
    now = datetime.now(UTC)
    return make_order(
        db,
        tenant,
        site,
        mode=mode,
        created_at=now - timedelta(days=days, minutes=5),
        last_checked_at=None if looked is None else now - timedelta(days=looked, minutes=5),
        **fields,
    )


@pytest.mark.parametrize(
    "status, note, days, looked",
    [
        ("paid", None, 400, None),
        ("mismatch", "amount_mismatch", 400, None),
        ("failed", "reversed", 400, 400),  # the money arrived and was sent back
        ("failed", "a_note_added_later", 400, 400),  # unknown: keep it
        ("pending", None, 0, None),
        ("pending", None, 400, 400),  # still being checked, however old
        ("pending", "key_changed", 6, None),
        ("pending", "keys_removed", 6, None),
        ("failed", "failed", 6, None),  # declined: the buyer may still pay
        ("expired", "unpaid_after_ttl", 6, None),
        # the seven days run from the last look, not from the checkout
        ("expired", "unpaid_after_ttl", 30, 1),
        ("failed", "failed", 30, 1),
        ("pending", "key_changed", 30, 1),
    ],
)
def test_a_site_with_money_on_record_cannot_be_deleted(
    pg_client, db_session, shop, status, note, days, looked
):
    tenant, headers, site = shop
    order = _order(
        db_session, tenant, site, days=days, looked=looked, status=status, status_note=note
    )
    order_id = order.id

    r = pg_client.delete(f"{URL}/{site['id']}", headers=headers)

    assert r.status_code == 409, r.text
    assert r.json() == {"code": "site_has_orders", "message": MESSAGE}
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
    "status, note, days, looked, mode",
    [
        ("expired", "unpaid_after_ttl", 8, None, "live"),
        ("expired", "unpaid_after_ttl", 30, 8, "live"),
        ("failed", "failed", 8, None, "live"),
        ("pending", "key_changed", 8, None, "live"),
        ("pending", "keys_removed", 30, 8, "live"),
        ("failed", "init_failed", 0, None, "live"),  # the buyer never got a payment link
        ("failed", "key_rejected", 0, None, "live"),
        ("paid", None, 0, None, "test"),  # no money moved
        ("pending", None, 0, None, "test"),
        ("expired", "unpaid_after_ttl", 0, None, "test"),
    ],
)
def test_orders_that_hold_no_money_do_not_block_the_delete(
    pg_client, db_session, shop, status, note, days, looked, mode
):
    tenant, headers, site = shop
    _order(
        db_session,
        tenant,
        site,
        days=days,
        looked=looked,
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
    """Real concurrency on Postgres: a verify holds an `expired` order old enough not to block, and
    is about to record it `paid` while the owner deletes the site."""
    setup, payer = Session(pg_engine), Session(pg_engine)
    tenant_id = None
    slug = f"race-{uuid4().hex[:8]}"
    try:
        tenant = make_tenant(setup, "professional")
        site = Site(tenant_id=tenant.id, name="Race Shop", slug=slug)
        setup.add(site)
        setup.commit()
        tenant_id, site_id = tenant.id, site.id
        order_id = _order(setup, tenant, site, days=8, status="expired").id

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


def _buyer_rows(db, tenant, site_id) -> None:
    """One account with a session and a sign-in link still waiting to be sent."""
    account = SiteAccount(
        id=uuid4(),
        tenant_id=tenant.id,
        site_id=site_id,
        email="ada@example.com",
        email_hash=uuid4().hex * 2,
    )
    db.add(account)
    db.flush()
    db.add(
        SiteSession(
            token_sha256=uuid4().hex * 2,
            tenant_id=tenant.id,
            site_id=site_id,
            account_id=account.id,
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
    )
    db.add(
        SiteLoginLink(
            tenant_id=tenant.id,
            site_id=site_id,
            email="ada@example.com",
            email_hash=account.email_hash,
            mailbox_hash=uuid4().hex * 2,
            ip_hash=uuid4().hex * 2,
            token_sha256=uuid4().hex * 2,
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
    )
    db.commit()


def _rows(db, model, site_id) -> list:
    stmt = select(model).where(model.site_id == site_id).execution_options(populate_existing=True)
    return list(db.execute(stmt).scalars())


def test_delete_removes_accounts(pg_client, db_session, shop):
    tenant, headers, site = shop
    site_id = UUID(site["id"])
    other = uuid4()
    _buyer_rows(db_session, tenant, site_id)
    _buyer_rows(db_session, tenant, other)  # another site's rows stay

    r = pg_client.delete(f"{URL}/{site['id']}", headers=headers)

    assert r.status_code == 204, r.text
    assert _rows(db_session, SiteAccount, site_id) == []
    assert _rows(db_session, SiteSession, site_id) == []
    # the link stays as the ledger of the send limits, holding no address and opening nothing
    (link,) = _rows(db_session, SiteLoginLink, site_id)
    assert (link.email, link.token_sha256, link.status.value) == (None, None, "skipped")
    assert link.used_at is not None
    assert len(_rows(db_session, SiteAccount, other)) == 1
    assert len(_rows(db_session, SiteSession, other)) == 1
    assert _rows(db_session, SiteLoginLink, other)[0].email == "ada@example.com"


def test_sign_in_racing_site_delete_leaves_no_orphan(pg_engine, monkeypatch):
    """A link confirmed while its site is being deleted must not leave an account or a session behind
    (there is no foreign key to `sites` to remove them later). The confirm is paused half way."""
    monkeypatch.setattr(settings, "SITE_SIGN_IN_ENABLED", True)
    monkeypatch.setattr(settings, "SITE_BUYER_EMAIL_PEPPER", PEPPER)
    factory = sessionmaker(bind=pg_engine)
    db = factory()
    tenant, site = new_shop(db, keys=False)
    tenant_id, site_id = tenant.id, site.id
    token = make_link(db, site)
    half_way, go_on = threading.Event(), threading.Event()
    real_lock = buyer_signin.lock

    def paused_lock(session, key):
        real_lock(session, key)
        half_way.set()  # the site is locked and nothing is written yet
        assert go_on.wait(timeout=30)

    monkeypatch.setattr(buyer_signin, "lock", paused_lock)
    results: dict = {}

    def confirm() -> None:
        session = factory()
        try:
            mine = session.get(Site, site_id)
            results["confirm"] = buyer_signin.consume(session, mine, token, None)
        except BaseException as exc:  # noqa: BLE001 - reported to the test thread
            results["confirm"] = exc
        finally:
            session.close()

    def remove() -> None:
        session = factory()
        try:
            SiteService(session).delete(tenant_id, site_id)
            session.commit()
            results["delete"] = "deleted"
        except BaseException as exc:  # noqa: BLE001
            results["delete"] = exc
        finally:
            session.close()

    confirming, deleting = threading.Thread(target=confirm), threading.Thread(target=remove)
    try:
        confirming.start()
        assert half_way.wait(timeout=30)
        deleting.start()
        deleting.join(timeout=1)
        assert deleting.is_alive(), "the delete did not wait for the sign-in"
        go_on.set()
        confirming.join(timeout=30)
        deleting.join(timeout=30)
        assert results["delete"] == "deleted", results
        assert isinstance(results["confirm"], tuple), results
        db.rollback()
        for model in (SiteAccount, SiteSession):
            assert _rows(db, model, site_id) == []
        assert [r.email for r in _rows(db, SiteLoginLink, site_id)] == [None]
        # and one that starts after the delete finds no site
        with pytest.raises(PublicApiError) as gone:
            buyer_signin.consume(db, SimpleNamespace(id=site_id, tenant_id=tenant_id), token, None)
        assert gone.value.code == "site_not_found"
    finally:
        go_on.set()
        db.rollback()
        db.execute(delete(SiteRetiredSlug).where(SiteRetiredSlug.former_tenant_id == tenant_id))
        db.execute(delete(Tenant).where(Tenant.id == tenant_id))
        db.commit()
        db.close()
