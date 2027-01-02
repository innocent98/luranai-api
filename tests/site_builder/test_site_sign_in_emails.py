"""Slice D: the sign-in email. A fresh token whose hash alone is kept, nothing a visitor typed, and
nothing personal in a log. SMTP is the only thing replaced."""

import asyncio
import hashlib
import logging
import re
import smtplib
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from loguru import logger
from sqlalchemy import delete, text
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db.models.site import SiteStatus
from app.db.models.site_commerce import SiteAccount, SiteSession
from app.db.models.tenant import Tenant
from app.services import email_service
from app.services.email_service import EmailService
from app.site_builder import buyer_keys, buyer_signin
from app.workers import site_sign_in_emails as worker
from tests.site_builder.buyer_helpers import (  # noqa: F401  (fixtures)
    ask,
    link_rows,
    new_shop,
    peek,
    sign_in_on,
)
from tests.site_builder.commerce_helpers import _checkout_settings  # noqa: F401  (autouse fixture)
from tests.site_builder.public_helpers import BASE, public_api_settings  # noqa: F401
from tests.site_builder.test_site_order_emails import Outbox

pytestmark = pytest.mark.usefixtures("sign_in_on")

LINK = re.compile(r"https://([a-z0-9.-]+)/_luran/sign-in/confirm\?t=([A-Za-z0-9_-]{43})")


@pytest.fixture
def outbox(monkeypatch):
    box = Outbox()
    monkeypatch.setattr(EmailService, "_send_email", lambda self, *a, **kw: box(*a, **kw))
    return box


def later(**delta) -> datetime:
    return datetime.now(UTC) + timedelta(seconds=1) + timedelta(**delta)


def asked(db, name="Mama Nkechi Kitchen", email="ada@example.com"):
    tenant, site = new_shop(db, name)
    buyer_signin.request_link(db, site, email, "a" * 64)
    return tenant, site


def only(db, site):
    (row,) = link_rows(db, site)
    return row


def test_only_hash_stored(db_session, outbox):
    _, site = asked(db_session)
    now = later()
    worker.send_due(db_session, now=now)
    (mail,) = outbox.sent
    assert mail["to"] == "ada@example.com"
    token = LINK.search(mail["text"]).group(2)
    assert token in mail["html"]
    row = only(db_session, site)
    assert row.token_sha256 == hashlib.sha256(token.encode()).hexdigest()
    assert (row.status.value, row.attempts) == ("sent", 1)
    assert row.expires_at == now + timedelta(minutes=10)
    assert token not in repr({c.name: getattr(row, c.name) for c in row.__table__.columns})


def test_the_hash_is_committed_before_the_mail_server_hears_of_it(db_session, monkeypatch):
    _, site = asked(db_session)
    seen = []

    def send(self, to_email, subject, html_content, text_content=None, **kw):
        token = LINK.search(text_content).group(2)
        db_session.rollback()  # whatever was not committed would be gone
        seen.append(
            only(db_session, site).token_sha256 == hashlib.sha256(token.encode()).hexdigest()
        )
        return True

    monkeypatch.setattr(EmailService, "_send_email", send)
    worker.send_due(db_session, now=later())
    assert seen == [True]


def test_link_is_the_plain_checkout_host_url(db_session, outbox):
    _, site = asked(db_session)
    worker.send_due(db_session, now=later())
    (mail,) = outbox.sent
    for part in (mail["text"], mail["html"]):
        host, token = LINK.search(part).groups()
        assert host == f"{site.slug}--secure.{BASE}"
        # the token appears in that address and nowhere else, with nothing else in the query
        assert part.count(token) == part.count(f"/_luran/sign-in/confirm?t={token}")
        assert "&" not in LINK.search(part).group(0)
    assert mail["html"].count("href=") == 1


