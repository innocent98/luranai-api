"""Slice C: the order emails. One per order and stage, a bounded number per site and day, nothing a
stranger can be scammed with, and nothing personal in a log. SMTP is the only thing replaced."""

import asyncio
import logging
import re
import threading
import time
import unicodedata
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import redis.asyncio as aioredis
from loguru import logger
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, settings
from app.db.models.audit import AuditLog
from app.db.models.site import Site, SiteStatus
from app.db.models.site_commerce import (
    EmailKind,
    EmailStatus,
    OrderStage,
    SiteOrderEmail,
    SiteOrderLink,
)
from app.db.models.tenant import Tenant, TenantStatus
from app.db.models.user import UserRole
from app.services.email_service import EmailService
from app.site_builder import brands, order_emails, order_links, orders
from app.workers import site_order_emails as worker
from tests.entitlements.helpers import make_tenant, make_user
from tests.site_builder.commerce_helpers import (
    BUYER,
    _checkout_settings,  # noqa: F401  (autouse fixture)
    make_order,
)
from tests.site_builder.public_helpers import public_api_settings  # noqa: F401  (autouse fixture)
from tests.site_builder.test_site_shop_concurrency import race

LINK = re.compile(r"https://([a-z0-9.-]+)/_luran/order\?t=([A-Za-z0-9_-]{43})")


class Outbox:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.ok = True
        self.raises = False
        self.delay = 0.0
        self.results: list[bool] = []  # used up first, then `ok`

    def __call__(self, to_email, subject, html_content, text_content=None, **kw) -> bool:
        time.sleep(self.delay)
        mail = {"to": to_email, "subject": subject, "html": html_content, "text": text_content}
        self.sent.append(mail | kw)
        if self.raises:
            raise RuntimeError(f"refused {to_email} {text_content}")
        return self.results.pop(0) if self.results else self.ok


@pytest.fixture
def outbox(monkeypatch):
    box = Outbox()
    monkeypatch.setattr(EmailService, "_send_email", lambda self, *a, **kw: box(*a, **kw))
    return box


@pytest.fixture(autouse=True)
def emails_on(monkeypatch):
    monkeypatch.setattr(settings, "SITE_ORDER_EMAILS_ENABLED", True)
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://app.example.test/")


def later(**delta) -> datetime:
    return datetime.now(UTC) + timedelta(seconds=1) + timedelta(**delta)


def new_shop(db, name="Mama Nkechi Kitchen"):
    tenant = make_tenant(db, "professional")
    admin, _ = make_user(db, tenant)
    site = Site(id=uuid4(), tenant_id=tenant.id, name=name, slug=f"shop-{uuid4().hex[:12]}")
    db.add(site)
    db.commit()
    return tenant, admin, site


@pytest.fixture
def shop(db_session):
    return new_shop(db_session)


def paid_order(db, tenant, site, **kw):
    kw.setdefault("stage", "received")
    return make_order(
        db,
        tenant,
        site,
        status="paid",
        paid_at=datetime.now(UTC),
        mode=kw.pop("mode", "live"),
        **kw,
    )


def queue(db, order, *kinds) -> None:
    order_emails.queue(db, order, *kinds)
    db.commit()


PAID = (EmailKind.PAID_BUYER, EmailKind.PAID_OWNER)


def rows(db, order) -> dict[str, SiteOrderEmail]:
    found = db.execute(
        select(SiteOrderEmail)
        .where(SiteOrderEmail.order_id == order.id)
        .execution_options(populate_existing=True)
    ).scalars()
    return {row.kind.value: row for row in found}


def statuses(db, order) -> dict[str, str]:
    return {kind: row.status.value for kind, row in rows(db, order).items()}


def test_one_per_order_and_stage(db_session, shop, outbox):
    tenant, admin, site = shop
    order = paid_order(db_session, tenant, site)
    # the owner's row is queued first: the buyer's still goes first
    queue(db_session, order, EmailKind.PAID_OWNER)
    queue(db_session, order, EmailKind.PAID_BUYER)
    worker.send_due(db_session, now=later())
    worker.send_due(db_session, now=later())  # nothing is left
    buyer, owner = outbox.sent
    assert (buyer["to"], owner["to"]) == (BUYER["email"], admin.email)
    assert buyer["subject"] == "Mama Nkechi Kitchen: Order received"
    assert owner["subject"] == "Mama Nkechi Kitchen: New paid order"
    assert buyer["from_name"] == owner["from_name"] == "Mama Nkechi Kitchen via Luran"
    assert "reply_to" not in buyer and "reply_to" not in owner

    host, token = LINK.search(buyer["text"]).groups()
    assert host == f"{site.slug}--secure.sites.test"
    assert order_links.find(db_session, site.id, token).id == order.id
    assert token in buyer["html"]
    for part in (buyer["text"], buyer["html"]):
        assert order.reference in part and "Jollof rice (family pack)" in part
        assert "NGN 5,000.00" in part and "refund" not in part.lower()
    for part in (owner["text"], owner["html"]):
        assert order.reference in part and "NGN 5,000.00" in part
        assert "https://app.example.test/dashboard/orders" in part
        assert "/_luran/order" not in part
        for value in BUYER.values():
            assert value not in part

    orders.set_stage(db_session, tenant.id, order.id, OrderStage.PACKED)
    orders.set_stage(db_session, tenant.id, order.id, OrderStage.PACKED)  # a double click
    worker.send_due(db_session, now=later())
    orders.set_stage(db_session, tenant.id, order.id, OrderStage.CANCELLED)
    worker.send_due(db_session, now=later())
    packed, cancelled = outbox.sent[2:]
    assert packed["subject"] == "Mama Nkechi Kitchen: Your order is packed"
    assert cancelled["subject"] == "Mama Nkechi Kitchen: Your order was cancelled"
    refund = "This email does not refund you. The shop handles refunds."
    assert refund in cancelled["text"] and refund in cancelled["html"]
    again = LINK.search(packed["text"]).group(2)
    assert again != token  # every send makes a new link, and the old one still works
    assert order_links.find(db_session, site.id, token).id == order.id
    assert statuses(db_session, order) == dict.fromkeys(
        ("paid_buyer", "paid_owner", "packed", "cancelled"), "sent"
    )
    with pytest.raises(IntegrityError):
        queue(db_session, order, EmailKind.PACKED)
    db_session.rollback()


