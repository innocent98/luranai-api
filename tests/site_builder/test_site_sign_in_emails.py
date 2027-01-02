"""Slice D: the sign-in email. A fresh token whose hash alone is kept, nothing a visitor typed, and
nothing personal in a log. SMTP is the only thing replaced."""

import asyncio
import hashlib
import logging
import re
from datetime import UTC, datetime, timedelta

import pytest
from loguru import logger

from app.core.config import settings
from app.db.models.site import SiteStatus
from app.db.models.site_commerce import SiteSession
from app.services.email_service import EmailService
from app.site_builder import buyer_signin
from app.workers import site_sign_in_emails as worker
from tests.site_builder.buyer_helpers import (  # noqa: F401  (fixtures)
    link_rows,
    new_shop,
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