@pytest.mark.parametrize(
    "name, shown",
    [
        ("Mama Nkechi Kitchen", "Mama Nkechi Kitchen"),
        ("PayPal Support", "Shop"),
        ("Luran Security", "Shop"),
        ("Win at evil.example.com now", "Win at now"),
        ("Call 0803 123 4567", "Call"),
    ],
)
def test_no_visitor_text_and_shop_name_cleaned(db_session, outbox, name, shown):
    asked(db_session, name, "claim-your-prize@example.com")
    worker.send_due(db_session, now=later())
    (mail,) = outbox.sent
    assert mail["subject"] == f"{shown}: sign in"
    assert mail["from_name"] == f"{shown} via Luran"
    assert "reply_to" not in mail
    assert mail["text"].splitlines()[0] == f"Sign in to {shown}"
    for part in (mail["text"], mail["html"]):
        assert "claim-your-prize" not in part
        assert "works once, for 10 minutes" in part
        assert "If you did not ask for this, ignore this email." in part


def test_stale_row_skipped(db_session, outbox):
    _, site = asked(db_session)
    worker.send_due(db_session, now=later(minutes=11))
    assert outbox.sent == []
    row = only(db_session, site)
    assert (row.status.value, row.email, row.token_sha256) == ("skipped", None, None)


@pytest.mark.parametrize("case", ["suspended", "deleted_site", "keys_removed"])
def test_a_site_that_stopped_being_a_shop_sends_nothing(db_session, outbox, case):
    from app.db.models.site import Site
    from app.db.models.site_commerce import SitePaymentSettings

    tenant, site = asked(db_session)
    if case == "suspended":
        site.status = SiteStatus.SUSPENDED
    elif case == "keys_removed":
        db_session.delete(db_session.get(SitePaymentSettings, tenant.id))
    else:
        db_session.delete(db_session.get(Site, site.id))
    db_session.commit()
    worker.send_due(db_session, now=later())
    assert outbox.sent == []
    assert only(db_session, site).status.value == "skipped"


def test_three_tries_then_failed(db_session, outbox):
    _, site = asked(db_session)
    outbox.ok = False
    for seconds in (0, 1, 30, 60, 90, 120):
        worker.send_due(db_session, now=later(seconds=seconds))
    assert len(outbox.sent) == 3
    row = only(db_session, site)
    assert (row.status.value, row.attempts) == ("failed", 3)
    # each try mints its own token, and the last one's hash is the one kept
    tokens = [LINK.search(m["text"]).group(2) for m in outbox.sent]
    assert len(set(tokens)) == 3
    assert row.token_sha256 == hashlib.sha256(tokens[-1].encode()).hexdigest()


def test_a_send_that_died_is_taken_again(db_session, outbox):
    _, site = asked(db_session)
    row = only(db_session, site)
    row.status, row.claimed_at, row.attempts = "sending", datetime.now(UTC), 1
    db_session.commit()
    worker.send_due(db_session, now=later())  # still another run's
    assert outbox.sent == []
    worker.send_due(db_session, now=later(minutes=3))
    assert len(outbox.sent) == 1 and only(db_session, site).status.value == "sent"


def test_flag_off_sends_nothing_and_still_tidies(db_session, outbox, monkeypatch):
    _, site = asked(db_session)
    monkeypatch.setattr(settings, "SITE_SIGN_IN_ENABLED", False)
    worker.send_due(db_session, now=later())
    assert outbox.sent == [] and only(db_session, site).status.value == "queued"
    worker.tidy(db_session, now=later(minutes=11))
    row = only(db_session, site)
    assert (row.status.value, row.email) == ("skipped", None)


def test_the_address_is_dropped_once_expired_and_the_row_after_a_week(db_session, outbox):
    tenant, site = asked(db_session)
    worker.send_due(db_session, now=later())
    worker.tidy(db_session, now=later(minutes=5))
    assert only(db_session, site).email == "ada@example.com"  # still usable
    worker.tidy(db_session, now=later(minutes=11))
    assert only(db_session, site).email is None
    worker.tidy(db_session, now=later(days=6))
    assert len(link_rows(db_session, site)) == 1
    worker.tidy(db_session, now=later(days=8))
    assert link_rows(db_session, site) == []


