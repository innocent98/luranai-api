"""Sends the queued order emails (`site_order_emails`). A cron each minute on the MAIN worker, not the
Site Builder's, whose slots model jobs can fill.

* Nothing is sent while `SITE_ORDER_EMAILS_ENABLED` is off; rows stay queued.
* One row is claimed at a time (`FOR UPDATE SKIP LOCKED`), buyers' before owners', and committed as
  `sending` before the mail server is spoken to. A crash can therefore send one twice (a `sending` row
  is taken again after 10 minutes), which is better than never.
* A site may have SITE_ORDER_EMAILS_PER_SITE_PER_DAY attempts in any 24 hours (those of the rows it
  claimed in that time), counted under an advisory lock on the site; past that all its queued rows wait
  an hour.
* A failure is retried after 1 and 10 minutes, then 1, 3, 8, 24 and 48 hours, never past hour 71 of
  the row's life; after that it is `failed`. A row 72 hours old and never tried is `skipped`.
* Five failures in a row, over at least three shops, end the run: that is the mail server, not one
  shop's bad addresses.
* One run at a time (a Redis lock with an expiry; not a database session lock, which transaction
  pooling would not keep), so a slow mail server holds one of the worker's job slots, not several.
* A stage's news is dropped once the order is past that stage.
* A log line carries an order id and an error class: never an address, a token or a link.
"""

from __future__ import annotations

import asyncio
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy import and_, case, func, or_, select, text, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import Site, SiteStatus
from app.db.models.site_commerce import (
    EmailKind,
    EmailStatus,
    OrderStage,
    SiteOrder,
    SiteOrderEmail,
)
from app.db.models.tenant import Tenant, TenantStatus
from app.db.models.user import User, UserRole
from app.db.session import SessionLocal
from app.services.email_service import EmailService
from app.site_builder import order_emails, order_links
from app.site_builder.collections import _EMAIL
from app.site_builder.secure_hosts import checkout_host

BATCH = 50
# A run starts no new send after this long: a mail server that hangs must not hold the main worker's
# job slots (chat messages run on them too).
RUN_BUDGET_S = 45
# After each failure in turn; sparse, because every attempt is mail sent in Luran's name.
RETRY_AFTER = (
    timedelta(minutes=1),
    timedelta(minutes=10),
    timedelta(hours=1),
    timedelta(hours=3),
    timedelta(hours=8),
    timedelta(hours=24),
    timedelta(hours=48),
)
LAST_TRY = timedelta(hours=71)  # of a row's life: no retry is later, so it is still young enough
# This many failures in a row, over this many shops, mean the mail server is down: leave the rest.
MAX_FAILURES_IN_A_ROW = 5
MIN_SHOPS_IN_AN_OUTAGE = 3
RUN_LOCK_KEY = "site-order-emails:run"
# Outlives a run: the budget, plus a last send to a server that stalls at every step (30 s each).
RUN_LOCK_TTL_S = 300
_RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"
STALE_AFTER = timedelta(minutes=10)
TOO_OLD = timedelta(hours=72)
LIMIT_WINDOW = timedelta(hours=24)
DEFER = timedelta(hours=1)
# The stage each mail reports, and how far along each stage is: news the order is past is stale.
_REPORTS = {
    EmailKind.PACKED: OrderStage.PACKED,
    EmailKind.SHIPPED: OrderStage.SHIPPED,
    EmailKind.DELIVERED: OrderStage.DELIVERED,
}
_RANK = {stage: rank for rank, stage in enumerate(OrderStage)}  # declared in order, cancelled last


@dataclass
class _Claim:
    row_id: UUID
    site_id: UUID
    order_id: UUID
    kind: EmailKind
    at: datetime


def site_lock_key(site_id: UUID) -> str:
    return f"site-order-email:{site_id}"


def _owner_address(db: Session, tenant_id: UUID) -> str | None:
    """The oldest active tenant admin."""
    return db.execute(
        select(User.email)
        .where(
            User.tenant_id == tenant_id,
            User.role == UserRole.TENANT_ADMIN,
            User.is_active.is_(True),
        )
        .order_by(User.created_at, User.id)
        .limit(1)
    ).scalar_one_or_none()


def _recipient(db: Session, kind: EmailKind, order: SiteOrder) -> str | None:
    """Read at send time: the queue holds no address."""
    if kind == EmailKind.PAID_OWNER:
        return _owner_address(db, order.tenant_id)
    address = (order.buyer or {}).get("email")
    return address if address and _EMAIL.match(address) else None


