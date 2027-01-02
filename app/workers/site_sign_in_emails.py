"""The MAIN worker's buyer sign-in jobs: sending the queued links (`site_login_links`, every 10
seconds) and hashing the addresses of orders that have none (`fill_order_hashes`, every minute).

Order mail's queue cannot carry these (it needs an order and waits up to a minute), so the link row is
its own queue.

* The token is minted when the email is sent: its SHA-256 and a 10 minute expiry are committed BEFORE
  the mail server hears of it, so a link that arrives always works, and only its hash is ever stored.
* One run at a time (a Redis lock with an expiry), so a slow mail server holds one of the worker's job
  slots, not several, and no new send starts after `RUN_BUDGET_S`.
* Ceilings on mail actually sent in 24 hours, per site and for the platform
  (`SITE_SIGN_IN_*_DAILY_SENDS`), known buyers included. An unknown address stops at lower ones (200 a
  site, `SITE_SIGN_IN_PLATFORM_DAILY` over all, every send counted): counted and claimed under one advisory lock, so two
  runs cannot pass them together. A row over a ceiling is `skipped`.
* At most three tries; a row not sent within 10 minutes of the request is `skipped`. An address the
  mail server refuses for good is `failed` at once.
* Rows never tried go first. A run stops after `MAX_FAILURES_IN_A_ROW` failures that are about the
  mail server; one about a recipient counts for nothing, so bad addresses cannot hold up the queue.
* `tidy` drops the address of a link once it is used or expired, deletes rows after 7 days and expired
  sessions. It runs with the switch off too.
* A log line carries a row id and an error class: never an address, a token or a link.
* **The mail provider's click tracking must be OFF**: it would rewrite the link and see the token.
"""

from __future__ import annotations

import asyncio
import hashlib
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import Site
from app.db.models.site_commerce import EmailStatus, SiteLoginLink, SiteOrder, SiteSession
from app.db.session import SessionLocal
from app.services.email_service import EmailService
from app.site_builder import buyer_keys, buyer_signin, order_emails
from app.site_builder.secure_hosts import checkout_host

BATCH = 50
RUN_BUDGET_S = 45
MAX_TRIES = 3
RETRY_WAIT = timedelta(seconds=20)
STALE_AFTER = timedelta(minutes=2)  # a `sending` row of a run that died
LINK_LIFE = timedelta(minutes=10)
TOO_OLD = timedelta(minutes=10)
KEEP = timedelta(days=7)  # the send limits look back one day
MAX_FAILURES_IN_A_ROW = 5
FILL_BATCH = 200
RUN_LOCK_KEY = "site-sign-in-emails:run"
RUN_LOCK_TTL_S = 180  # outlives the budget plus a last send that stalls at every step
_RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"


@dataclass
class _Claim:
    row_id: UUID
    at: datetime
    to: str
    shop: str
    link: str


def _skip(row: SiteLoginLink) -> None:
    row.status, row.email, row.token_sha256 = EmailStatus.SKIPPED, None, None


def _sends(db: Session, since: datetime, *where) -> int:
    """Sign-in mails sent, or being sent, since `since`."""
    return db.execute(
        select(func.count())
        .select_from(SiteLoginLink)
        .where(
            SiteLoginLink.status.in_((EmailStatus.SENDING, EmailStatus.SENT)),
            SiteLoginLink.claimed_at > since,
            SiteLoginLink.created_at > since - TOO_OLD,  # the index
            *where,
        )
    ).scalar_one()


def _over_ceiling(db: Session, row: SiteLoginLink, at: datetime) -> bool:
    """Would sending `row` pass a ceiling? The lock is held until the claim commits."""
    buyer_signin.lock(db, "site-sign-in:sends")
    since = at - timedelta(days=1)
    others = SiteLoginLink.id != row.id
    here = SiteLoginLink.site_id == row.site_id
    ceilings = [
        ((here,), settings.SITE_SIGN_IN_SITE_DAILY_SENDS),
        ((), settings.SITE_SIGN_IN_PLATFORM_DAILY_SENDS),
    ]
    # A stranger's address stops sooner, so known buyers keep the rest. Every send counts towards it,
    # known or not: otherwise who gets the last mail would tell whether an address has an account.
    if not row.known:
        ceilings += [
            ((here,), buyer_signin.SITE_UNKNOWN_DAY),
            ((), settings.SITE_SIGN_IN_PLATFORM_DAILY),
        ]
    return any(_sends(db, since, others, *where) >= limit for where, limit in ceilings)