def test_a_test_order_says_so_in_the_subject(db_session, shop, outbox):
    tenant, _, site = shop
    queue(db_session, paid_order(db_session, tenant, site, mode="test"), EmailKind.SHIPPED)
    worker.send_due(db_session, now=later())
    assert outbox.sent[0]["subject"] == "[TEST] Mama Nkechi Kitchen: Your order has shipped"


def test_limit_200_defers_not_drops(db_session, shop, outbox):
    assert Settings.model_fields["SITE_ORDER_EMAILS_PER_SITE_PER_DAY"].default == 200
    tenant, _, site = shop
    now = later()
    for n in range(199):  # sent in the last day
        earlier = paid_order(db_session, tenant, site)
        db_session.add(
            SiteOrderEmail(
                tenant_id=tenant.id,
                site_id=site.id,
                order_id=earlier.id,
                kind=EmailKind.PAID_BUYER,
                status=EmailStatus.SENT,
                attempts=1,
                claimed_at=now - timedelta(hours=1, seconds=n),
            )
        )
    db_session.commit()
    first = paid_order(db_session, tenant, site)
    second = paid_order(db_session, tenant, site)
    queue(db_session, first, *PAID)
    queue(db_session, second, *PAID)
    other_tenant, _, other_site = new_shop(db_session, "Second Shop")
    elsewhere = paid_order(db_session, other_tenant, other_site)
    queue(db_session, elsewhere, EmailKind.PAID_BUYER)

    at = later()
    worker.send_due(db_session, now=at)
    assert len(outbox.sent) == 2  # the 200th of this shop, and the other shop's: not clogged
    assert statuses(db_session, elsewhere) == {"paid_buyer": "sent"}
    waiting = [
        row
        for order in (first, second)
        for row in rows(db_session, order).values()
        if row.status == EmailStatus.QUEUED
    ]
    assert len(waiting) == 3
    for row in waiting:
        assert row.next_attempt_at == at + timedelta(hours=1)
        assert row.attempts == 0 and row.claimed_at is None

    worker.send_due(db_session, now=at + timedelta(hours=25))
    assert len(outbox.sent) == 5
    assert statuses(db_session, first) == statuses(db_session, second)
    assert set(statuses(db_session, first).values()) == {"sent"}


def test_retry_then_failed(db_session, shop, outbox):
    """Sparse retries (1 min, 10 min, 1, 3, 8, 24, 48 h), none past 71 hours, then `failed`."""
    tenant, _, site = shop
    order = paid_order(db_session, tenant, site)
    queue(db_session, order, EmailKind.PAID_BUYER)
    outbox.ok = False
    created = rows(db_session, order)["paid_buyer"].created_at
    at = later()

    def run(when):
        worker.send_due(db_session, now=when)
        row = rows(db_session, order)["paid_buyer"]
        return len(outbox.sent), row.status.value, row.attempts, row.next_attempt_at

    gaps = [
        timedelta(minutes=1),
        timedelta(minutes=10),
        timedelta(hours=1),
        timedelta(hours=3),
        timedelta(hours=8),
        timedelta(hours=24),
    ]
    for attempt, gap in enumerate(gaps, start=1):
        assert run(at) == (attempt, "queued", attempt, at + gap)
        assert run(at + gap - timedelta(seconds=1))[0] == attempt
        at += gap
    # the 48 hour wait would end past the row's life: the last try is brought forward
    last = created + timedelta(hours=71)
    assert run(at) == (7, "queued", 7, last)
    assert run(last - timedelta(seconds=1))[0] == 7
    assert run(last)[:3] == (8, "failed", 8)
    assert run(created + timedelta(hours=80))[:3] == (8, "failed", 8)
    assert len({LINK.search(m["text"]).group(2) for m in outbox.sent}) == 8


def test_a_long_outage_loses_nothing(db_session, shop, outbox):
    tenant, _, site = shop
    order = paid_order(db_session, tenant, site)
    queue(db_session, order, EmailKind.PAID_BUYER)
    outbox.ok = False
    start = later()
    for minutes in (0, 1, 11, 71, 251, 731):
        worker.send_due(db_session, now=start + timedelta(minutes=minutes))
    outbox.ok = True
    worker.send_due(db_session, now=start + timedelta(minutes=2171))  # 36 hours on
    assert statuses(db_session, order) == {"paid_buyer": "sent"}
    assert rows(db_session, order)["paid_buyer"].attempts == 7


def test_every_attempt_is_charged_to_the_daily_limit(db_session, shop, outbox, monkeypatch):
    monkeypatch.setattr(settings, "SITE_ORDER_EMAILS_PER_SITE_PER_DAY", 3)
    tenant, _, site = shop
    bad = paid_order(db_session, tenant, site)
    queue(db_session, bad, EmailKind.PAID_BUYER)
    outbox.ok = False
    start = later()
    worker.send_due(db_session, now=start)
    worker.send_due(db_session, now=start + timedelta(minutes=1))  # two of the three used
    good = paid_order(db_session, tenant, site)
    other = paid_order(db_session, tenant, site)
    queue(db_session, good, EmailKind.PAID_BUYER)
    queue(db_session, other, EmailKind.PAID_BUYER)
    outbox.ok = True
    worker.send_due(db_session, now=start + timedelta(minutes=2))
    assert len(outbox.sent) == 3
    worker.send_due(db_session, now=start + timedelta(minutes=12))  # the bad one's retry waits too
    assert len(outbox.sent) == 3
    assert rows(db_session, bad)["paid_buyer"].attempts == 2
    assert sorted([statuses(db_session, o)["paid_buyer"] for o in (good, other)]) == [
        "queued",
        "sent",
    ]