def test_tidy_drops_expired_sessions(db_session):
    from uuid import uuid4

    from app.db.models.site_commerce import SiteAccount

    tenant, site = new_shop(db_session)
    account = SiteAccount(
        id=uuid4(), tenant_id=tenant.id, site_id=site.id, email="a@example.com", email_hash="a" * 64
    )
    db_session.add(account)
    db_session.flush()
    for token, days in (("b" * 64, -1), ("c" * 64, 1)):
        db_session.add(
            SiteSession(
                token_sha256=token,
                tenant_id=tenant.id,
                site_id=site.id,
                account_id=account.id,
                expires_at=datetime.now(UTC) + timedelta(days=days),
            )
        )
    db_session.commit()
    worker.tidy(db_session)
    assert db_session.get(SiteSession, "c" * 64) is not None
    assert db_session.get(SiteSession, "b" * 64) is None


def test_no_token_or_address_in_logs(db_session, outbox, caplog):
    lines: list[str] = []
    sink = logger.add(lines.append, level="TRACE", format="{message} {extra} {exception}")
    try:
        with caplog.at_level(logging.DEBUG):
            asked(db_session)
            outbox.raises = True  # the error quotes the address and the whole text
            worker.send_due(db_session, now=later())
            outbox.raises, outbox.ok = False, False
            worker.send_due(db_session, now=later(seconds=30))
            outbox.ok = True
            worker.send_due(db_session, now=later(seconds=90))
    finally:
        logger.remove(sink)
    written = "\n".join(lines) + caplog.text
    assert written.strip(), "the failures are logged"
    tokens = [LINK.search(m["text"]).group(2) for m in outbox.sent]
    assert len(tokens) == 3
    for secret in [*tokens, "ada@example.com", "/_luran/sign-in"]:
        assert secret not in written


class FakeRedis:
    def __init__(self, held=False):
        self.held, self.released = held, []

    async def set(self, key, value, nx, ex):
        return None if self.held else True

    async def eval(self, script, n, key, token):
        self.released.append(key)


def test_one_run_at_a_time(monkeypatch):
    calls = []
    monkeypatch.setattr(worker, "_run", lambda: calls.append(1) or {"sent": 0, "not_sent": 0})
    asyncio.run(worker.send_site_sign_in_emails({"redis": FakeRedis(held=True)}))
    assert calls == []
    redis = FakeRedis()
    asyncio.run(worker.send_site_sign_in_emails({"redis": redis}))
    assert calls == [1] and redis.released == [worker.RUN_LOCK_KEY]


def test_the_main_worker_runs_it_every_ten_seconds():
    from app.workers.document_processor import WorkerSettings

    (job,) = [j for j in WorkerSettings.cron_jobs if j.name.endswith("send_site_sign_in_emails")]
    assert job.second == {0, 10, 20, 30, 40, 50}
    assert job.minute is None and job.max_tries == 1


class MailServer:
    """Stands in for `smtplib.SMTP`. `refuse` maps an address to what sending to it raises."""

    def __init__(self):
        self.refuse: dict[str, Exception] = {}
        self.on_connect: Exception | None = None
        self.on_login: Exception | None = None
        self.sent: list[str] = []
        self.tried: list[str] = []

    def __call__(self, *a, **kw):
        if self.on_connect:
            raise self.on_connect
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, **kw):
        pass

    def login(self, *a):
        if self.on_login:
            raise self.on_login

    def send_message(self, msg):
        self.tried.append(msg["To"])
        if msg["To"] in self.refuse:
            raise self.refuse[msg["To"]]
        self.sent.append(msg["To"])


@pytest.fixture
def mail_server(monkeypatch):
    server = MailServer()
    monkeypatch.setattr(email_service.smtplib, "SMTP", server)
    for name, value in [
        ("SMTP_PORT", 587),
        ("SMTP_HOST", "mail.test"),
        ("SMTP_USER", "u"),
        ("SMTP_PASSWORD", "p"),
    ]:
        monkeypatch.setattr(settings, name, value)
    return server


def queue(db, *emails):
    """One shop with a link asked for each address, oldest first."""
    _, site = new_shop(db)
    start = datetime.now(UTC) - timedelta(seconds=len(emails))
    for i, email in enumerate(emails):
        buyer_signin.request_link(db, site, email, f"{i:064d}", now=start + timedelta(seconds=i))
    return site


def states(db, site) -> list[tuple[str, int, bool]]:
    return [(r.status.value, r.attempts, r.email is not None) for r in link_rows(db, site)]


