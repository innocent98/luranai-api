"""Slice D: the owner's customer list and its export. Accounts only, one tenant's only, and no cell of
the export can run as a formula."""

import csv
import io
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.db.models.site_commerce import SiteAccount
from app.db.models.user import UserRole
from app.site_builder import buyer_keys
from tests.entitlements.helpers import make_user
from tests.site_builder.buyer_helpers import (  # noqa: F401  (fixtures)
    new_shop,
    paid_order,
    sign_in_on,
)
from tests.site_builder.commerce_helpers import _checkout_settings  # noqa: F401  (autouse fixture)
from tests.site_builder.public_helpers import public_api_settings  # noqa: F401

pytestmark = pytest.mark.usefixtures("sign_in_on")

URL = "/api/v1/site-customers"
EXPORT = f"{URL}/export.csv"
NOW = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)


def customer(db, site, email, *, age=0, **values) -> SiteAccount:
    """An account made `age` hours before NOW."""
    row = SiteAccount(
        tenant_id=site.tenant_id,
        site_id=site.id,
        email=email,
        email_hash=buyer_keys.email_hash(site.id, email),
        created_at=NOW - timedelta(hours=age),
        last_sign_in_at=NOW,
        **values,
    )
    db.add(row)
    db.commit()
    return row


@pytest.fixture
def owner(db_session):
    """(headers of the tenant's admin, its first shop, its second shop)."""
    tenant, first = new_shop(db_session)
    from app.db.models.site import Site

    second = Site(
        tenant_id=tenant.id, name="Second", slug=f"second-{uuid4().hex[:10]}", blueprint="x"
    )
    db_session.add(second)
    db_session.commit()
    return make_user(db_session, tenant)[1], first, second


def emails(response) -> list[str]:
    return [row["email"] for row in response.json()["data"]]


def rows_of(response) -> list[dict]:
    assert response.status_code == 200, response.text
    return list(csv.DictReader(io.StringIO(response.text)))


def test_what_the_owner_sees(pg_client, db_session, owner):
    headers, site, _ = owner
    ada = customer(
        db_session,
        site,
        "ada@example.com",
        name="Ada Obi",
        phone="+2348012345678",
        addresses=["12 Allen Avenue"],
    )
    customer(db_session, site, "new@example.com", age=-1)
    paid_order(db_session, site, created_at=NOW - timedelta(days=3))
    paid_order(db_session, site, created_at=NOW - timedelta(days=1))
    paid_order(db_session, site, status="pending", created_at=NOW)

    r = pg_client.get(URL, headers=headers)

    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    newest, older = r.json()["data"]
    assert r.json()["next_cursor"] is None
    assert older == {
        "id": str(ada.id),
        "site_id": str(site.id),
        "email": "ada@example.com",
        "name": "Ada Obi",
        "phone": "+2348012345678",
        "created_at": NOW.isoformat(),
        "last_sign_in_at": NOW.isoformat(),
        "paid_orders": 2,
        "last_order_at": (NOW - timedelta(days=1)).isoformat(),
    }
    assert (newest["paid_orders"], newest["last_order_at"], newest["name"]) == (0, None, None)
    assert "Allen" not in r.text  # saved addresses are the buyer's own


def test_orders_are_counted_on_the_accounts_own_site(pg_client, db_session, owner):
    headers, first, second = owner
    customer(db_session, first, "ada@example.com")
    customer(db_session, second, "ada@example.com", age=1)
    paid_order(db_session, second)
    data = pg_client.get(URL, headers=headers).json()["data"]
    assert [(d["site_id"], d["paid_orders"]) for d in data] == [
        (str(first.id), 0),
        (str(second.id), 1),
    ]


def test_site_id_filters_the_list_and_the_export(pg_client, db_session, owner):
    headers, first, second = owner
    customer(db_session, first, "one@example.com")
    customer(db_session, second, "two@example.com")

    assert emails(pg_client.get(URL, params={"site_id": str(second.id)}, headers=headers)) == [
        "two@example.com"
    ]
    for site, email in ((first, "one@example.com"), (second, "two@example.com")):
        rows = rows_of(pg_client.get(EXPORT, params={"site_id": str(site.id)}, headers=headers))
        assert [(r["email"], r["site_id"]) for r in rows] == [(email, str(site.id))]
    assert len(rows_of(pg_client.get(EXPORT, headers=headers))) == 2