def queued_in_turn(db, shops: int, each: int) -> list:
    """`each` buyer rows for each of `shops` shops, queued A, B, C, A, B, C..."""
    made = [new_shop(db, f"Shop number {chr(65 + n)}") for n in range(shops)]
    out = []
    for _ in range(each):
        for tenant, _, site in made:
            order = paid_order(db, tenant, site)
            queue(db, order, EmailKind.PAID_BUYER)
            out.append(order)
    return out


def tried(db, queued) -> int:
    return sum(rows(db, o)["paid_buyer"].attempts for o in queued)


@pytest.mark.parametrize("shops", [1, 2])
def test_bad_addresses_at_one_or_two_shops_stop_nobody(db_session, outbox, shops):
    queued = queued_in_turn(db_session, shops, 8 // shops)
    outbox.ok = False
    worker.send_due(db_session, now=later())
    assert len(outbox.sent) == tried(db_session, queued) == 8


def test_five_failures_in_a_row_over_three_shops_end_the_run(db_session, outbox):
    queued = queued_in_turn(db_session, 3, 4)
    # four fail, one goes, then the server is down: the count starts again after a success
    outbox.results = [False] * 4 + [True]
    outbox.ok = False
    worker.send_due(db_session, now=later())
    assert len(outbox.sent) == tried(db_session, queued) == 10


def test_the_third_shop_completes_the_outage(db_session, outbox):
    made = [new_shop(db_session, f"Shop number {n}") for n in "ABC"]
    queued = []
    for tenant, _, site in made:  # all of A's first, then B's, then C's
        for _ in range(4):
            order = paid_order(db_session, tenant, site)
            queue(db_session, order, EmailKind.PAID_BUYER)
            queued.append(order)
    outbox.ok = False
    worker.send_due(db_session, now=later())
    assert len(outbox.sent) == 9


def test_a_stuck_send_is_taken_again_and_an_old_one_is_dropped(db_session, shop, outbox):
    tenant, _, site = shop
    now = later()

    def row_of(status, attempts, *, claimed_minutes=None, age=timedelta(0)):
        order = paid_order(db_session, tenant, site)
        queue(db_session, order, EmailKind.PACKED)
        row = rows(db_session, order)["packed"]
        row.status, row.attempts = status, attempts
        if claimed_minutes is not None:
            row.claimed_at = now - timedelta(minutes=claimed_minutes)
        row.created_at = now - age
        db_session.commit()
        return order

    old = timedelta(hours=73)
    crashed = row_of(EmailStatus.SENDING, 1, claimed_minutes=11)
    crashed_often = row_of(EmailStatus.SENDING, 7, claimed_minutes=11)
    out_of_tries = row_of(EmailStatus.SENDING, 8, claimed_minutes=11)
    in_flight = row_of(EmailStatus.SENDING, 1, claimed_minutes=9)
    tried_and_old = row_of(EmailStatus.SENDING, 1, claimed_minutes=11, age=old)
    never_tried = row_of(EmailStatus.QUEUED, 0, age=old)
    worker.send_due(db_session, now=now)
    assert len(outbox.sent) == 2
    assert statuses(db_session, crashed) == {"packed": "sent"}
    assert rows(db_session, crashed)["packed"].attempts == 2
    assert statuses(db_session, crashed_often) == {"packed": "sent"}
    assert statuses(db_session, out_of_tries) == {"packed": "failed"}
    assert statuses(db_session, in_flight) == {"packed": "sending"}
    assert statuses(db_session, tried_and_old) == {"packed": "failed"}
    assert statuses(db_session, never_tried) == {"packed": "skipped"}


def test_a_slow_mail_server_ends_the_run(db_session, shop, outbox):
    """The main worker has five slots, shared with chat jobs: a run must not hold one for long."""
    tenant, _, site = shop
    for _ in range(3):
        queue(db_session, paid_order(db_session, tenant, site), EmailKind.PAID_BUYER)
    ticks = iter(range(0, 1000, 30))
    worker.send_due(db_session, now=later(), clock=lambda: next(ticks))
    assert len(outbox.sent) == 1
    worker.send_due(db_session, now=later())
    assert len(outbox.sent) == 3


# --- what may be in an email --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "typed, shown",
    [
        ("Jollof rice (family pack)", "Jollof rice (family pack)"),
        ("Ọ̀ṣun beads, 2.5kg", "Ọ̀ṣun beads, 2.5kg"),
        ("Rice http://x now", "Rice now"),
        ("Rice see://here", "Rice"),
        ("Win mail@evil now", "Win now"),
        ("Go to WWW.evil now", "Go to now"),
        ("visit evil.com/login today", "visit today"),
        ("visit (bit.ly) today", "visit today"),
        ("visit evil。com today", "visit today"),
        ("visit evil．com today", "visit today"),
        ("visit ev\u200bil\u2060.\u00adcom today", "visit today"),
        ("visit evil.\u034fcom today", "visit today"),
        ("visit пример.рф today", "visit today"),
        ("visit evil.xn--p1ai today", "visit today"),
        ("server 10.0.0.1 up", "server up"),
        ("server fe80::1ff:23 up", "server up"),
        ("call 08012345678 now", "call now"),
        ("call +234 (801) 234-5678 now", "call now"),
        ("call ０８０１２３４５６７８ now", "call now"),
        ("call 0801 evil.com 2345 now", "call now"),
        ("Size 42 shoe", "Size 42 shoe"),
        ("line one\r\nBcc: x\ttwo\u2028three\u202eflip", "line one Bcc: x two threeflip"),
        ("evil.com", "Item"),
        ("\u200b\u3164", "Item"),
        ("x" * 100, "x" * 80),
        (None, "Item"),
    ],
)
def test_mail_text(typed, shown):
    assert order_emails.mail_text(typed, 80, "Item") == shown


