"""Slice D: confirming a sign-in link and the account behind it. One site's link, session and orders
are nothing on another; orders appear only once the address is proven."""

import hashlib
import logging
import threading
from datetime import UTC, datetime, timedelta

import pytest
from loguru import logger
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import sessionmaker

from app.db.models.site import Site
from app.db.models.site_commerce import (
    SiteAccount,
    SiteOrder,
    SiteSession,
)
from app.db.models.tenant import Tenant
from app.services.email_service import EmailService
from app.site_builder import buyer_signin
from app.site_builder.public_errors import PublicApiError
from app.workers import site_sign_in_emails as worker
from tests.site_builder.buyer_helpers import (  # noqa: F401  (fixtures)
    account_url,
    ask,
    consume,
    link_rows,
    make_link,
    new_shop,
    paid_order,
    peek,
    sign_in_on,
    signed_in,
)
from tests.site_builder.commerce_helpers import (
    _checkout_settings,  # noqa: F401  (autouse fixture)
    renderer_headers,
)
from tests.site_builder.public_helpers import BASE, public_api_settings  # noqa: F401
from tests.site_builder.test_site_sign_in_emails import LINK

pytestmark = pytest.mark.usefixtures("sign_in_on")


def code(r) -> tuple[int, str]:
    return r.status_code, r.json()["error"]["code"]


def accounts(db, site) -> list[SiteAccount]:
    stmt = select(SiteAccount).where(SiteAccount.site_id == site.id)
    return list(db.execute(stmt.execution_options(populate_existing=True)).scalars())


def sessions(db, site) -> int:
    stmt = select(func.count()).select_from(SiteSession).where(SiteSession.site_id == site.id)
    return db.execute(stmt).scalar_one()


def get_account(client, site, headers):
    return client.get(account_url(site), headers=headers)


def test_the_whole_way_from_the_email(pg_client, db_session, monkeypatch):
    mails = []
    monkeypatch.setattr(
        EmailService, "_send_email", lambda self, *a, **kw: mails.append(kw) or True
    )
    _, site = new_shop(db_session)
    assert ask(pg_client, site, " Ada@Example.com ").status_code == 202
    assert accounts(db_session, site) == []
    worker.send_due(db_session)
    token = LINK.search(mails[0]["text_content"]).group(2)

    r = peek(pg_client, site, token)
    assert (r.status_code, r.json()) == (200, {"email": "ada@example.com"})
    r = consume(pg_client, site, token)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    assert set(r.json()) == {"session", "expires_at"}
    session = r.json()["session"]
    assert len(session) == 43
    expires = datetime.fromisoformat(r.json()["expires_at"])
    assert timedelta(days=29, hours=23) < expires - datetime.now(UTC) <= timedelta(days=30)

    (account,) = accounts(db_session, site)
    assert account.email == "ada@example.com" and account.last_sign_in_at is not None
    assert (account.name, account.phone, account.addresses) == (None, None, None)
    stored = db_session.execute(select(SiteSession).where(SiteSession.site_id == site.id))
    (row,) = stored.scalars()
    assert row.token_sha256 == hashlib.sha256(session.encode()).hexdigest()
    r = get_account(pg_client, site, {**renderer_headers(), "X-Luran-Session": session})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "account": {"email": "ada@example.com", "name": None, "phone": None, "addresses": []},
        "orders": [],
    }


def test_peek_consumes_nothing(pg_client, db_session):
    _, site = new_shop(db_session)
    token = make_link(db_session, site)
    for _ in range(3):
        assert peek(pg_client, site, token).json() == {"email": "ada@example.com"}
    (row,) = link_rows(db_session, site)
    assert (row.used_at, row.email) == (None, "ada@example.com")
    assert accounts(db_session, site) == [] and sessions(db_session, site) == 0
    assert consume(pg_client, site, token).status_code == 200


