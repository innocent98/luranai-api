"""Slice D: asking for a sign-in link. The answer never says whether an account exists, only a real
shop can make Luran send mail, and the limits are counted in the database."""

import threading
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db.models.site import Site, SiteStatus
from app.db.models.site_commerce import SiteAccount, SiteLoginLink
from app.db.models.tenant import Tenant, TenantStatus
from app.site_builder import buyer_keys, buyer_signin, collections
from app.site_builder.public_errors import PublicApiError
from tests.site_builder.buyer_helpers import (  # noqa: F401  (fixtures)
    account_url,
    ask,
    link_rows,
    new_shop,
    sign_in_on,
)
from tests.site_builder.commerce_helpers import (
    LIVE_SECRET,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    make_order,
    renderer_headers,
    set_keys,
)
from tests.site_builder.public_helpers import BASE, public_api_settings  # noqa: F401

pytestmark = pytest.mark.usefixtures("sign_in_on")

NOW = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)


def request(db, site, email="ada@example.com", visitor="a" * 64, at=NOW) -> None:
    buyer_signin.request_link(db, site, email, visitor, now=at)


def count(db, **where) -> int:
    stmt = select(func.count()).select_from(SiteLoginLink)
    for name, value in where.items():
        stmt = stmt.where(getattr(SiteLoginLink, name) == value)
    return db.execute(stmt).scalar_one()


def account(db, tenant, site, email="ada@example.com") -> SiteAccount:
    row = SiteAccount(
        tenant_id=tenant.id,
        site_id=site.id,
        email=email,
        email_hash=buyer_keys.email_hash(site.id, email),
    )
    db.add(row)
    db.commit()
    return row


def fill(db, tenant, site, n, *, known=False, at=NOW) -> None:
    """`n` earlier requests on the site, each for another address."""
    for i in range(n):
        db.add(
            SiteLoginLink(
                tenant_id=tenant.id,
                site_id=site.id,
                email_hash=f"{uuid4().hex}{i:032d}",
                mailbox_hash=f"{uuid4().hex}{i:032d}",
                ip_hash="f" * 64,
                known=known,
                created_at=at - timedelta(hours=2),
            )
        )
    db.commit()


def test_same_answer_with_and_without_account(pg_client, db_session):
    tenant, site = new_shop(db_session)
    account(db_session, tenant, site)
    with_one = ask(pg_client, site, " ADA@Example.com ")
    without = ask(pg_client, site, "bola@example.com")
    for r in (with_one, without):
        assert (r.status_code, r.json()) == (202, {"ok": True})
        assert r.headers["cache-control"] == "no-store"
    assert with_one.headers["content-length"] == without.headers["content-length"]
    first, second = link_rows(db_session, site)
    assert {first.email, second.email} == {"ada@example.com", "bola@example.com"}
    for row in (first, second):
        assert (row.status.value, row.attempts, row.token_sha256) == ("queued", 0, None)
        assert row.email_hash == buyer_keys.email_hash(site.id, row.email)
        assert row.mailbox_hash == buyer_keys.mailbox_hash(row.email)
    # asking makes no account
    accounts = select(func.count()).select_from(SiteAccount).where(SiteAccount.site_id == site.id)
    assert db_session.execute(accounts).scalar_one() == 1


def test_the_address_is_stored_encrypted(db_session):
    _, site = new_shop(db_session)
    request(db_session, site)
    raw = db_session.execute(
        text("SELECT email FROM site_login_links WHERE site_id = :s"), {"s": site.id}
    ).scalar_one()
    assert "ada@example.com" not in raw


def test_limits_per_mailbox_address_site(db_session):
    _, site = new_shop(db_session)
    # 3 in 15 minutes
    for _ in range(5):
        request(db_session, site)
    assert count(db_session, site_id=site.id) == 3
    # 10 a day
    for quarter in range(1, 5):
        for _ in range(5):
            request(db_session, site, at=NOW + timedelta(minutes=16 * quarter))
    assert count(db_session, site_id=site.id) == 10
    request(db_session, site, at=NOW + timedelta(hours=25))  # a day on, it works again
    assert count(db_session, site_id=site.id) == 11