def test_links_brands_and_buyer_text_stripped(db_session, outbox):
    name = "Kemi Cakes http://evil.example call 0801 234 5678 " + "very " * 12
    tenant, _, site = new_shop(db_session, name)
    item = {
        "offering_id": str(uuid4()),
        "name": "<b>Cake</b> claim at www.evil.example or pay@evil.example",
        "qty": 1,
        "unit_amount_minor": 500_000,
        "line_amount_minor": 500_000,
    }
    order = paid_order(db_session, tenant, site, items=[item], amount_minor=700_000)
    order.delivery_id, order.delivery_name = "zone-1", "Zone visit evil.example"
    order.delivery_fee_minor = 250_000
    order.discount_code, order.discount_minor = "FREEMONEY", 50_000
    db_session.commit()
    queue(db_session, order, *PAID)
    worker.send_due(db_session, now=later())
    assert len(outbox.sent) == 2
    for mail in outbox.sent:
        shown = mail["from_name"].removesuffix(" via Luran")
        assert shown.startswith("Kemi Cakes call very") and len(shown) <= 60
        assert mail["subject"] == f"{shown}: " + mail["subject"].split(": ")[-1]
        everything = " ".join((mail["subject"], mail["from_name"], mail["html"], mail["text"]))
        for bad in ("evil", "0801", "FREEMONEY", "Zone"):
            assert bad not in everything
        assert "<b>" not in mail["html"]  # escaped (in the plain part it is only text)
        for value in BUYER.values():
            assert value not in everything
        assert "&lt;b&gt;Cake&lt;/b&gt; claim at or" in mail["html"]
        assert "Delivery" in mail["text"] and "Discount" in mail["text"]

    # pickup is said as such
    collect = paid_order(db_session, tenant, site)
    collect.delivery_id, collect.delivery_name = "pickup", "Pickup at our evil.example desk"
    db_session.commit()
    queue(db_session, collect, EmailKind.PAID_BUYER)
    worker.send_due(db_session, now=later())
    assert "Pickup" in outbox.sent[-1]["text"] and "Delivery" not in outbox.sent[-1]["text"]


@pytest.mark.parametrize("name", ["PayPal", "GTBank Verify", "p\u0430ypal deals", "evil.com"])
def test_a_shop_name_that_poses_as_a_brand_is_not_used(db_session, outbox, name):
    tenant, _, site = new_shop(db_session, name)
    queue(db_session, paid_order(db_session, tenant, site), EmailKind.PAID_BUYER)
    worker.send_due(db_session, now=later())
    assert outbox.sent[0]["from_name"] == "Shop via Luran"
    assert outbox.sent[0]["subject"] == "Shop: Order received"


@pytest.mark.parametrize(
    "separator",
    [" ", "-", " - ", ".", "/", "–", " — ", ",", ", ", "_", "*", " * ", " | ", "•", "~", ") (", "·"]
    + [" -=-=-=- "],  # padding does not help
)
def test_a_phone_number_is_dropped_however_it_is_spaced(separator):
    typed = f"Cake call {separator.join(['0801', '234', '5678'])} now"
    assert order_emails.mail_text(typed, 80, "Item") == "Cake call now"


@pytest.mark.parametrize(
    "name",
    [
        "Cake 12 inch, serves 20",
        "Cake (2 layers), 10 - 12 servings",
        "Size 40, 41, 42 sandals",
        "Ankara fabric 6 yards x 2",
        "Data plan 1.5GB - 30 days",
        "Generator 3,500 watts, 2 stroke",
        "Wig 14/16/18 inches",
    ],
)
def test_sizes_and_prices_in_a_name_survive(name):
    assert order_emails.mail_text(name, 80, "Item") == name


@pytest.mark.parametrize("name", ["MTN data 1.5GB", "Apple iPhone 14 pouch"])
def test_an_item_that_only_mentions_a_brand_keeps_its_name(db_session, shop, name):
    tenant, _, site = shop
    item = {
        "offering_id": str(uuid4()),
        "name": name,
        "qty": 1,
        "unit_amount_minor": 500_000,
        "line_amount_minor": 500_000,
    }
    order = paid_order(db_session, tenant, site, items=[item])
    message = order_emails.compose(EmailKind.PAID_BUYER, order, site, None)
    assert f"1 x {name}: NGN 5,000.00" in message.text


@pytest.mark.parametrize(
    "typed",
    [
        "0803x555x1234",
        "Cake 0803x555x1234",
        "Cake 0803o555o123",
        "❶❷❸❹❺❻❼❽❾",
        "八九〇一二三四五六",
        "Cake 八x九x〇x一x二x三x四x五x六",
        "Cake ➀➁➂➃ x ➄➅➆➇➈",
    ],
)
def test_nine_digits_in_a_name_are_a_phone_number_whatever_they_look_like(typed):
    assert order_emails.mail_text(typed, 80, "Item") == "Item"