def _unwanted(db: Session, row: SiteOrderEmail) -> bool:
    """Should this row never be sent? An unpublished or lapsed shop still sends: the buyer paid."""
    order = db.get(SiteOrder, row.order_id, populate_existing=True)
    site = db.get(Site, row.site_id, populate_existing=True)
    tenant = db.get(Tenant, row.tenant_id, populate_existing=True)
    if order is None or site is None or site.status == SiteStatus.SUSPENDED:
        return True
    if tenant is None or tenant.status != TenantStatus.ACTIVE:
        return True
    reported = _REPORTS.get(row.kind)
    if reported is not None and order.stage is not None and _RANK[order.stage] > _RANK[reported]:
        return True
    return _recipient(db, row.kind, order) is None


def _over_limit(db: Session, row: SiteOrderEmail, at: datetime) -> bool:
    """Counted under the site's lock (until the commit), so two runs cannot both take the last one."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": site_lock_key(row.site_id)},
    )
    attempts = db.execute(  # every try is charged, this row's earlier ones too
        select(func.coalesce(func.sum(SiteOrderEmail.attempts), 0)).where(
            SiteOrderEmail.site_id == row.site_id,
            SiteOrderEmail.claimed_at > at - LIMIT_WINDOW,
        )
    ).scalar_one()
    return attempts >= settings.SITE_ORDER_EMAILS_PER_SITE_PER_DAY


def _defer(db: Session, row: SiteOrderEmail, at: datetime) -> None:
    """Push ALL the site's queued rows, so a shop over its limit does not fill every batch. A row
    another run holds is left to that run (waiting for it here could deadlock: it wants our lock).
    """
    queued = (
        select(SiteOrderEmail.id)
        .where(SiteOrderEmail.site_id == row.site_id, SiteOrderEmail.status == EmailStatus.QUEUED)
        .with_for_update(skip_locked=True)
    )
    db.execute(
        update(SiteOrderEmail)
        .where(SiteOrderEmail.id.in_(queued))
        .values(next_attempt_at=at + DEFER)
        .execution_options(synchronize_session=False)
    )
    row.status, row.next_attempt_at = EmailStatus.QUEUED, at + DEFER


def _claim(db: Session, at: datetime, seen: list[UUID]) -> _Claim | bool:
    """Take the next due row. A `_Claim` to send; True when the row was settled without sending;
    False when nothing is due. Commits either way."""
    row = db.execute(
        select(SiteOrderEmail)
        .where(
            or_(
                and_(
                    SiteOrderEmail.status == EmailStatus.QUEUED,
                    SiteOrderEmail.next_attempt_at <= at,
                ),
                and_(
                    SiteOrderEmail.status == EmailStatus.SENDING,
                    SiteOrderEmail.claimed_at <= at - STALE_AFTER,
                ),
            ),
            SiteOrderEmail.id.notin_(seen),
        )
        .order_by(
            case((SiteOrderEmail.kind == EmailKind.PAID_OWNER, 1), else_=0),
            SiteOrderEmail.next_attempt_at,
            SiteOrderEmail.created_at,
        )
        .limit(1)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if row is None:
        db.commit()
        return False
    seen.append(row.id)
    claim: _Claim | bool = True
    if row.created_at <= at - TOO_OLD:
        row.status = EmailStatus.FAILED if row.attempts else EmailStatus.SKIPPED
    elif row.attempts > len(RETRY_AFTER):  # it was `sending` when a run died, on its last try
        row.status = EmailStatus.FAILED
    elif _unwanted(db, row):
        row.status = EmailStatus.SKIPPED
    elif _over_limit(db, row, at):
        _defer(db, row, at)
    else:
        row.status, row.claimed_at = EmailStatus.SENDING, at
        row.attempts += 1
        claim = _Claim(row.id, row.site_id, row.order_id, row.kind, at)
    db.commit()
    return claim


def _send(db: Session, claim: _Claim) -> bool:
    """Build and send one email. A buyer's gets a new tracking link, committed BEFORE the mail server
    hears of it, so a link that arrives always works."""
    order = db.get(SiteOrder, claim.order_id, populate_existing=True)
    site = db.get(Site, order.site_id, populate_existing=True)
    to = _recipient(db, claim.kind, order)
    link = None
    if claim.kind != EmailKind.PAID_OWNER:
        host = checkout_host(db, site)
        if host is None:
            raise RuntimeError("no secure host to link to")
        link = f"https://{host}/_luran/order?t={order_links.mint(db, order, now=claim.at)}"
    message = order_emails.compose(claim.kind, order, site, link)
    db.commit()  # the link is saved, and no transaction is held open while the mail server answers
    return EmailService().send_templated_email(
        to_email=to,
        subject=message.subject,
        template_name="site_order.html",
        context=message.context,
        text_content=message.text,
        from_name=message.from_name,
    )


def _finish(db: Session, claim: _Claim, sent: bool, at: datetime) -> None:
    row = db.execute(
        select(SiteOrderEmail)
        .where(SiteOrderEmail.id == claim.row_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    # gone with its order, or taken again by another run while the mail server was slow
    if row is not None and row.status == EmailStatus.SENDING and row.claimed_at == claim.at:
        if sent:
            row.status = EmailStatus.SENT
        elif row.attempts > len(RETRY_AFTER) or at >= row.created_at + LAST_TRY:
            row.status = EmailStatus.FAILED
        else:
            row.status = EmailStatus.QUEUED
            row.next_attempt_at = min(at + RETRY_AFTER[row.attempts - 1], row.created_at + LAST_TRY)
    db.commit()


def send_due(
    db: Session, *, now: datetime | None = None, clock: Callable[[], float] = time.monotonic
) -> dict[str, int]:
    """One run: at most BATCH rows, none started after RUN_BUDGET_S. `now` fixes the time in tests."""
    stats = {"sent": 0, "not_sent": 0}
    if not settings.SITE_ORDER_EMAILS_ENABLED:
        return stats
    started = clock()
    seen: list[UUID] = []
    failures, shops = 0, set()  # in a row, and whose they were
    for _ in range(BATCH):
        if clock() - started >= RUN_BUDGET_S:
            break
        taken = len(seen)
        try:
            claim = _claim(db, now or datetime.now(UTC), seen)
        except Exception as exc:  # noqa: BLE001 - one unreadable row must not block the queue
            db.rollback()
            if len(seen) == taken:
                raise  # not about a row: the run ends
            logger.error(
                "site order email {} could not be taken ({})", seen[-1], type(exc).__name__
            )
            continue  # it stays queued, and is dropped once too old
        if claim is False:
            break
        if claim is True:
            continue
        try:
            sent = _send(db, claim)
        except Exception as exc:  # noqa: BLE001 - one bad row must not stop the rest
            db.rollback()
            sent = False
            # the class only: the message of a mail or database error can quote what was sent
            logger.error(
                "site order email for order {} failed ({})", claim.order_id, type(exc).__name__
            )
        _finish(db, claim, sent, now or datetime.now(UTC))
        stats["sent" if sent else "not_sent"] += 1
        if sent:
            failures, shops = 0, set()
            continue
        logger.warning(
            "site order email {} for order {} was not sent", claim.kind.value, claim.order_id
        )
        failures += 1
        shops.add(claim.site_id)
        if failures >= MAX_FAILURES_IN_A_ROW and len(shops) >= MIN_SHOPS_IN_AN_OUTAGE:
            break
    return stats


def _run() -> dict[str, int]:
    db = SessionLocal()
    try:
        return send_due(db)
    except Exception as exc:  # noqa: BLE001 - a traceback here could quote a query's values
        db.rollback()
        logger.error("site order email run failed ({})", type(exc).__name__)
        return {"sent": 0, "not_sent": 0}
    finally:
        db.close()


async def send_site_order_emails(ctx: dict[str, Any]) -> dict[str, int]:
    """The cron job. The whole run is blocking (database and SMTP), so it has its own thread. A run
    that cannot take the lock leaves: the one holding it is sending."""
    idle = {"sent": 0, "not_sent": 0}
    if not settings.SITE_ORDER_EMAILS_ENABLED:
        return idle
    redis, token = ctx["redis"], secrets.token_hex(16)
    if not await redis.set(RUN_LOCK_KEY, token, nx=True, ex=RUN_LOCK_TTL_S):
        return idle
    try:
        return await asyncio.to_thread(_run)
    finally:
        await redis.eval(_RELEASE, 1, RUN_LOCK_KEY, token)  # only if it is still ours