def _claim(db: Session, at: datetime, seen: list[UUID]) -> _Claim | bool:
    """Take the next row to send. A `_Claim`; True when the row was settled without sending; False
    when there is none. Commits either way."""
    row_id = db.execute(
        select(SiteLoginLink.id)  # the id alone: a row that cannot be decrypted is still taken
        .where(
            or_(
                and_(
                    SiteLoginLink.status == EmailStatus.QUEUED,
                    or_(
                        SiteLoginLink.claimed_at.is_(None),
                        SiteLoginLink.claimed_at <= at - RETRY_WAIT,
                    ),
                ),
                and_(
                    SiteLoginLink.status == EmailStatus.SENDING,
                    SiteLoginLink.claimed_at <= at - STALE_AFTER,
                ),
            ),
            SiteLoginLink.id.notin_(seen),
        )
        .order_by(SiteLoginLink.attempts, SiteLoginLink.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).scalar_one_or_none()
    if row_id is None:
        db.commit()
        return False
    seen.append(row_id)
    try:
        row = db.execute(
            select(SiteLoginLink)
            .where(SiteLoginLink.id == row_id)
            .execution_options(populate_existing=True)
        ).scalar_one()
    except Exception as exc:  # noqa: BLE001 - it would head the queue for ever
        db.execute(
            update(SiteLoginLink)
            .where(SiteLoginLink.id == row_id)
            .values(status=EmailStatus.FAILED, email=None, token_sha256=None)
            .execution_options(synchronize_session=False)
        )
        db.commit()
        logger.error("site sign-in email {} could not be read ({})", row_id, type(exc).__name__)
        return True
    claim: _Claim | bool = True
    site = db.get(Site, row.site_id, populate_existing=True)
    if row.used_at is not None or row.email is None or row.created_at <= at - TOO_OLD:
        _skip(row)
    elif row.attempts >= MAX_TRIES:  # it was `sending` when a run died, on its last try
        row.status = EmailStatus.FAILED
    elif site is None or not buyer_signin.sign_in_open(db, site):
        _skip(row)
    elif (host := checkout_host(db, site)) is None:
        _skip(row)
    elif _over_ceiling(db, row, at):
        _skip(row)
        logger.warning("site sign-in: a daily send ceiling is reached; link {} skipped", row.id)
    else:
        token = secrets.token_urlsafe(32)
        row.token_sha256 = hashlib.sha256(token.encode()).hexdigest()
        row.expires_at = at + LINK_LIFE
        row.status, row.claimed_at = EmailStatus.SENDING, at
        row.attempts += 1
        claim = _Claim(
            row.id,
            at,
            row.email,
            order_emails.shop_name(site),
            f"https://{host}/_luran/sign-in/confirm?t={token}",
        )
    db.commit()
    return claim


def _send(claim: _Claim) -> tuple[bool, str | None]:
    """`(sent, what a failure was about)`; see `EmailService.recipient_failure`. The whole email is fixed text: the shop's cleaned name is the only thing a tenant controls,
    and nothing a visitor typed is in it but the address it goes to."""
    text = "\n".join(
        [
            f"Sign in to {claim.shop}",
            "",
            "Open this link to sign in:",
            claim.link,
            "",
            "It works once, for 10 minutes.",
            "If you did not ask for this, ignore this email.",
            "",
            f"Sent by Luran for {claim.shop}.",
        ]
    )
    mailer = EmailService()
    sent = mailer.send_templated_email(
        to_email=claim.to,
        subject=f"{claim.shop}: sign in",
        template_name="site_sign_in.html",
        context={"shop": claim.shop, "link": claim.link},
        text_content=text,
        from_name=f"{claim.shop} via Luran",
    )
    return sent, None if sent else mailer.recipient_failure


def _finish(db: Session, claim: _Claim, sent: bool, failure: str | None) -> None:
    row = db.execute(
        select(SiteLoginLink)
        .where(SiteLoginLink.id == claim.row_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if row is not None and row.status == EmailStatus.SENDING and row.claimed_at == claim.at:
        if sent:
            row.status = EmailStatus.SENT
        elif failure == "permanent":  # nothing was delivered, so nothing is kept
            row.status, row.email, row.token_sha256 = EmailStatus.FAILED, None, None
        elif row.attempts >= MAX_TRIES:
            # the address and hash stay until the link expires: the server may have taken the mail
            row.status = EmailStatus.FAILED
        else:
            row.status = EmailStatus.QUEUED
    db.commit()


def tidy(db: Session, *, now: datetime | None = None) -> None:
    """Drop what is no longer needed. Rows another run holds are left for the next one."""
    now = now or datetime.now(UTC)

    def held(*where):
        return select(SiteLoginLink.id).where(*where).with_for_update(skip_locked=True)

    for ids, values in (
        (  # never sent and too old (nothing else looks at them while sign-in is off)
            held(
                SiteLoginLink.status.in_((EmailStatus.QUEUED, EmailStatus.SENDING)),
                SiteLoginLink.created_at <= now - TOO_OLD,
            ),
            {"status": EmailStatus.SKIPPED, "email": None, "token_sha256": None},
        ),
        (
            held(
                SiteLoginLink.email.is_not(None),
                or_(SiteLoginLink.used_at.is_not(None), SiteLoginLink.expires_at <= now),
            ),
            {"email": None},
        ),
    ):
        db.execute(
            update(SiteLoginLink)
            .where(SiteLoginLink.id.in_(ids))
            .values(values)
            .execution_options(synchronize_session=False)
        )
    for statement in (
        delete(SiteLoginLink).where(
            SiteLoginLink.id.in_(held(SiteLoginLink.created_at <= now - KEEP))
        ),
        delete(SiteSession).where(SiteSession.expires_at <= now),
    ):
        db.execute(statement.execution_options(synchronize_session=False))
    db.commit()


def send_due(
    db: Session, *, now: datetime | None = None, clock: Callable[[], float] = time.monotonic
) -> dict[str, int]:
    """One run: at most BATCH rows, none started after RUN_BUDGET_S. `now` fixes the time in tests."""
    stats = {"sent": 0, "not_sent": 0}
    if not buyer_signin.available():
        return stats
    started = clock()
    seen: list[UUID] = []
    failures = 0
    for _ in range(BATCH):
        if clock() - started >= RUN_BUDGET_S or failures >= MAX_FAILURES_IN_A_ROW:
            break
        taken = len(seen)
        try:
            claim = _claim(db, now or datetime.now(UTC), seen)
        except Exception as exc:  # noqa: BLE001 - one unreadable row must not block the queue
            db.rollback()
            if len(seen) == taken:
                raise  # not about a row: the run ends
            logger.error(
                "site sign-in email {} could not be taken ({})", seen[-1], type(exc).__name__
            )
            continue
        if claim is False:
            break
        if claim is True:
            continue
        try:
            sent, failure = _send(claim)
        except Exception as exc:  # noqa: BLE001 - one bad row must not stop the rest
            sent, failure = False, None
            # the class only: the message of a mail error can quote what was sent
            logger.error("site sign-in email {} failed ({})", claim.row_id, type(exc).__name__)
        _finish(db, claim, sent, failure)
        stats["sent" if sent else "not_sent"] += 1
        if sent:
            failures = 0
        elif failure is None:  # the server, not this recipient
            failures += 1
        if not sent:
            logger.warning("site sign-in email {} was not sent", claim.row_id)
    return stats


def _run() -> dict[str, int]:
    db = SessionLocal()
    stats = {"sent": 0, "not_sent": 0}
    try:
        try:
            stats = send_due(db)
        except Exception as exc:  # noqa: BLE001 - a traceback here could quote a query's values
            db.rollback()
            logger.error("site sign-in email run failed ({})", type(exc).__name__)
        try:
            tidy(db)  # addresses are dropped on time whatever happened to the sending
        except Exception as exc:  # noqa: BLE001 - as above
            db.rollback()
            logger.error("site sign-in tidy failed ({})", type(exc).__name__)
        return stats
    finally:
        db.close()


async def send_site_sign_in_emails(ctx: dict[str, Any]) -> dict[str, int]:
    """The cron job. The run is blocking (database and SMTP), so it has its own thread. A run that
    cannot take the lock leaves: the one holding it is sending."""
    redis, token = ctx["redis"], secrets.token_hex(16)
    if not await redis.set(RUN_LOCK_KEY, token, nx=True, ex=RUN_LOCK_TTL_S):
        return {"sent": 0, "not_sent": 0}
    try:
        return await asyncio.to_thread(_run)
    finally:
        await redis.eval(_RELEASE, 1, RUN_LOCK_KEY, token)  # only if it is still ours


def fill_order_hashes(db: Session, *, batch: int = FILL_BATCH) -> int:
    """Set `buyer_email_hash` on up to `batch` orders that have none: those placed before sign-in, and
    those an old container writes during a deploy. "" marks an order that holds no usable address. One
    that cannot be read is left as it is and passed over: with a wrong key on the worker, marking it
    would lose it from its buyer's account for good. Runs with the sign-in switch off too."""
    if buyer_keys.pepper() is None:
        return 0
    filled, unread, after = 0, 0, None
    while filled < batch:
        stmt = select(SiteOrder.id).where(SiteOrder.buyer_email_hash.is_(None))
        if after is not None:
            stmt = stmt.where(SiteOrder.id > after)
        stmt = stmt.order_by(SiteOrder.id).limit(batch - filled).with_for_update(skip_locked=True)
        page = list(db.execute(stmt).scalars())
        if not page:
            break
        for order_id in page:
            try:
                site_id, buyer = db.execute(
                    select(SiteOrder.site_id, SiteOrder.buyer).where(SiteOrder.id == order_id)
                ).one()
                value = buyer_keys.order_hash(site_id, buyer.get("email"))
            except Exception:  # noqa: BLE001 - one unreadable order must not stop the rest
                unread += 1
                continue
            db.execute(
                update(SiteOrder)
                .where(SiteOrder.id == order_id)
                .values(buyer_email_hash=value)
                .execution_options(synchronize_session=False)
            )
            filled += 1
        after = page[-1]
    db.commit()
    if unread:
        logger.error("site orders: {} could not be read, so their address is not hashed", unread)
    return filled


def _fill() -> int:
    db = SessionLocal()
    try:
        return fill_order_hashes(db)
    except Exception as exc:  # noqa: BLE001 - a traceback here could quote a query's values
        db.rollback()
        logger.error("site order address hashing failed ({})", type(exc).__name__)
        return 0
    finally:
        db.close()


async def fill_site_order_hashes(ctx: dict[str, Any]) -> int:
    """The cron job."""
    return await asyncio.to_thread(_fill)