def test_link_invalid_is_one_answer(pg_client, db_session):
    _, site = new_shop(db_session)
    _, other = new_shop(db_session)
    used = make_link(db_session, site, "used@example.com")
    assert consume(pg_client, site, used).status_code == 200
    expired = make_link(db_session, site, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    unsent = make_link(db_session, site, status="queued", expires_at=None)
    elsewhere = make_link(db_session, other)
    bodies = set()
    for token in ("", "../x", "A" * 43, used, expired, unsent, elsewhere, None, 5, ["a"]):
        for call in (peek, consume):
            r = call(pg_client, site, token)
            assert code(r) == (404, "link_invalid"), (token, r.text)
            bodies.add(r.content)
    assert len(bodies) == 1
    assert accounts(db_session, other) == [] and consume(pg_client, other, elsewhere).is_success


def test_link_dead_after_10_minutes(db_session, monkeypatch):
    _, site = new_shop(db_session)
    sent: list = []
    monkeypatch.setattr(EmailService, "_send_email", lambda self, *a, **kw: sent.append(kw) or True)
    asked_at = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)
    buyer_signin.request_link(db_session, site, "ada@example.com", "a" * 64, now=asked_at)
    worker.send_due(db_session, now=asked_at)
    token = LINK.search(sent[0]["text_content"]).group(2)
    late = asked_at + timedelta(minutes=10, seconds=1)
    for call in (
        lambda: buyer_signin.peek(db_session, site, token, now=late),
        lambda: buyer_signin.consume(db_session, site, token, None, now=late),
    ):
        with pytest.raises(PublicApiError) as refused:
            call()
        assert refused.value.code == "link_invalid"
    nearly = asked_at + timedelta(minutes=9, seconds=59)
    assert buyer_signin.peek(db_session, site, token, now=nearly) == "ada@example.com"


def test_signing_in_again_keeps_one_account_and_voids_other_links(pg_client, db_session):
    _, site = new_shop(db_session)
    first = make_link(db_session, site)
    second = make_link(db_session, site)
    someone = make_link(db_session, site, "bola@example.com")
    assert consume(pg_client, site, first).is_success
    assert code(consume(pg_client, site, second)) == (404, "link_invalid")
    assert consume(pg_client, site, someone).is_success
    assert consume(pg_client, site, make_link(db_session, site)).is_success
    assert sorted(a.email for a in accounts(db_session, site)) == [
        "ada@example.com",
        "bola@example.com",
    ]
    assert all(r.email is None and r.used_at for r in link_rows(db_session, site))


def test_a_tagged_address_is_its_own_account_and_keeps_the_others_link(pg_client, db_session):
    """They share one mailbox for the send limits only."""
    _, site = new_shop(db_session)
    plain = make_link(db_session, site, "ada@example.com")
    tagged = make_link(db_session, site, "ada+x@example.com")
    assert consume(pg_client, site, tagged).is_success
    assert consume(pg_client, site, plain).is_success
    assert len(accounts(db_session, site)) == 2


def test_the_session_sent_with_a_sign_in_is_ended_and_ten_are_kept(pg_client, db_session):
    _, site = new_shop(db_session)
    first = signed_in(pg_client, db_session, site)
    token = make_link(db_session, site)
    r = consume(pg_client, site, token, **{"X-Luran-Session": first["X-Luran-Session"]})
    assert r.is_success
    assert code(get_account(pg_client, site, first)) == (401, "session_expired")
    assert sessions(db_session, site) == 1

    # signing in as somebody else on the same browser also ends the old session
    ada = signed_in(pg_client, db_session, site)
    token = make_link(db_session, site, "bola@example.com")
    assert consume(pg_client, site, token, **{"X-Luran-Session": ada["X-Luran-Session"]}).is_success
    assert code(get_account(pg_client, site, ada)) == (401, "session_expired")

    made = [signed_in(pg_client, db_session, site, "many@example.com") for _ in range(12)]
    (many,) = [a for a in accounts(db_session, site) if a.email == "many@example.com"]
    kept = select(func.count()).select_from(SiteSession).where(SiteSession.account_id == many.id)
    assert db_session.execute(kept).scalar_one() == 10
    assert get_account(pg_client, site, made[-1]).is_success