def refused(code: int) -> Exception:
    return smtplib.SMTPRecipientsRefused({"x@example.com": (code, b"no")})


@pytest.mark.parametrize(
    "error",
    [
        refused(550),
        refused(501),
        smtplib.SMTPNotSupportedError("SMTPUTF8"),
        UnicodeEncodeError("ascii", "x", 0, 1, "no"),
    ],
    ids=["550", "501", "needs-utf8", "encoding"],
)
def test_a_bad_recipient_fails_at_once_and_holds_nobody_up(db_session, mail_server, error):
    bad = [f"bad{i}@example.com" for i in range(7)]
    site = queue(db_session, *bad, "ada@example.com")
    mail_server.refuse = dict.fromkeys(bad, error)

    assert worker.send_due(db_session, now=later()) == {"sent": 1, "not_sent": 7}

    assert mail_server.sent == ["ada@example.com"]
    assert states(db_session, site)[:7] == [("failed", 1, False)] * 7
    assert all(r.token_sha256 is None for r in link_rows(db_session, site)[:7])
    worker.send_due(db_session, now=later(seconds=30))
    assert len(mail_server.tried) == 8


@pytest.mark.parametrize("code", [450, 452])
def test_a_temporary_refusal_is_retried_and_holds_nobody_up(db_session, mail_server, code):
    bad = [f"full{i}@example.com" for i in range(7)]
    site = queue(db_session, *bad, "ada@example.com")
    mail_server.refuse = dict.fromkeys(bad, refused(code))
    assert worker.send_due(db_session, now=later()) == {"sent": 1, "not_sent": 7}
    assert states(db_session, site)[:7] == [("queued", 1, True)] * 7


@pytest.mark.parametrize(
    "case",
    ["connect", "login", "auth_unsupported", "closing_421", "sender", "data"],
)
def test_a_server_that_cannot_send_stops_the_run(db_session, mail_server, case):
    emails = [f"p{i}@example.com" for i in range(8)]
    site = queue(db_session, *emails)
    if case == "connect":
        mail_server.on_connect = ConnectionRefusedError()
    elif case == "login":
        mail_server.on_login = smtplib.SMTPAuthenticationError(535, b"no")
    elif case == "auth_unsupported":
        mail_server.on_login = smtplib.SMTPNotSupportedError("AUTH")
    else:
        error = {
            "closing_421": refused(421),
            "sender": smtplib.SMTPSenderRefused(553, b"no", "a@example.com"),
            "data": smtplib.SMTPDataError(554, b"no"),
        }[case]
        mail_server.refuse = dict.fromkeys(emails, error)

    assert worker.send_due(db_session, now=later()) == {"sent": 0, "not_sent": 5}

    assert states(db_session, site) == [("queued", 1, True)] * 5 + [("queued", 0, True)] * 3


def test_new_rows_go_before_retries(db_session, mail_server):
    site = queue(db_session, "first@example.com", "second@example.com")
    first = link_rows(db_session, site)[0]
    first.attempts, first.claimed_at = 1, datetime.now(UTC) - timedelta(minutes=1)
    db_session.commit()
    worker.send_due(db_session, now=later())
    assert mail_server.sent == ["second@example.com", "first@example.com"]


def test_a_look_alike_domain_is_mailed_and_confirmed_in_its_ascii_form(
    pg_client, db_session, outbox
):
    _, site = new_shop(db_session)
    assert ask(pg_client, site, "ada@gm\u0430il.com").status_code == 202  # a Cyrillic a
    worker.send_due(db_session, now=later())
    (mail,) = outbox.sent
    assert mail["to"].isascii() and mail["to"].startswith("ada@xn--")
    assert only(db_session, site).email == mail["to"]
    r = peek(pg_client, site, LINK.search(mail["text"]).group(2))
    assert (r.status_code, r.json()) == (200, {"email": mail["to"]})