@pytest.mark.parametrize(
    "typed, shown",
    [
        ("Cake call ❶❷❸❹ ❺❻❼ now", "Cake call now"),
        ("Cake call 八九〇一-二三四 now", "Cake call now"),
        ("Lot 1234x5678 tiles", "Lot 1234x5678 tiles"),  # eight digits
        ("Size 40-45 sandals, N5,000", "Size 40-45 sandals, N5,000"),
        ("一号 fabric, 6 yards", "一号 fabric, 6 yards"),
    ],
)
def test_the_digit_rules_leave_short_numbers(typed, shown):
    assert order_emails.mail_text(typed, 80, "Item") == shown


@pytest.mark.parametrize(
    "typed, shown",
    [
        # a symbol can stand in for a letter, so only the naira, times and degree signs are printed
        ("\u00a3uran Billing", "uran Billing"),
        ("\u20b1ayPal Billing", "ayPal Billing"),
        ("\U0001f15b\U0001f164\U0001f161\U0001f150\U0001f15d", "Item"),
        ("Mama Nkechi Kitchen \U0001f372", "Mama Nkechi Kitchen"),
        ("Rug 6\u00d74, \u20a65,000 at 30\u00b0", "Rug 6\u00d74, \u20a65,000 at 30\u00b0"),
        # a letter from a script nobody listed is refused; scripts that cannot pass for Latin stay
        ("\U00010422uran Desk", "Item"),
        ("\u0645\u0637\u0639\u0645 Lagos", "\u0645\u0637\u0639\u0645 Lagos"),
        # the kept signs only where they are signs, never where they pass for a letter
        ("Lura\u20a6 Billing", "Lura Billing"),
        ("GTBa\u20a6k Alerts", "GTBa k Alerts"),
        ("G\u00b0\u00b0gle", "G gle"),
        ("FedE\u00d7 Notice", "FedE Notice"),
        ("Bake at 30\u00b0C, \u20a6 500, L \u00d7 W", "Bake at 30\u00b0C, \u20a6 500, L \u00d7 W"),
        # one word in two scripts is a disguise; separate words are a name
        ("Lura\u0e01 Billing", "Item"),
        ("Pay\u4e28Pal", "Item"),
    ],
)
def test_only_safe_characters_are_printed(typed, shown):
    assert order_emails.mail_text(typed, 80, "Item") == shown


# --- brands: under Luran's own sender address a mention is enough ------------------------------------

POSING = [
    "Luran Security Team",
    "Luran Billing",
    "PayPal Billing",
    "Paystack Refunds",
    "GTBank Alerts",
    "LuranBilling",
    "Lur4n Support",
    "L U R A N Desk",
    "Lu-ran Desk",
    "Lúrán Desk",
    "PayPaI Billing",
    "PaystackRefunds",
    "GTBankAlerts",
    "Access Bank Alerts",
    "E.F.C.C Desk",
    "Message from Flutterwave about you",
    "BillingLuran",
    "TheRealPaystack",
    # joined words
    "EFCCRefunds",
    "GTBankAlerts",
    "PayPalBilling",
    "PAYPALBILLING",
    "efccrefunds",
    "UBAAlerts",
    "CBNAlerts",
    "EFCCAlerts",
    "OPayAlerts",
    "ubaalerts",
    "MyLuranBills",
    "PayPal24",
    "xxluranyy",
    # ordinary words that are brands, beside a service word
    "Stripe Billing",
    "StripeBilling",
    "Visa Card Alerts",
    "Apple Billing",
    "MTN Alerts",
    "mtnalerts",
    # look-alike Latin letters
    "ʟᴜʀᴀɴ Desk",
    "Łuran Desk",
    "Luɾan Desk",
    "ᴘᴀʏᴘᴀʟ help",
    # the central bank by its name
    "Central Bank",
    "CentralBank Alerts",
    "Centrall Bank Alerts",
    "Centraal Bank",
    # an honest word must not be read across two words and hide ours
    "Info Lurantickets",
    "Hello Lurantokens",
    # letters the confusables map already reads: the plainer spelling must not override it
    "L\u028bran Billing",
    "\u028bBA Alerts",
    # an honest word counts only where a word starts with it
    "infolurantickets",
    "INFOLURANTICKETS",
    "hellolurantokens",
    "OluranSecurity",
    "oluransecurity",
    # letters that only look Latin: not read, not printed
    "Re\u028bolut Alerts",
    "\u028bisa Card Alerts",
    # Hausa hooked letters are read as the plain ones
    "\u0198uda Bank",
    "U\u0181A Alerts",
]
HONEST = [
    "Mama Nkechi Kitchen",
    "Alluring Fabrics",
    "Plural Goods",
    "Apple Tree Bakery",
    "MTN data 1.5GB",
    "Ọ̀ṣun beads, 2.5kg",
    "Lagos Island Stripes",
    # "luran" and "revolut" sit inside ordinary names and words
    "Oluranti Kitchen",
    "Olúrànlọ́wọ́ Stores",
    "Revolution Hair",
    "Olu Ranti Kitchen",
    "McDonald Farm Eggs",
    "Tolu Randle Stores",  # "lu" + "Ran" only where two names meet
    "Apple Crumble Bakery",
    "Central Bakery",
    "Stripe polo shirt, 2 pieces",
    "Visa photo prints",
    "Glo Skin Care",
    "iPhone 14 pouch",
    "Data plan 1.5GB - 30 days",
    "Generator 3,500 watts, 2 stroke",
    "Samsung 55 inch 4K TV",
    "Olurankinse Stores",
    "Oluranwo Ventures",
    "Olurànwọ́ Kitchen",
    "Olurànṣẹ́ Logistics",
    "Oluranmi Foods",
    # Yoruba, Igbo and Hausa letters, and scripts that cannot pass for Latin
    "Ẹ̀wà Àgọ̀yìn Kitchen",
    "Ṣọ̀pọ̀ Ọjà Èkó",
    "Ụlọ Ahịa Nkechi",
    "Ofe Ọnụgbụ na Ṅụọ",
    "Ɗan Kano Ƙamshi",
    "Ɓaure da Ƴan uwa",
    "\u02bcYar Gida Kitchen",
    "Café Crème Brûlée",
    "مطعم لاغوس",
    "拉各斯小厨",
]