def test_session_refusals(pg_client, db_session):
    _, site = new_shop(db_session)
    headers = signed_in(pg_client, db_session, site)
    assert code(get_account(pg_client, site, renderer_headers())) == (401, "session_expired")
    for bad in ("", "x", "A" * 43):
        sent = {**renderer_headers(), "X-Luran-Session": bad}
        assert code(get_account(pg_client, site, sent)) == (401, "session_expired")
    row = db_session.execute(select(SiteSession).where(SiteSession.site_id == site.id)).scalar_one()
    assert row.expires_at - row.created_at == timedelta(days=30)  # from sign-in, not from use
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()
    assert code(get_account(pg_client, site, headers)) == (401, "session_expired")


def test_site_a_link_session_and_orders_are_nothing_on_site_b(pg_client, db_session):
    _, a = new_shop(db_session)
    _, b = new_shop(db_session)
    paid_order(db_session, a)
    token = make_link(db_session, a)
    assert code(peek(pg_client, b, token)) == (404, "link_invalid")
    assert code(consume(pg_client, b, token)) == (404, "link_invalid")
    on_a = signed_in(pg_client, db_session, a)
    assert code(get_account(pg_client, b, on_a)) == (401, "session_expired")
    on_b = signed_in(pg_client, db_session, b)
    assert len(get_account(pg_client, a, on_a).json()["orders"]) == 1
    assert get_account(pg_client, b, on_b).json()["orders"] == []
    # a session of one site sent while confirming on the other ends nothing
    token = make_link(db_session, b)
    assert consume(pg_client, b, token, **{"X-Luran-Session": on_a["X-Luran-Session"]}).is_success
    assert get_account(pg_client, a, on_a).is_success


def test_orders_appear_only_after_proof_without_buyer_fields(pg_client, db_session):
    _, site = new_shop(db_session)
    mine = paid_order(db_session, site, stage="packed", stage_updated_at=datetime.now(UTC))
    paid_order(db_session, site, "someone@example.com")
    headers = signed_in(pg_client, db_session, site)

    body = get_account(pg_client, site, headers).json()

    (order,) = body["orders"]
    assert order["reference"] == mine.reference
    assert set(order) == {
        "reference",
        "status",
        "stage",
        "stage_updated_at",
        "paid_at",
        "currency",
        "amount_minor",
        "discount_minor",
        "delivery_name",
        "delivery_fee_minor",
        "items",
        "test",
    }
    assert order["test"] is True and order["stage"] == "packed"
    # nothing typed at checkout fills the account, and nothing typed is shown
    assert body["account"] == {
        "email": "ada@example.com",
        "name": None,
        "phone": None,
        "addresses": [],
    }
    for value in ("Ada Obi", "+2348012345678", "Allen Avenue", "Call at the gate"):
        assert value not in get_account(pg_client, site, headers).text


def test_unpaid_orders_hidden_and_only_the_newest_fifty(pg_client, db_session):
    _, site = new_shop(db_session)
    for status in ("pending", "failed", "expired", "mismatch"):
        paid_order(db_session, site, status=status)
    base = datetime.now(UTC) - timedelta(days=100)
    made = [
        paid_order(db_session, site, created_at=base + timedelta(days=i), mode="live").reference
        for i in range(52)
    ]
    orders = get_account(pg_client, site, signed_in(pg_client, db_session, site)).json()["orders"]
    assert [o["reference"] for o in orders] == made[::-1][:50]
    assert {o["test"] for o in orders} == {False}