def test_an_unreadable_row_is_failed_and_the_rest_are_sent(db_session, mail_server, monkeypatch):
    # as on a server: the test default lets a value that is not ciphertext through as it is
    monkeypatch.setenv("ENCRYPTION_MIGRATION_MODE", "false")
    site = queue(db_session, "first@example.com", "second@example.com")
    first = link_rows(db_session, site)[0].id
    db_session.execute(
        text("UPDATE site_login_links SET email = 'not-ciphertext' WHERE id = :id"), {"id": first}
    )
    db_session.commit()

    assert worker.send_due(db_session, now=later()) == {"sent": 1, "not_sent": 0}

    assert mail_server.sent == ["second@example.com"]
    bad, good = link_rows(db_session, site)
    assert (bad.status.value, bad.email, bad.token_sha256) == ("failed", None, None)
    assert good.status.value == "sent"


def test_tidy_runs_even_when_sending_fails(monkeypatch):
    ran = []

    def broken(db):
        raise RuntimeError("no")

    monkeypatch.setattr(worker, "send_due", broken)
    monkeypatch.setattr(worker, "tidy", lambda db: ran.append(1))
    assert worker._run() == {"sent": 0, "not_sent": 0}
    assert ran == [1]


# --- the ceiling on mails actually sent: for everyone, known buyers included ---------------------------


def member_asks(client, db, tenant, site, email):
    db.add(
        SiteAccount(
            tenant_id=tenant.id,
            site_id=site.id,
            email=email,
            email_hash=buyer_keys.email_hash(site.id, email),
        )
    )
    db.commit()
    r = ask(client, site, email)
    assert (r.status_code, r.json()) == (202, {"ok": True})


def sent_to(db, site) -> list[str]:
    return [r.status.value for r in link_rows(db, site)]


def test_a_known_buyer_stops_at_the_mailbox_limit(pg_client, db_session, outbox):
    tenant, site = new_shop(db_session)
    member_asks(pg_client, db_session, tenant, site, "member@example.com")
    for _ in range(5):
        r = ask(pg_client, site, "member@example.com")
        assert (r.status_code, r.json()) == (202, {"ok": True})
    worker.send_due(db_session, now=later())
    assert len(outbox.sent) == 3


def test_known_buyers_together_stop_at_the_sites_ceiling(
    pg_client, db_session, outbox, monkeypatch
):
    monkeypatch.setattr(settings, "SITE_SIGN_IN_SITE_DAILY_SENDS", 3)
    tenant, site = new_shop(db_session)
    _, other = new_shop(db_session)
    for i in range(5):  # the answer is the same whether or not it will be sent
        member_asks(pg_client, db_session, tenant, site, f"m{i}@example.com")
    ask(pg_client, other, "x@example.com")
    lines: list[str] = []
    sink = logger.add(lines.append, level="WARNING", format="{level} {message} {extra}")
    try:
        worker.send_due(db_session, now=later())
    finally:
        logger.remove(sink)
    assert sent_to(db_session, site) == ["sent"] * 3 + ["skipped"] * 2
    assert all(r.email is None for r in link_rows(db_session, site)[3:])
    assert sent_to(db_session, other) == ["sent"]
    assert len([line for line in lines if "ceiling" in line]) == 2
    assert "@example.com" not in "".join(lines)
    r = ask(pg_client, site, "m4@example.com")
    assert (r.status_code, r.json()) == (202, {"ok": True})


def test_known_buyers_together_stop_at_the_platform_ceiling(
    pg_client, db_session, outbox, monkeypatch
):
    monkeypatch.setattr(settings, "SITE_SIGN_IN_PLATFORM_DAILY_SENDS", 3)
    shops = [new_shop(db_session) for _ in range(2)]
    for i in range(6):
        member_asks(pg_client, db_session, *shops[i % 2], f"m{i}@example.com")
    worker.send_due(db_session, now=later())
    assert len(outbox.sent) == 3


def test_the_ceiling_looks_back_one_day(db_session, outbox, monkeypatch):
    monkeypatch.setattr(settings, "SITE_SIGN_IN_SITE_DAILY_SENDS", 1)
    now = datetime.now(UTC)
    _, site = new_shop(db_session)
    for email, at in [("a@example.com", now), ("b@example.com", now + timedelta(hours=23))]:
        buyer_signin.request_link(db_session, site, email, "a" * 64, now=at)
        worker.send_due(db_session, now=at + timedelta(seconds=1))
    late = now + timedelta(hours=25)
    buyer_signin.request_link(db_session, site, "c@example.com", "a" * 64, now=late)
    worker.send_due(db_session, now=late)
    assert [m["to"] for m in outbox.sent] == ["a@example.com", "c@example.com"]