def composed(db, shop, name, item_name):
    tenant, _, site = shop
    site.name = name
    db.commit()
    item = {
        "offering_id": str(uuid4()),
        "name": item_name,
        "qty": 1,
        "unit_amount_minor": 500_000,
        "line_amount_minor": 500_000,
    }
    order = paid_order(db, tenant, site, items=[item])
    return order_emails.compose(EmailKind.PAID_BUYER, order, site, None)


@pytest.mark.parametrize("name", POSING)
def test_a_brand_anywhere_in_a_name_is_not_printed(db_session, shop, name):
    message = composed(db_session, shop, name, name)
    assert message.from_name == "Shop via Luran"
    assert message.subject == "Shop: Order received"
    assert "1 x Item: NGN 5,000.00" in message.text


@pytest.mark.parametrize("name", HONEST)
def test_an_honest_name_is_printed(db_session, shop, name):
    message = composed(db_session, shop, name, name)
    shown = unicodedata.normalize("NFKC", name)
    assert message.from_name == f"{shown} via Luran"
    assert f"1 x {shown}: NGN 5,000.00" in message.text


@pytest.mark.parametrize(
    "typed",
    [
        "L\u028bran Billing",
        "ʟᴜʀᴀɴ Desk",
        "Łuran Desk",
        "Smørrebrød",
        "Παντοπωλείο",
        "Магазин у дома",
        "Cake ⲟ shop",  # Coptic
        "Ꭺpple pie",  # Cherokee
        "Beads ˢʰᵒᵖ ʘ",
    ],
)
def test_a_letter_that_only_looks_latin_is_never_printed(typed):
    assert order_emails.mail_text(typed, 80, "Item") == "Item"


def test_a_staff_vetted_tenant_may_name_a_brand_but_not_us(db_session, shop, monkeypatch):
    tenant, _, _ = shop
    monkeypatch.setattr(settings, "SITE_BRAND_EXEMPT_TENANTS", str(tenant.id))
    assert composed(db_session, shop, "GTBank Agent", "GTBank token").from_name == (
        "GTBank Agent via Luran"
    )
    ours = composed(db_session, shop, "Luran Billing", "Luran plan")
    assert ours.from_name == "Shop via Luran" and "1 x Item:" in ours.text


# --- a later stage overtakes an earlier mail ------------------------------------------------------------


def test_a_stage_mail_behind_the_order_is_not_sent(db_session, shop, outbox):
    tenant, _, site = shop
    shipped = paid_order(db_session, tenant, site, stage="shipped")
    queue(db_session, shipped, EmailKind.PAID_BUYER, EmailKind.PACKED, EmailKind.SHIPPED)
    delivered = paid_order(db_session, tenant, site, stage="delivered")
    queue(db_session, delivered, EmailKind.PACKED, EmailKind.SHIPPED, EmailKind.DELIVERED)
    worker.send_due(db_session, now=later())
    assert statuses(db_session, shipped) == {
        "paid_buyer": "sent",
        "packed": "skipped",
        "shipped": "sent",
    }
    assert statuses(db_session, delivered) == {
        "packed": "skipped",
        "shipped": "skipped",
        "delivered": "sent",
    }


def test_a_retry_overtaken_by_the_next_stage_is_dropped(db_session, shop, outbox):
    tenant, _, site = shop
    order = paid_order(db_session, tenant, site, stage="packed")
    queue(db_session, order, EmailKind.PACKED)
    outbox.results = [False]
    start = later()
    worker.send_due(db_session, now=start)
    orders.set_stage(db_session, tenant.id, order.id, OrderStage.SHIPPED)
    worker.send_due(db_session, now=start + timedelta(minutes=1))
    assert statuses(db_session, order) == {"packed": "skipped", "shipped": "sent"}
    assert [m["subject"].split(": ")[1] for m in outbox.sent] == [
        "Your order is packed",
        "Your order has shipped",
    ]


# --- one run at a time ----------------------------------------------------------------------------------


def with_redis(scenario):
    async def main():
        client = aioredis.from_url(settings.REDIS_URL)
        try:
            await client.delete(worker.RUN_LOCK_KEY)
            return await scenario(client)
        finally:
            await client.delete(worker.RUN_LOCK_KEY)
            await client.aclose()

    return asyncio.run(main())


def test_a_run_holds_a_lock_and_a_second_one_leaves(monkeypatch):
    seen: list = []

    async def scenario(client):
        def run():
            seen.append("ran")
            return {"sent": 1, "not_sent": 0}

        monkeypatch.setattr(worker, "_run", run)
        await client.set(worker.RUN_LOCK_KEY, "another run", ex=60)
        assert await worker.send_site_order_emails({"redis": client}) == {"sent": 0, "not_sent": 0}
        assert seen == [] and await client.get(worker.RUN_LOCK_KEY) == b"another run"
        await client.delete(worker.RUN_LOCK_KEY)

        assert (await worker.send_site_order_emails({"redis": client}))["sent"] == 1
        assert seen == ["ran"] and await client.get(worker.RUN_LOCK_KEY) is None

    with_redis(scenario)