def test_saving_details(pg_client, db_session):
    _, site = new_shop(db_session)
    headers = signed_in(pg_client, db_session, site)

    def put(body, sent=headers):
        return pg_client.put(account_url(site), json=body, headers=sent)

    r = put(
        {
            "name": "  Ada\x00 Obi ",
            "phone": "+234 801 234 5678",
            "addresses": ["12 Allen Avenue, Ikeja", "  ", "4 Marina Road"],
        }
    )
    assert r.status_code == 200, r.text
    saved = {
        "email": "ada@example.com",
        "name": "Ada Obi",
        "phone": "+234 801 234 5678",
        "addresses": ["12 Allen Avenue, Ikeja", "4 Marina Road"],
    }
    assert r.json() == {"account": saved}
    assert get_account(pg_client, site, headers).json()["account"] == saved
    raw = db_session.execute(
        text("SELECT name, phone, addresses, email FROM site_accounts WHERE site_id = :s"),
        {"s": site.id},
    ).one()
    assert all("Ada" not in v and "Allen" not in v and "801" not in v for v in raw)

    for body, fields in [
        ({"name": "x" * 121}, {"name": "too_long"}),
        ({"name": 5}, {"name": "invalid"}),
        ({"name": "A\ud800"}, {"name": "invalid"}),
        ({"phone": "call me"}, {"phone": "invalid"}),
        ({"phone": "123"}, {"phone": "invalid"}),
        ({"addresses": "one"}, {"addresses": "invalid"}),
        ({"addresses": [1]}, {"addresses": "invalid"}),
        ({"addresses": ["x" * 501]}, {"addresses": "too_long"}),
        ({"addresses": ["a"] * 6}, {"addresses": "too_many"}),
    ]:
        r = pg_client.put(
            account_url(site),
            content=__import__("json").dumps(body),
            headers={**headers, "Content-Type": "application/json"},
        )
        assert code(r) == (422, "validation_failed"), (body, r.text)
        assert r.json()["error"]["details"] == {"fields": fields}
    assert get_account(pg_client, site, headers).json()["account"] == saved  # nothing changed

    r = put({})  # a PUT replaces: everything left out is cleared
    assert r.json()["account"] == {
        "email": "ada@example.com",
        "name": None,
        "phone": None,
        "addresses": [],
    }
    assert code(put({"name": "X"}, renderer_headers())) == (401, "session_expired")


def test_sign_out_revokes(pg_client, db_session):
    _, site = new_shop(db_session)
    one, two, three = (signed_in(pg_client, db_session, site) for _ in range(3))

    def sign_out(headers, body):
        return pg_client.post(account_url(site, "/sign-out"), json=body, headers=headers)

    assert code(sign_out(one, {"everywhere": "yes"})) == (422, "validation_failed")
    r = sign_out(one, {"everywhere": False})
    assert (r.status_code, r.content) == (204, b"")
    assert r.headers["cache-control"] == "no-store"
    assert code(get_account(pg_client, site, one)) == (401, "session_expired")
    assert get_account(pg_client, site, two).is_success

    assert sign_out(two, {"everywhere": True}).status_code == 204
    for headers in (two, three):
        assert code(get_account(pg_client, site, headers)) == (401, "session_expired")
    assert code(sign_out(two, {})) == (401, "session_expired")


def test_delete_ends_sessions_and_links_keeps_orders(pg_client, db_session):
    _, site = new_shop(db_session)
    order = paid_order(db_session, site)
    one = signed_in(pg_client, db_session, site)
    two = signed_in(pg_client, db_session, site)
    waiting = make_link(db_session, site)
    queued = make_link(db_session, site, status="queued", expires_at=None)
    bola = signed_in(pg_client, db_session, site, "bola@example.com")

    r = pg_client.post(account_url(site, "/delete"), json={}, headers=one)

    assert (r.status_code, r.content) == (204, b"")
    assert [a.email for a in accounts(db_session, site)] == ["bola@example.com"]
    for headers in (one, two):
        assert code(get_account(pg_client, site, headers)) == (401, "session_expired")
    assert code(consume(pg_client, site, waiting)) == (404, "link_invalid")
    assert code(peek(pg_client, site, queued)) == (404, "link_invalid")
    assert all(r.email is None for r in link_rows(db_session, site))
    assert get_account(pg_client, site, bola).is_success
    assert db_session.get(SiteOrder, order.id).buyer["email"] == "ada@example.com"
    # the same address signing in again sees its orders again
    again = signed_in(pg_client, db_session, site)
    assert [o["reference"] for o in get_account(pg_client, site, again).json()["orders"]] == [
        order.reference
    ]