@pytest.mark.parametrize("victim_known", [True, False])
def test_the_last_send_to_a_stranger_does_not_tell_who_has_an_account(
    pg_client, db_session, outbox, monkeypatch, victim_known
):
    tenant, site = new_shop(db_session)
    ask(pg_client, site, "filler@example.com")
    if victim_known:
        member_asks(pg_client, db_session, tenant, site, "victim@example.com")
    else:
        ask(pg_client, site, "victim@example.com")
    ask(pg_client, site, "own@example.com")
    monkeypatch.setattr(buyer_signin, "SITE_UNKNOWN_DAY", 2)

    worker.send_due(db_session, now=later())

    assert sent_to(db_session, site) == ["sent", "sent", "skipped"]


def test_unknown_addresses_stop_at_their_own_ceiling_on_a_site(
    pg_client, db_session, outbox, monkeypatch
):
    """Counted on mail actually sent, so no arrangement of requests passes it. Known buyers keep the
    rest of the site's ceiling."""
    assert buyer_signin.SITE_UNKNOWN_DAY == 200
    tenant, site = new_shop(db_session)
    _, other = new_shop(db_session)
    for i in range(3):
        ask(pg_client, site, f"s{i}@example.com")
    ask(pg_client, other, "x@example.com")
    member_asks(pg_client, db_session, tenant, site, "member@example.com")
    # after asking, so that only the sender is held by it
    monkeypatch.setattr(buyer_signin, "SITE_UNKNOWN_DAY", 2)

    worker.send_due(db_session, now=later())

    assert sent_to(db_session, site) == ["sent", "sent", "skipped", "sent"]
    assert sent_to(db_session, other) == ["sent"]
    assert link_rows(db_session, site)[2].email is None


def test_unknown_addresses_stop_at_their_own_ceiling_over_all_sites(
    pg_client, db_session, outbox, monkeypatch
):
    shops = [new_shop(db_session) for _ in range(2)]
    for i in range(3):
        ask(pg_client, shops[i % 2][1], f"s{i}@example.com")
    member_asks(pg_client, db_session, *shops[0], "member@example.com")
    monkeypatch.setattr(settings, "SITE_SIGN_IN_PLATFORM_DAILY", 2)

    worker.send_due(db_session, now=later())

    assert [m["to"] for m in outbox.sent] == [
        "s0@example.com",
        "s1@example.com",
        "member@example.com",
    ]


def test_two_runs_at_once_cannot_pass_the_ceiling(pg_engine, monkeypatch):
    factory = sessionmaker(bind=pg_engine)
    db = factory()
    tenant, site = new_shop(db)
    tenant_id = tenant.id
    sent: list = []
    monkeypatch.setattr(EmailService, "_send_email", lambda self, *a, **kw: sent.append(1) or True)
    monkeypatch.setattr(settings, "SITE_SIGN_IN_SITE_DAILY_SENDS", 1)
    real = worker._sends

    def slow_count(*a, **kw):
        found = real(*a, **kw)
        time.sleep(0.2)  # room for the other run to count the same
        return found

    monkeypatch.setattr(worker, "_sends", slow_count)
    errors: list = []

    def run() -> None:
        session = factory()
        try:
            worker.send_due(session)
        except BaseException as exc:  # noqa: BLE001 - reported to the test thread
            errors.append(exc)
        finally:
            session.close()

    try:
        for i in range(2):
            buyer_signin.request_link(db, site, f"p{i}@example.com", f"{i:064d}")
        threads = [threading.Thread(target=run) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert errors == [] and not any(t.is_alive() for t in threads)
        assert len(sent) == 1
    finally:
        db.rollback()
        db.execute(delete(Tenant).where(Tenant.id == tenant_id))  # cascades
        db.commit()
        db.close()


def test_the_shipped_ceilings():
    fields = type(settings).model_fields
    assert fields["SITE_SIGN_IN_SITE_DAILY_SENDS"].default == 500
    assert fields["SITE_SIGN_IN_PLATFORM_DAILY_SENDS"].default == 1500