def test_other_tenant_sees_nothing(pg_client, db_session, owner):
    _, site, _ = owner
    customer(db_session, site, "ada@example.com")
    other, _ = new_shop(db_session)
    stranger = make_user(db_session, other)[1]
    assert pg_client.get(URL, headers=stranger).json() == {"data": [], "next_cursor": None}
    assert rows_of(pg_client.get(EXPORT, headers=stranger)) == []
    for url in (URL, EXPORT):
        for site_id in (str(site.id), str(uuid4())):
            r = pg_client.get(url, params={"site_id": site_id}, headers=stranger)
            assert (r.status_code, r.json()["code"]) == (404, "site_not_found")
            assert "ada@example.com" not in r.text


def test_only_a_tenant_admin(pg_client, db_session, owner):
    _, site, _ = owner
    from app.db.models.tenant import Tenant

    tenant = db_session.get(Tenant, site.tenant_id)
    for role in (UserRole.SUPPORT_AGENT, UserRole.VIEWER):
        agent = make_user(db_session, tenant, role=role)[1]
        for url in (URL, EXPORT):
            assert pg_client.get(url, headers=agent).status_code == 403
    for url in (URL, EXPORT):
        assert pg_client.get(url).status_code in (401, 403)


def test_no_plan_gate_and_no_kill_switch(pg_client, db_session, owner, monkeypatch):
    """The owner can always see who their customers are."""
    from app.core.config import settings
    from app.db.models.tenant import Tenant

    headers, site, _ = owner
    customer(db_session, site, "ada@example.com")
    tenant = db_session.get(Tenant, site.tenant_id)
    tenant.subscription_tier = "free"
    tenant.capabilities.can_publish_site = False
    db_session.commit()
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    monkeypatch.setattr(settings, "SITE_SIGN_IN_ENABLED", False)
    assert emails(pg_client.get(URL, headers=headers)) == ["ada@example.com"]
    assert len(rows_of(pg_client.get(EXPORT, headers=headers))) == 1


def test_pages(pg_client, db_session, owner):
    headers, site, _ = owner
    for i in range(5):
        customer(db_session, site, f"p{i}@example.com", age=i // 2)  # two share a time
    seen, cursor = [], None
    for _ in range(3):
        params = {"limit": 2} | ({"cursor": cursor} if cursor else {})
        r = pg_client.get(URL, params=params, headers=headers)
        seen += emails(r)
        cursor = r.json()["next_cursor"]
    assert cursor is None and sorted(seen) == [f"p{i}@example.com" for i in range(5)]
    assert seen[-1] == "p4@example.com"  # the oldest last
    r = pg_client.get(URL, params={"cursor": "nonsense"}, headers=headers)
    assert (r.status_code, r.json()["code"]) == (422, "invalid_cursor")
    for limit in (0, 101):
        assert pg_client.get(URL, params={"limit": limit}, headers=headers).status_code == 422


def test_export_defuses_formula_cells(pg_client, db_session, owner):
    headers, site, _ = owner
    customer(
        db_session,
        site,
        "=cmd@example.com",
        name='=HYPERLINK("http://example.com","x")',
        phone="+2348012345678",
        age=1,  # the export is oldest first, like the orders one
    )
    customer(db_session, site, "-2+3@example.com", name="@SUM(A1)", phone="+1+1")

    r = pg_client.get(EXPORT, headers=headers)

    assert r.headers["content-type"] == "text/csv; charset=utf-8"
    assert r.headers["content-disposition"] == 'attachment; filename="customers.csv"'
    assert r.headers["cache-control"] == "no-store"
    assert r.text.splitlines()[0] == (
        "email,name,phone,created_at,last_sign_in_at,paid_orders,last_order_at,site_id"
    )
    first, second = rows_of(r)
    assert first["email"] == "'=cmd@example.com"
    assert first["name"] == '\'=HYPERLINK("http://example.com","x")'
    assert first["phone"] == "+2348012345678"  # a plain number cannot run
    assert (second["email"], second["name"], second["phone"]) == (
        "'-2+3@example.com",
        "'@SUM(A1)",
        "'+1+1",
    )
    assert (first["paid_orders"], first["last_order_at"]) == ("0", "")