def test_a_site_that_is_no_shop_answers_every_route_the_same(pg_client, db_session, monkeypatch):
    from app.core.config import settings

    _, site = new_shop(db_session)
    headers = signed_in(pg_client, db_session, site)
    token = make_link(db_session, site)
    monkeypatch.setattr(settings, "SITE_SIGN_IN_ENABLED", False)
    for method, path, body in [
        ("POST", "/link", {"email": "ada@example.com"}),
        ("POST", "/link/peek", {"token": token}),
        ("POST", "/link/consume", {"token": token}),
        ("GET", "", None),
        ("PUT", "", {}),
        ("POST", "/sign-out", {}),
        ("POST", "/delete", {}),
    ]:
        r = pg_client.request(method, account_url(site, path), json=body, headers=headers)
        assert code(r) == (404, "sign_in_unavailable"), path
        public = account_url(site, path).replace("--secure", "")
        r = pg_client.request(method, public, json=body, headers=headers)
        assert code(r) == (404, "site_not_found"), path
        r = pg_client.request(method, account_url(site, path), json=body, headers={})
        assert code(r) == (401, "unauthorized"), path
    assert sessions(db_session, site) == 1


def test_no_route_takes_a_token_or_email_in_its_url(pg_client, db_session, caplog):
    """The access log records the path and the query string."""
    from app.api.v1.endpoints import site_accounts

    assert len(site_accounts.router.routes) == 7
    for route in site_accounts.router.routes:
        assert [p.name for p in route.dependant.path_params] == ["host"], route.path
        assert route.dependant.query_params == [], route.path

    _, site = new_shop(db_session)
    token = make_link(db_session, site)
    lines: list[str] = []
    sink = logger.add(lines.append, level="TRACE", format="{message} {extra} {exception}")
    try:
        with caplog.at_level(logging.DEBUG):
            ask(pg_client, site, "private@example.com")
            peek(pg_client, site, token)
            session = consume(pg_client, site, token).json()["session"]
            headers = {**renderer_headers(), "X-Luran-Session": session}
            get_account(pg_client, site, headers)
            pg_client.put(account_url(site), json={"name": "Private Person"}, headers=headers)
    finally:
        logger.remove(sink)
    written = "\n".join(lines) + "\n".join(
        r.getMessage() for r in caplog.records if not r.name.startswith("httpx")
    )
    assert "/account/link/consume" in written, "the access log is captured"
    for secret in (token, session, "private@example.com", "ada@example.com", "Private Person"):
        assert secret not in written


@pytest.fixture
def world(pg_engine):
    """A committed shop on real connections; removed afterwards."""
    factory = sessionmaker(bind=pg_engine)
    db = factory()
    tenant, site = new_shop(db)
    ids = (tenant.id, site.id)
    yield factory, db, site
    db.rollback()
    db.execute(delete(Tenant).where(Tenant.id == ids[0]))  # cascades
    db.commit()
    db.close()


def _together(factory, site_id, jobs) -> list:
    """Run each `job(session, site)` on its own connection at once; returns results or exceptions."""
    results: list = [None] * len(jobs)
    gate = threading.Barrier(len(jobs))

    def run(i: int) -> None:
        session = factory()
        try:
            session.execute(text("SET lock_timeout = '10s'"))
            session.commit()
            site = session.get(Site, site_id)
            gate.wait(timeout=30)
            results[i] = jobs[i](session, site)
        except BaseException as exc:  # noqa: BLE001 - reported to the test thread
            results[i] = exc
        finally:
            session.close()

    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(jobs))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(t.is_alive() for t in threads)
    return results


def test_link_single_use_two_posts_one_session(world):
    factory, db, site = world
    for _ in range(5):
        token = make_link(db, site)

        def post(session, site, token=token):
            return buyer_signin.consume(session, site, token, None)

        results = _together(factory, site.id, [post] * 4)
        won = [r for r in results if isinstance(r, tuple)]
        lost = [r for r in results if isinstance(r, PublicApiError)]
        assert (len(won), len(lost)) == (1, 3), results
        assert {e.code for e in lost} == {"link_invalid"}
    assert len(accounts(db, site)) == 1
    assert sessions(db, site) == 5


def test_two_links_of_one_address_confirmed_at_once_do_not_deadlock(world):
    factory, db, site = world
    for _ in range(8):
        tokens = [make_link(db, site), make_link(db, site)]
        jobs = [lambda s, si, t=t: buyer_signin.consume(s, si, t, None) for t in tokens]
        results = _together(factory, site.id, jobs)
        assert sum(isinstance(r, tuple) for r in results) == 1, results
        assert all(isinstance(r, tuple | PublicApiError) for r in results), results
