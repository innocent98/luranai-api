"""Slice D: asking for a sign-in link. The answer never says whether an account exists, only a real
shop can make Luran send mail, and the limits are counted in the database."""

import threading
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from loguru import logger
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


def anyone() -> str:
    """A visitor not seen before, where the limit under test is not the visitor's."""
    return uuid4().hex * 2


def count(db, **where) -> int:
    """Accepted requests: those that send a link."""
    stmt = select(func.count()).select_from(SiteLoginLink).where(SiteLoginLink.refused.is_(False))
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


def fill(db, tenant, site, n, *, known=False, at=NOW, by=None) -> None:
    """`n` earlier requests on the site, each for another address; from one visitor with `by`, else
    each from its own."""
    for i in range(n):
        db.add(
            SiteLoginLink(
                tenant_id=tenant.id,
                site_id=site.id,
                email_hash=f"{uuid4().hex}{i:032d}",
                mailbox_hash=f"{uuid4().hex}{i:032d}",
                ip_hash=by or anyone(),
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
        request(db_session, site, visitor=anyone())
    assert count(db_session, site_id=site.id) == 3
    # 10 a day
    for quarter in range(1, 5):
        for _ in range(5):
            request(db_session, site, visitor=anyone(), at=NOW + timedelta(minutes=16 * quarter))
    assert count(db_session, site_id=site.id) == 10
    request(db_session, site, at=NOW + timedelta(hours=25))  # a day on, it works again
    assert count(db_session, site_id=site.id) == 11


def test_the_mailbox_limit_over_all_sites(db_session):
    shops = [new_shop(db_session)[1] for _ in range(3)]
    for hour in range(3):
        for site in shops:
            for _ in range(3):
                request(db_session, site, visitor=anyone(), at=NOW + timedelta(hours=hour))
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
        request(db_session, site, "member@example.com", visitor=anyone())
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


def test_tagged_and_dotted_forms_share_one_mailbox_limit(db_session):
    _, site = new_shop(db_session)
    forms = ("ada@gmail.com", "a.da+shop@gmail.com", "ada@googlemail.com", "ad.a+x@gmail.com")
    for email in forms:
        request(db_session, site, email, visitor=anyone())
    rows = link_rows(db_session, site)
    assert {r.email for r in rows} == set(forms[:3])  # the address typed is the one mailed
    assert {r.mailbox_hash for r in rows} == {buyer_keys.mailbox_hash("ada@gmail.com")}
    assert len({r.email_hash for r in rows}) == 3  # and each stays its own account


def test_one_visitor_cannot_lock_a_buyer_out(db_session):
    _, site = new_shop(db_session)
    # 2 in 15 minutes and 5 a day, and a refused ask is one of the five
    for minutes, rows in ((0, 2), (16, 4), (32, 4), (48, 4)):
        for _ in range(3):
            request(db_session, site, at=NOW + timedelta(minutes=minutes))
        assert count(db_session, site_id=site.id) == rows, minutes
    # the buyer, elsewhere, still gets a link
    request(db_session, site, visitor="b" * 64, at=NOW + timedelta(minutes=48))
    assert count(db_session, site_id=site.id) == 5


def test_one_visitor_cannot_use_up_a_mailbox_across_sites(db_session):
    visitor = anyone()
    shops = [new_shop(db_session)[1] for _ in range(6)]
    for i, site in enumerate(shops):
        for _ in range(2):
            request(db_session, site, visitor=visitor, at=NOW + timedelta(minutes=16 * i))
    assert count(db_session, ip_hash=visitor) == 10


def test_the_visitor_limit_over_all_sites(db_session):
    shops = [new_shop(db_session) for _ in range(3)]
    visitor = anyone()
    for tenant, site in shops[:2]:  # 30 known buyers on each, half an hour ago
        fill(db_session, tenant, site, 30, known=True, at=NOW + timedelta(minutes=90), by=visitor)
    third = shops[2][1]
    with pytest.raises(PublicApiError) as refused:
        request(db_session, third, "one-more@example.com", visitor=visitor)
    assert (refused.value.status_code, refused.value.code) == (429, "rate_limited")
    assert count(db_session, ip_hash=visitor) == 60
    request(db_session, third, "one-more@example.com", visitor=anyone())
    assert count(db_session, site_id=third.id) == 1


def test_a_visitors_unknown_addresses_a_day_are_a_setting(db_session, monkeypatch):
    assert type(settings).model_fields["SITE_SIGN_IN_VISITOR_UNKNOWN_DAILY"].default == 100
    monkeypatch.setattr(settings, "SITE_SIGN_IN_VISITOR_UNKNOWN_DAILY", 50)
    shops = [new_shop(db_session) for _ in range(2)]
    tenant, site = shops[0]
    account(db_session, tenant, site, "member@example.com")
    visitor = anyone()
    for i in range(60):  # spread over hours, so the hourly limits are not what stops it
        at = NOW + timedelta(minutes=5 * i)
        request(db_session, shops[i % 2][1], f"s{i}@example.com", visitor=visitor, at=at)
    assert count(db_session, ip_hash=visitor) == 50
    # a buyer the shop knows is not held by it
    request(db_session, site, "member@example.com", visitor=visitor, at=NOW + timedelta(hours=6))
    assert count(db_session, ip_hash=visitor) == 51


def test_a_full_platform_cap_is_logged_without_the_address(db_session, monkeypatch):
    monkeypatch.setattr(settings, "SITE_SIGN_IN_PLATFORM_DAILY", 0)
    _, site = new_shop(db_session)
    lines: list[str] = []
    sink = logger.add(lines.append, level="WARNING", format="{level} {message} {extra}")
    try:
        request(db_session, site, "private@example.com", at=NOW + timedelta(days=800))
    finally:
        logger.remove(sink)
    (line,) = lines
    assert line.startswith("WARNING") and "platform" in line
    assert "private" not in line and "a" * 64 not in line


def test_a_refused_request_keeps_no_address(db_session):
    _, site = new_shop(db_session)
    for _ in range(3):
        request(db_session, site)
    (row,) = link_rows(db_session, site, refused=True)
    assert (row.email, row.token_sha256, row.status.value) == (None, None, "skipped")
    assert row.ip_hash == "a" * 64
    assert row.mailbox_hash == buyer_keys.mailbox_hash("ada@example.com")


def test_refused_requests_do_not_use_up_the_mailbox_limit(db_session):
    _, site = new_shop(db_session)
    for _ in range(6):  # three accepted, three refused by the mailbox's 15 minute limit
        request(db_session, site, visitor=anyone())
    for _ in range(8):
        request(db_session, site, visitor=anyone(), at=NOW + timedelta(minutes=16))
    # a refused one counted would have used the day's 10 sooner
    assert count(db_session, site_id=site.id) == 6


@pytest.mark.parametrize("cap", ["visitor", "site", "platform"])
def test_cap_minus_one_then_victim_then_own_says_nothing(db_session, monkeypatch, cap):
    """Known addresses are not held by the caps on unknown ones, but they are counted by them: filling
    a cap to one short, asking for somebody, then asking for your own address must end the same way
    whether or not that somebody has an account."""
    own_gets_mail = {}
    for i, victim in enumerate(("known", "unknown")):
        day = NOW + timedelta(days=700 + 10 * i)  # a platform day of its own
        tenant, site = new_shop(db_session)
        account(db_session, tenant, site, "victim@example.com")
        if victim == "unknown":
            db_session.execute(delete(SiteAccount).where(SiteAccount.site_id == site.id))
            db_session.commit()
        attacker = anyone()
        if cap == "visitor":  # two hours old: outside the hourly limits
            monkeypatch.setattr(settings, "SITE_SIGN_IN_VISITOR_UNKNOWN_DAILY", 50)
            fill(db_session, tenant, site, 49, at=day, by=attacker)
        elif cap == "site":
            fill(db_session, tenant, site, 199, at=day)
        else:
            monkeypatch.setattr(settings, "SITE_SIGN_IN_PLATFORM_DAILY", 5)
            fill(db_session, tenant, site, 4, at=day)
        request(db_session, site, "victim@example.com", visitor=attacker, at=day)
        request(db_session, site, "attacker@example.com", visitor=attacker, at=day)
        own_gets_mail[victim] = "attacker@example.com" in {
            r.email for r in link_rows(db_session, site)
        }
    assert own_gets_mail == {"known": False, "unknown": False}


@pytest.mark.parametrize("cap", ["site", "platform"])
def test_one_visitor_counts_for_at_most_fifty_of_a_cap(db_session, monkeypatch, cap):
    """Refused requests count, so without a ceiling one client could fill a cap alone."""
    day = NOW + timedelta(days=800 if cap == "site" else 810)
    tenant, site = new_shop(db_session)
    if cap == "platform":
        monkeypatch.setattr(settings, "SITE_SIGN_IN_PLATFORM_DAILY", 60)
        fill(db_session, tenant, site, 300, at=day, by="e" * 64)
    else:
        fill(db_session, tenant, site, 300, at=day, by="e" * 64)
    request(db_session, site, "newcomer@example.com", visitor=anyone(), at=day)
    assert [r.email for r in link_rows(db_session, site) if r.email] == ["newcomer@example.com"]


@pytest.mark.parametrize("cap", ["platform", "site"])
@pytest.mark.parametrize(
    ("hourly", "already"), [("on_one_site", 29), ("over_all_sites", 59)], ids=["site", "all"]
)
def test_the_429_point_does_not_say_who_has_an_account(
    pg_client, db_session, monkeypatch, cap, hourly, already
):
    """A full cap for unknown addresses refuses quietly. The visitor's own count must still move, or
    429 would start at a different place for an address with an account."""
    if cap == "platform":
        monkeypatch.setattr(settings, "SITE_SIGN_IN_PLATFORM_DAILY", 0)
    answers = {}
    for kind in ("known", "unknown"):
        tenant, site = new_shop(db_session)
        account(db_session, tenant, site, "member@example.com")
        if cap == "site":
            fill(db_session, tenant, site, 200)
        email = "member@example.com" if kind == "known" else "stranger@example.com"
        ip = "203.0.113.41" if kind == "known" else "203.0.113.42"
        soon = datetime.now(UTC) + timedelta(minutes=90)  # `fill` puts rows 2 hours earlier
        where = (tenant, site) if hourly == "on_one_site" else new_shop(db_session)
        fill(db_session, *where, already, known=True, at=soon, by=collections.ip_hash(ip))
        replies = [ask(pg_client, site, email, ip=ip) for _ in range(5)]
        answers[kind] = [(r.status_code, r.json()) for r in replies]
    assert answers["known"] == answers["unknown"]
    assert [status for status, _ in answers["known"]] == [202, 429, 429, 429, 429]


def test_over_the_daily_total_a_visitor_gets_429(db_session, monkeypatch):
    """Known buyers are not held by the caps on unknown addresses, so this is what stops one client
    using up the platform's send ceiling with accounts it holds. It ignores who is known."""
    assert type(settings).model_fields["SITE_SIGN_IN_VISITOR_DAILY"].default == 1000
    monkeypatch.setattr(settings, "SITE_SIGN_IN_VISITOR_DAILY", 100)
    tenant, site = new_shop(db_session)
    account(db_session, tenant, site, "member@example.com")
    visitor, at = anyone(), NOW + timedelta(days=900)
    # over all sites; two hours old, so no hourly limit
    fill(db_session, *new_shop(db_session), 99, known=True, at=at, by=visitor)
    request(db_session, site, "member@example.com", visitor=visitor, at=at)  # the 100th
    assert len(link_rows(db_session, site)) == 1
    for email in ("member@example.com", "stranger@example.com"):
        with pytest.raises(PublicApiError) as over:
            request(db_session, site, email, visitor=visitor, at=at + timedelta(minutes=20))
        assert (over.value.status_code, over.value.code) == (429, "rate_limited")
    assert len(link_rows(db_session, site)) == 1
    assert link_rows(db_session, site, refused=True) == []


def test_a_visitor_has_100_requests_a_day_on_one_site(db_session, monkeypatch):
    assert type(settings).model_fields["SITE_SIGN_IN_VISITOR_SITE_DAILY"].default == 100
    # out of the way: this is the per-shop limit, not the one on strangers over all shops
    monkeypatch.setattr(settings, "SITE_SIGN_IN_VISITOR_UNKNOWN_DAILY", 500)
    tenant, site = new_shop(db_session)
    account(db_session, tenant, site, "member@example.com")
    visitor, at = anyone(), NOW + timedelta(days=920)
    fill(db_session, tenant, site, 99, known=True, at=at, by=visitor)  # two hours old
    request(db_session, site, "member@example.com", visitor=visitor, at=at)  # the 100th
    for email in ("member@example.com", "stranger@example.com"):
        with pytest.raises(PublicApiError) as over:
            request(db_session, site, email, visitor=visitor, at=at + timedelta(minutes=20))
        assert (over.value.status_code, over.value.code) == (429, "rate_limited")
    assert link_rows(db_session, site, refused=True) == []
    # it may still use another shop, and others may still use this one
    _, other = new_shop(db_session)
    request(db_session, other, "x@example.com", visitor=visitor, at=at + timedelta(minutes=20))
    request(db_session, site, "y@example.com", visitor=anyone(), at=at)
    assert len(link_rows(db_session, other)) == 1
    assert "y@example.com" in {r.email for r in link_rows(db_session, site)}


@pytest.mark.parametrize("limit", ["one_site", "all_sites"])
def test_a_daily_429_does_not_say_who_has_an_account(pg_client, db_session, monkeypatch, limit):
    if limit == "all_sites":
        monkeypatch.setattr(settings, "SITE_SIGN_IN_VISITOR_DAILY", 100)
    answers = {}
    for kind, ip in (("known", "203.0.113.51"), ("unknown", "203.0.113.52")):
        tenant, site = new_shop(db_session)
        account(db_session, tenant, site, "member@example.com")
        where = (tenant, site) if limit == "one_site" else new_shop(db_session)
        now = datetime.now(UTC)
        fill(db_session, *where, 99, known=True, at=now, by=collections.ip_hash(ip))
        victim = "member@example.com" if kind == "known" else "stranger@example.com"
        replies = [ask(pg_client, site, e, ip=ip) for e in (victim, "own@example.com")]
        answers[kind] = [(r.status_code, r.json()) for r in replies]
    assert answers["known"] == answers["unknown"]
    assert [status for status, _ in answers["known"]] == [202, 429]