def test_the_lock_expires_by_itself_and_only_its_owner_releases_it(monkeypatch):
    async def scenario(client):
        loop = asyncio.get_running_loop()

        def run():
            ttl = asyncio.run_coroutine_threadsafe(client.ttl(worker.RUN_LOCK_KEY), loop).result(5)
            assert worker.RUN_BUDGET_S + 4 * 30 < ttl <= worker.RUN_LOCK_TTL_S
            # it expired and another run took it: ours must not free theirs
            taken = client.set(worker.RUN_LOCK_KEY, "the next run", ex=60)
            asyncio.run_coroutine_threadsafe(taken, loop).result(5)
            raise RuntimeError("the run died")

        monkeypatch.setattr(worker, "_run", run)
        with pytest.raises(RuntimeError):
            await worker.send_site_order_emails({"redis": client})
        assert await client.get(worker.RUN_LOCK_KEY) == b"the next run"

    with_redis(scenario)


def test_a_dead_run_releases_its_lock(monkeypatch):
    async def scenario(client):
        def run():
            raise RuntimeError("boom")

        monkeypatch.setattr(worker, "_run", run)
        with pytest.raises(RuntimeError):
            await worker.send_site_order_emails({"redis": client})
        assert await client.get(worker.RUN_LOCK_KEY) is None

    with_redis(scenario)


def test_flag_off_takes_no_lock(monkeypatch):
    monkeypatch.setattr(settings, "SITE_ORDER_EMAILS_ENABLED", False)
    assert asyncio.run(worker.send_site_order_emails({})) == {"sent": 0, "not_sent": 0}


# Each reads as harmless as typed (something removable sits between the two words), and as a brand posing
# once it is removed.
JOINED = [
    "Kuda http://x.example/a Bank",
    "Kuda www.a.very.long.example Bank",
    "Wema mail@a.very.long.example MFB",
]


@pytest.mark.parametrize("name", JOINED)
def test_a_brand_joined_by_cleaning_is_not_used(db_session, outbox, name):
    assert brands.check_fields({"raw": name}, lead={"raw"}) == []  # the raw text alone passes
    tenant, _, site = new_shop(db_session, name)
    item = {
        "offering_id": str(uuid4()),
        "name": name,
        "qty": 1,
        "unit_amount_minor": 500_000,
        "line_amount_minor": 500_000,
    }
    queue(db_session, paid_order(db_session, tenant, site, items=[item]), EmailKind.PAID_BUYER)
    worker.send_due(db_session, now=later())
    mail = outbox.sent[0]
    assert mail["from_name"] == "Shop via Luran"
    assert "1 x Item: NGN 5,000.00" in mail["text"]
    for part in (mail["subject"], mail["html"], mail["text"]):
        assert "Kuda" not in part and "Wema" not in part


@pytest.mark.parametrize("name", ["PayPal", "Paystack Verification", "p\u0430ypal credit"])
def test_an_item_name_that_poses_as_a_brand_is_not_used(db_session, shop, outbox, name):
    tenant, _, site = shop
    item = {
        "offering_id": str(uuid4()),
        "name": name,
        "qty": 2,
        "unit_amount_minor": 250_000,
        "line_amount_minor": 500_000,
    }
    queue(db_session, paid_order(db_session, tenant, site, items=[item]), EmailKind.PAID_BUYER)
    worker.send_due(db_session, now=later())
    assert "2 x Item: NGN 5,000.00" in outbox.sent[0]["text"]
    assert name not in outbox.sent[0]["html"]


# --- who gets nothing ---------------------------------------------------------------------------------


def test_suspended_site_skips(db_session, outbox):
    def shop_with_order(**order_kw):
        tenant, admin, site = new_shop(db_session)
        order = paid_order(db_session, tenant, site, **order_kw)
        return tenant, admin, site, order

    _, _, suspended, first = shop_with_order()
    suspended.status = SiteStatus.SUSPENDED
    gone_tenant, _, _, second = shop_with_order()
    gone_tenant.status = TenantStatus.SUSPENDED
    _, _, _, no_email = shop_with_order(buyer={"name": "Ada", "phone": "+2348012345678"})
    _, _, _, cancelled = shop_with_order(stage="cancelled")
    _, no_admin, _, ownerless = shop_with_order()
    no_admin.role = UserRole.SUPPORT_AGENT
    db_session.commit()

    for order in (first, second, no_email, ownerless):
        queue(db_session, order, *PAID)
    queue(db_session, cancelled, EmailKind.PACKED, EmailKind.SHIPPED, EmailKind.CANCELLED)
    queue(db_session, cancelled, EmailKind.DELIVERED)
    worker.send_due(db_session, now=later())

    both = {"paid_buyer": "skipped", "paid_owner": "skipped"}
    assert statuses(db_session, first) == statuses(db_session, second) == both
    assert statuses(db_session, no_email) == {"paid_buyer": "skipped", "paid_owner": "sent"}
    assert statuses(db_session, ownerless) == {"paid_buyer": "sent", "paid_owner": "skipped"}
    assert statuses(db_session, cancelled) == {
        "packed": "skipped",
        "shipped": "skipped",
        "delivered": "skipped",
        "cancelled": "sent",
    }
    assert len(outbox.sent) == 3


def test_the_oldest_active_admin_is_the_owner_told(db_session, outbox):
    tenant, first, site = new_shop(db_session)
    second, _ = make_user(db_session, tenant)
    first.created_at = datetime.now(UTC) - timedelta(days=2)
    second.created_at = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()
    for admin in (first, second):
        order = paid_order(db_session, tenant, site)
        queue(db_session, order, EmailKind.PAID_OWNER)
        worker.send_due(db_session, now=later())
        assert outbox.sent[-1]["to"] == admin.email
        admin.is_active = False
        db_session.commit()