def test_the_mailbox_limit_over_all_sites(db_session):
    shops = [new_shop(db_session)[1] for _ in range(3)]
    for hour in range(3):
        for site in shops:
            for _ in range(3):
                request(db_session, site, at=NOW + timedelta(hours=hour))
    # 27 asked, each site under its own limit of 10: the mailbox gets 20
    assert count(db_session, mailbox_hash=buyer_keys.mailbox_hash("ada@example.com")) == 20


def test_the_address_limit_answers_429(db_session):
    _, site = new_shop(db_session)
    for i in range(30):
        request(db_session, site, f"p{i}@example.com")
    with pytest.raises(PublicApiError) as refused:
        request(db_session, site, "one-more@example.com")
    assert (refused.value.status_code, refused.value.code) == (429, "rate_limited")
    assert int(refused.value.headers["Retry-After"]) > 0
    assert count(db_session, site_id=site.id) == 30
    # another address, another site and an hour later are all unaffected
    request(db_session, site, "one-more@example.com", visitor="b" * 64)
    request(db_session, new_shop(db_session)[1], "one-more@example.com")
    request(db_session, site, "later@example.com", at=NOW + timedelta(minutes=61))
    assert count(db_session, site_id=site.id) == 32


def test_the_site_cap_holds_unknown_addresses(db_session):
    tenant, site = new_shop(db_session)
    fill(db_session, tenant, site, 199)
    request(db_session, site, "one@example.com")
    request(db_session, site, "two@example.com")
    assert count(db_session, site_id=site.id) == 200


def test_known_buyer_passes_a_full_site_cap(db_session, monkeypatch):
    tenant, site = new_shop(db_session)
    fill(db_session, tenant, site, 200)
    account(db_session, tenant, site, "member@example.com")
    paid = make_order(db_session, tenant, site, status="paid")
    paid.buyer_email_hash = buyer_keys.email_hash(site.id, "paid@example.com")
    unpaid = make_order(db_session, tenant, site)
    unpaid.buyer_email_hash = buyer_keys.email_hash(site.id, "unpaid@example.com")
    db_session.commit()
    monkeypatch.setattr(settings, "SITE_SIGN_IN_PLATFORM_DAILY", 0)

    for email in ("member@example.com", "paid@example.com"):
        request(db_session, site, email)
    for email in ("unpaid@example.com", "stranger@example.com"):
        request(db_session, site, email)

    assert {r.email for r in link_rows(db_session, site) if r.email} == {
        "member@example.com",
        "paid@example.com",
    }
    assert all(r.known for r in link_rows(db_session, site) if r.email)
    # the mailbox limits still hold for a known buyer
    for _ in range(5):
        request(db_session, site, "member@example.com")
    assert sum(r.email == "member@example.com" for r in link_rows(db_session, site)) == 3


def test_the_platform_cap_holds_unknown_addresses_everywhere(db_session, monkeypatch):
    # rows other tests left are outside the window of this far-off day
    day = NOW + timedelta(days=400)
    monkeypatch.setattr(settings, "SITE_SIGN_IN_PLATFORM_DAILY", 2)
    shops = [new_shop(db_session)[1] for _ in range(3)]
    for i, site in enumerate(shops):
        request(db_session, site, f"p{i}@example.com", at=day)
    assert [len(link_rows(db_session, s)) for s in shops] == [1, 1, 0]


@pytest.mark.parametrize(
    "case",
    [
        "never_published",
        "no_keys_no_paid_order",
        "suspended",
        "tenant_inactive",
        "flag_off",
        "test_keys_in_production",
    ],
)
def test_throwaway_site_cannot_mail(pg_client, db_session, monkeypatch, case):
    tenant, site = new_shop(
        db_session, keys=case != "no_keys_no_paid_order", published=case != "never_published"
    )
    if case == "suspended":
        site.status = SiteStatus.SUSPENDED
    if case == "tenant_inactive":
        db_session.get(Tenant, tenant.id).status = TenantStatus.SUSPENDED
    if case == "flag_off":
        monkeypatch.setattr(settings, "SITE_SIGN_IN_ENABLED", False)
    if case == "test_keys_in_production":
        monkeypatch.setattr(settings, "ENVIRONMENT", "production")
        monkeypatch.setattr(settings, "SITE_BUYER_EMAIL_PEPPER", "x" * 40)
    db_session.commit()

    for email in ("ada@example.com", "not an address"):  # never depends on the email
        r = ask(pg_client, site, email)
        assert r.status_code == 404, r.text
        assert r.json()["error"]["code"] == "sign_in_unavailable"
        assert r.headers["cache-control"] == "no-store"
    assert link_rows(db_session, site) == []