def test_an_unpublished_shop_still_tells_its_buyer(db_session, shop, outbox):
    tenant, _, site = shop
    assert site.status == SiteStatus.DRAFT
    queue(db_session, paid_order(db_session, tenant, site), EmailKind.SHIPPED)
    worker.send_due(db_session, now=later())
    assert len(outbox.sent) == 1


def test_flag_off_sends_nothing(db_session, shop, outbox, monkeypatch):
    assert Settings.model_fields["SITE_ORDER_EMAILS_ENABLED"].default is False
    monkeypatch.setattr(settings, "SITE_ORDER_EMAILS_ENABLED", False)
    tenant, _, site = shop
    order = paid_order(db_session, tenant, site)
    queue(db_session, order, *PAID)
    worker.send_due(db_session, now=later())
    assert outbox.sent == []
    assert statuses(db_session, order) == {"paid_buyer": "queued", "paid_owner": "queued"}
    assert (
        db_session.execute(select(SiteOrderLink).where(SiteOrderLink.order_id == order.id)).first()
        is None
    )


def test_the_cron_is_on_the_main_worker_every_minute():
    from app.workers.document_processor import WorkerSettings
    from app.workers.site_builder import WorkerSettings as BuilderSettings

    job = next(c for c in WorkerSettings.cron_jobs if c.coroutine is worker.send_site_order_emails)
    assert job.minute == set(range(60)) and not job.run_at_startup
    assert all(c.coroutine is not worker.send_site_order_emails for c in BuilderSettings.cron_jobs)


# --- real connections ---------------------------------------------------------------------------------


@pytest.fixture
def world(pg_engine):
    """A committed shop on its own connections; removed afterwards."""
    factory = sessionmaker(bind=pg_engine)
    db = factory()
    tenant, admin, site = new_shop(db)
    for row in (tenant, admin, site):
        db.refresh(row)

    class World:
        pass

    w = World()
    w.factory, w.db, w.tenant, w.site, w.admin_email = factory, db, tenant, site, admin.email
    w.tenant_id, w.site_id = tenant.id, site.id
    yield w
    db.close()
    clean = factory()
    clean.execute(delete(AuditLog).where(AuditLog.tenant_id == w.tenant_id))
    clean.execute(delete(Tenant).where(Tenant.id == w.tenant_id))
    clean.commit()
    clean.close()


def queued_orders(world, count: int, *kinds) -> list:
    made = []
    for _ in range(count):
        order = paid_order(world.db, world.tenant, world.site)
        queue(world.db, order, *kinds)
        made.append(order.id)
    return made


def run_once(world):
    def call():
        with world.factory() as db:
            return worker.send_due(db, now=later())

    return call


def site_rows(world) -> list[SiteOrderEmail]:
    with world.factory() as db:
        return list(
            db.execute(select(SiteOrderEmail).where(SiteOrderEmail.site_id == world.site_id))
            .scalars()
            .all()
        )


def test_two_runs_never_exceed_limit(pg_engine, world, outbox, monkeypatch):
    monkeypatch.setattr(settings, "SITE_ORDER_EMAILS_PER_SITE_PER_DAY", 1)
    queued_orders(world, 2, EmailKind.PAID_BUYER)
    # both runs hold a row of their own and wait to count the site's: then one at a time
    race(
        pg_engine,
        "SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))",
        {"key": worker.site_lock_key(world.site_id)},
        [run_once(world), run_once(world)],
    )
    assert len(outbox.sent) == 1
    assert sorted(r.status.value for r in site_rows(world)) == ["queued", "sent"]

    # and unstaged: whatever the interleaving, never more than the limit, and nothing is lost
    monkeypatch.setattr(settings, "SITE_ORDER_EMAILS_PER_SITE_PER_DAY", 4)
    queued_orders(world, 4, *PAID)
    outbox.delay = 0.02
    threads = [threading.Thread(target=run_once(world)) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in threads)
    assert len(outbox.sent) == 4
    found = [r.status.value for r in site_rows(world)]
    assert sorted(found) == ["queued"] * 6 + ["sent"] * 4


def test_no_address_or_token_in_logs(world, outbox, caplog):
    first, second = queued_orders(world, 2, EmailKind.PAID_BUYER)
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(str(message)), level="DEBUG")
    caplog.set_level(logging.DEBUG)
    try:
        outbox.raises = True  # an SMTP library error that quotes the address and the message
        run_once(world)()
        outbox.raises, outbox.ok = False, False
        with world.factory() as db:
            worker.send_due(db, now=later(minutes=2))
    finally:
        logger.remove(sink)
    assert len(outbox.sent) == 4
    said = "".join(lines) + caplog.text
    assert str(first) in said and str(second) in said and "RuntimeError" in said
    for secret in (BUYER["email"], world.admin_email, BUYER["name"], "/_luran/order", "?t="):
        assert secret not in said
    for mail in outbox.sent:
        assert LINK.search(mail["text"]).group(2) not in said
    assert {r.status.value for r in site_rows(world)} == {"queued"}
    assert [r.attempts for r in site_rows(world)] == [2, 2]
    with world.factory() as db:
        assert db.execute(text("SELECT 1")).scalar_one() == 1


def test_one_bad_row_does_not_stop_the_rest(world, outbox, monkeypatch):
    """A row that cannot even be read (say a buyer that will not decrypt) is first in every run."""
    bad, good = queued_orders(world, 2, EmailKind.PAID_BUYER)
    real = worker._unwanted

    def unwanted(db, row):
        if row.order_id == bad:
            raise ValueError("cannot read this one")
        return real(db, row)

    monkeypatch.setattr(worker, "_unwanted", unwanted)
    run_once(world)()
    assert len(outbox.sent) == 1
    found = {r.order_id: r.status.value for r in site_rows(world)}
    assert found == {bad: "queued", good: "sent"}