@pytest.mark.parametrize("case", ["a_paid_order_and_no_keys", "live_keys_in_production"])
def test_a_real_shop_can_mail(pg_client, db_session, monkeypatch, case):
    tenant, site = new_shop(db_session, keys=False)
    if case == "a_paid_order_and_no_keys":
        make_order(db_session, tenant, site, status="paid")
    else:
        set_keys(db_session, tenant, mode="live", secret=LIVE_SECRET)
        monkeypatch.setattr(settings, "ENVIRONMENT", "production")
        monkeypatch.setattr(settings, "SITE_BUYER_EMAIL_PEPPER", "x" * 40)
    assert ask(pg_client, site).status_code == 202
    assert len(link_rows(db_session, site)) == 1


def test_refusals_of_the_request(pg_client, db_session):
    _, site = new_shop(db_session)
    url = account_url(site, "/link")

    def post(url=url, **kw):
        kw.setdefault("headers", renderer_headers())
        r = pg_client.post(url, **kw)
        assert r.headers["cache-control"] == "no-store", r.text
        return r.status_code, r.json()["error"]["code"]

    body = {"email": "ada@example.com"}
    assert post(json=body, headers={}) == (401, "unauthorized")
    public_host = f"/api/v1/public/sites/{site.slug}.{BASE}/account/link"
    assert post(url=public_host, json=body) == (404, "site_not_found")
    bad_host = "/api/v1/public/sites/bad_host!/account/link"
    assert post(url=bad_host, json=body) == (400, "invalid_host")
    assert post(data=body) == (415, "unsupported_media_type")
    as_json = {**renderer_headers(), "Content-Type": "application/json"}
    assert post(content="{", headers=as_json) == (422, "invalid_json")
    assert post(content="[1]", headers=as_json) == (422, "invalid_json")
    assert post(content="x" * 20_000, headers=as_json) == (413, "payload_too_large")
    for sent, field in (
        ({}, "required"),
        ({"email": ""}, "required"),
        ({"email": "a@b"}, "invalid"),
    ):
        r = pg_client.post(url, json=sent, headers=renderer_headers())
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "validation_failed"
        assert r.json()["error"]["details"] == {"fields": {"email": field}}
    assert link_rows(db_session, site) == []


def test_the_cheap_ip_gate(pg_client, db_session):
    _, site = new_shop(db_session)
    ip = "203.0.113.99"
    codes = [ask(pg_client, site, f"q{i}@example.com", ip=ip).status_code for i in range(25)]
    assert codes[0] == 202 and codes[-1] == 429


def test_the_limit_counts_the_visitor_key(db_session, pg_client):
    """One /64 is one visitor."""
    _, site = new_shop(db_session)
    ask(pg_client, site, "a@example.com", ip="2001:db8::1")
    ask(pg_client, site, "b@example.com", ip="2001:db8::2")
    one, two = link_rows(db_session, site)
    assert one.ip_hash == two.ip_hash == collections.ip_hash("2001:db8::3")


def test_parallel_requests_never_exceed_limit(pg_engine):
    """Twelve connections ask for one mailbox at once: exactly three rows (the 15 minute limit)."""
    factory = sessionmaker(bind=pg_engine)
    db = factory()
    tenant, site = new_shop(db)
    site_id, tenant_id = site.id, tenant.id
    errors: list = []
    gate = threading.Barrier(12)

    def one(i: int) -> None:
        session = factory()
        try:
            mine = session.get(Site, site_id)
            gate.wait(timeout=30)
            buyer_signin.request_link(session, mine, "ada@example.com", f"{i:064d}")
        except BaseException as exc:  # noqa: BLE001 - reported to the test thread
            errors.append(exc)
        finally:
            session.close()

    threads = [threading.Thread(target=one, args=(i,)) for i in range(12)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert errors == [] and not any(t.is_alive() for t in threads)
        assert count(db, site_id=site_id) == 3
    finally:
        db.rollback()
        db.execute(delete(Tenant).where(Tenant.id == tenant_id))  # cascades
        db.commit()
        db.close()
