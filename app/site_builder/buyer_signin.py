"""Buyer sign-in by emailed link on a site's secure address.

* A link is **consumed** only by `consume` (the confirm click), once, by one atomic update; `peek`
  changes nothing. An account is made there, never when a link is asked for. Of a link or session
  token only the SHA-256 is stored.
* A stranger can type your address at checkout, so nothing on an account is filled from an order, and
  an order shows no buyer field. Orders appear only once the address is proven.
* **Asking** (`request_link`) only queues a row. It never makes an account and always answers the same
  way, whether or not the address has one. The limits are counted in the database (the Redis limiters
  fail open), under advisory locks taken in one order: visitor, mailbox, site, platform.
* **Nothing a caller can see may depend on whether an address has an account.** So a request a limit
  refuses quietly still leaves a row (`refused`, with no address), and the caps on unknown addresses
  (visitor, site, platform) are COUNTED over every request, known or not, refused or not, and APPLIED
  to unknown addresses only. A known buyer is never held by them. One visitor adds at most
  `VISITOR_SHARE` to the site and platform counts as others see them, so one client cannot fill
  either alone; against itself its requests count in full, so the caps still bound what it can send.
* The visitor's own limits that answer 429 (hourly, and `SITE_SIGN_IN_VISITOR_DAILY` in a day) count
  every address and ignore who is known.
* The mailbox limits apply to every address alike and count accepted requests. One visitor's share of
  a mailbox is less than the mailbox's whole, so nobody can lock a buyer out alone.
* The ceilings on mail actually sent, for known buyers too, are the sender's
  (`workers.site_sign_in_emails`), so that a request's answer never shows them.
* Sign-in exists only for a **shop** (`sign_in_open`), so a throwaway site cannot make Luran mail
  strangers.
* Every transaction here that writes first locks its site row `FOR KEY SHARE` (`lock_site`): the sign-in
  tables have no foreign key to `sites`, so this is what stops a row being added behind a site delete.
  Rows are then taken in one order: links, account, sessions. Whatever changes one account or its links
  also holds that address's advisory lock, so two confirms cannot deadlock.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from loguru import logger
from sqlalchemy import case, delete, exists, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.site import Site, SiteStatus
from app.db.models.site_commerce import (
    EmailStatus,
    OrderStatus,
    PaymentMode,
    SiteAccount,
    SiteLoginLink,
    SiteOrder,
    SiteSession,
)
from app.db.models.tenant import Tenant, TenantStatus
from app.site_builder import buyer_keys, orders, payments
from app.site_builder.collections import _PHONE_CHARS
from app.site_builder.public_errors import PublicApiError, site_not_found
from app.site_builder.secure_hosts import checkout_host

# A "visitor" is a client address (an IPv6 /64); mobile networks share them.
ADDRESS_PER_HOUR = 30  # one visitor on one site
VISITOR_PER_HOUR = 60  # one visitor over all sites
# The most one visitor adds to the site's and the platform's counts, as others see them
VISITOR_SHARE = 50
VISITOR_MAILBOX_SITE_QUARTER = 2
VISITOR_MAILBOX_SITE_DAY = 5
VISITOR_MAILBOX_DAY = 10  # over all sites: half of what the mailbox takes
MAILBOX_SITE_QUARTER = 3
MAILBOX_SITE_DAY = 10
MAILBOX_DAY = 20  # over all sites
SITE_UNKNOWN_DAY = 200  # requests on a site in a day after which unknown addresses get nothing
HOUR, QUARTER, DAY = timedelta(hours=1), timedelta(minutes=15), timedelta(days=1)

TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")  # `secrets.token_urlsafe(32)`: link and session tokens
SESSION_LIFE = timedelta(days=30)  # from sign-in; using it does not extend it
SESSIONS_KEPT = 10
ORDERS_SHOWN = 50
MAX_ADDRESSES = 5
_LIMITS = {"name": 120, "phone": 30, "address": 500}


def available() -> bool:
    """Is buyer sign-in switched on here at all?"""
    return settings.SITE_SIGN_IN_ENABLED and buyer_keys.pepper() is not None


def _sells(db: Session, site: Site) -> bool:
    """Keys that can take a payment here, or an order that was paid."""
    keys = payments.get_settings(db, site.tenant_id)
    if keys is not None and not (
        keys.mode == PaymentMode.TEST and settings.ENVIRONMENT == "production"
    ):
        return True
    return db.execute(
        select(exists().where(SiteOrder.site_id == site.id, SiteOrder.status == OrderStatus.PAID))
    ).scalar_one()


def sign_in_open(db: Session, site: Site) -> bool:
    """Does this site offer sign-in: switched on, published at least once (it may be offline now), not
    suspended, its account in service, and a shop."""
    if not available() or site.published_at is None or site.status == SiteStatus.SUSPENDED:
        return False
    tenant = db.get(Tenant, site.tenant_id)
    return tenant is not None and tenant.status == TenantStatus.ACTIVE and _sells(db, site)


def account_url(db: Session, site: Site) -> str | None:
    """The account page on the secure address, for a site that offers sign-in."""
    host = checkout_host(db, site) if sign_in_open(db, site) else None
    return f"https://{host}/_luran/account" if host else None


def lock_site(db: Session, site_id: UUID) -> None:
    """Hold off a delete of the site until this transaction ends; 404 when it is already gone."""
    found = db.execute(
        select(Site.id).where(Site.id == site_id).with_for_update(read=True, key_share=True)
    ).first()
    if found is None:
        raise site_not_found()


def lock(db: Session, key: str) -> None:
    """A Postgres advisory lock held until the transaction ends."""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key})


def request_link(
    db: Session, site: Site, email: str, visitor: str, *, now: datetime | None = None
) -> None:
    """Queue a sign-in email to `email` (already normalised) for the sender, or quietly do nothing when
    a mailbox or cap limit is reached. Raises 429 only for the visitor's hourly limits and daily total,
    which count every request answered 202. Commits."""
    now = now or datetime.now(UTC)
    site_id, tenant_id = site.id, site.tenant_id
    email_hash = buyer_keys.email_hash(site_id, email)
    mailbox = buyer_keys.mailbox_hash(email)
    lock_site(db, site_id)
    lock(db, f"site-sign-in:visitor:{visitor}")
    lock(db, f"site-sign-in:mailbox:{mailbox}")
    lock(db, f"site-sign-in:site:{site_id}")

    def asked(window: timedelta, *where) -> int:
        return db.execute(
            select(func.count())
            .select_from(SiteLoginLink)
            .where(*where, SiteLoginLink.created_at > now - window)
        ).scalar_one()

    def others(window: timedelta, *where) -> int:
        """Requests of everybody else, each visitor counting for at most VISITOR_SHARE of them."""
        each = (
            select(func.least(func.count(), VISITOR_SHARE).label("n"))
            .select_from(SiteLoginLink)
            .where(
                SiteLoginLink.ip_hash != visitor,
                *where,
                SiteLoginLink.created_at > now - window,
            )
            .group_by(SiteLoginLink.ip_hash)
            .subquery()
        )
        return db.execute(select(func.coalesce(func.sum(each.c.n), 0))).scalar_one()

    mine = SiteLoginLink.ip_hash == visitor
    here = SiteLoginLink.site_id == site_id
    box = SiteLoginLink.mailbox_hash == mailbox
    accepted = SiteLoginLink.refused.is_(False)
    # a visitor's own limits count refused requests too; nobody else's do
    # the day's total (`SITE_SIGN_IN_VISITOR_DAILY`) ignores who is known, so it can answer openly
    if (
        asked(HOUR, mine, here) >= ADDRESS_PER_HOUR
        or asked(HOUR, mine) >= VISITOR_PER_HOUR
        or asked(DAY, mine) >= settings.SITE_SIGN_IN_VISITOR_DAILY
    ):
        db.commit()  # lets the locks go
        seconds = int(HOUR.total_seconds())
        raise PublicApiError(
            429,
            "rate_limited",
            "Too many sign-in requests. Try again later.",
            details={"retryAfterSeconds": seconds},
            headers={"Retry-After": str(seconds)},
        )
    known = db.execute(
        select(
            exists().where(SiteAccount.site_id == site_id, SiteAccount.email_hash == email_hash)
            | exists().where(
                SiteOrder.site_id == site_id,
                SiteOrder.buyer_email_hash == email_hash,
                SiteOrder.status == OrderStatus.PAID,
            )
        )
    ).scalar_one()
    refused = any(
        asked(window, *where) >= limit
        for window, limit, where in (
            (QUARTER, VISITOR_MAILBOX_SITE_QUARTER, (mine, box, here)),
            (DAY, VISITOR_MAILBOX_SITE_DAY, (mine, box, here)),
            (DAY, VISITOR_MAILBOX_DAY, (mine, box)),
            (QUARTER, MAILBOX_SITE_QUARTER, (accepted, box, here)),
            (DAY, MAILBOX_SITE_DAY, (accepted, box, here)),
            (DAY, MAILBOX_DAY, (accepted, box)),
        )
    )
    lock(db, "site-sign-in:platform")  # last
    # Counted for every address, so that both kinds do the same work and fill the same caps.
    # The visitor's own requests count in full against itself: its share as others see it is less.
    visitor_full = asked(DAY, mine) >= settings.SITE_SIGN_IN_VISITOR_UNKNOWN_DAILY
    site_full = others(DAY, here) + asked(DAY, mine, here) >= SITE_UNKNOWN_DAY
    platform_full = others(DAY) + asked(DAY, mine) >= settings.SITE_SIGN_IN_PLATFORM_DAILY
    if not refused and not known and (visitor_full or site_full or platform_full):
        refused = True
        if platform_full:
            logger.warning(
                "site sign-in: the platform's daily cap for unknown addresses is reached"
            )
    db.add(
        SiteLoginLink(
            tenant_id=tenant_id,
            site_id=site_id,
            email=None if refused else email,
            email_hash=email_hash,
            mailbox_hash=mailbox,
            ip_hash=visitor,
            known=known,
            refused=refused,
            status=EmailStatus.SKIPPED if refused else EmailStatus.QUEUED,
            created_at=now,
        )
    )
    db.commit()


def _voided(now: datetime) -> dict:
    """A link that can no longer be sent or used, and holds no address. The row stays: it is what the
    send limits count."""
    return {
        "email": None,
        "token_sha256": None,
        "used_at": func.coalesce(SiteLoginLink.used_at, now),
        "status": case(
            (
                SiteLoginLink.status.in_((EmailStatus.QUEUED, EmailStatus.SENDING)),
                EmailStatus.SKIPPED.value,
            ),
            else_=SiteLoginLink.status,
        ),
    }


def forget_site(db: Session, site_id: UUID) -> None:
    """A site is being deleted (the caller holds its row lock): end every sign-in on it and drop its
    accounts. The link rows are voided rather than deleted, so that deleting and remaking a site does
    not reset the send limits."""
    now = datetime.now(UTC)
    db.execute(
        update(SiteLoginLink)
        .where(SiteLoginLink.site_id == site_id)
        .values(_voided(now))
        .execution_options(synchronize_session=False)
    )
    for model in (SiteSession, SiteAccount):
        db.execute(
            delete(model)
            .where(model.site_id == site_id)
            .execution_options(synchronize_session=False)
        )


# --- the link ------------------------------------------------------------------------------------------


def _digest(token: Any) -> str | None:
    """The stored form of a token, or None for anything that is not shaped like one."""
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        return None
    return hashlib.sha256(token.encode()).hexdigest()


def _link_invalid() -> PublicApiError:
    """One answer for a malformed, unknown, used or expired link and another site's."""
    return PublicApiError(404, "link_invalid", "This link is no longer valid.")


def _usable(site_id: UUID, digest: str, now: datetime) -> tuple:
    return (
        SiteLoginLink.token_sha256 == digest,
        SiteLoginLink.site_id == site_id,
        SiteLoginLink.used_at.is_(None),
        SiteLoginLink.expires_at > now,
    )


def _link_email(db: Session, site_id: UUID, token: Any, now: datetime) -> tuple[str, str]:
    """`(address, token hash)` of a link that can be confirmed now, or `link_invalid`."""
    digest = _digest(token)
    email = None
    if digest is not None:
        email = db.execute(
            select(SiteLoginLink.email).where(*_usable(site_id, digest, now))
        ).scalar_one_or_none()
    if email is None:
        raise _link_invalid()
    return email, digest


def peek(db: Session, site: Site, token: Any, *, now: datetime | None = None) -> str:
    """The address a link signs in, for the confirm page to name. Changes nothing."""
    return _link_email(db, site.id, token, now or datetime.now(UTC))[0]


def account_lock_key(site_id: UUID, email_hash: str) -> str:
    return f"site-account:{site_id}:{email_hash}"


def consume(
    db: Session, site: Site, token: Any, old_session: Any, *, now: datetime | None = None
) -> tuple[str, datetime]:
    """Confirm a link: `(session token, expires_at)`. Makes the account on the first sign-in, voids the
    address's other links, ends the session the browser sent with the request (whoever's it was, on this
    site) and keeps the newest SESSIONS_KEPT. Commits."""
    now = now or datetime.now(UTC)
    site_id, tenant_id = site.id, site.tenant_id
    lock_site(db, site_id)
    email, digest = _link_email(db, site_id, token, now)
    email_hash = buyer_keys.email_hash(site_id, email)
    lock(db, account_lock_key(site_id, email_hash))
    taken = db.execute(  # the one use: a second confirm finds `used_at` set
        update(SiteLoginLink)
        .where(*_usable(site_id, digest, now))
        .values(used_at=now, email=None)
        .returning(SiteLoginLink.id)
        .execution_options(synchronize_session=False)
    ).first()
    if taken is None:
        db.rollback()
        raise _link_invalid()
    db.execute(
        update(SiteLoginLink)
        .where(
            SiteLoginLink.mailbox_hash == buyer_keys.mailbox_hash(email),  # the index
            SiteLoginLink.email_hash == email_hash,  # this address, not its other forms
            SiteLoginLink.site_id == site_id,
            SiteLoginLink.used_at.is_(None),
        )
        .values(used_at=now, email=None)
        .execution_options(synchronize_session=False)
    )
    account_id = db.execute(
        insert(SiteAccount)
        .values(
            id=uuid4(),
            tenant_id=tenant_id,
            site_id=site_id,
            email=email,
            email_hash=email_hash,
            created_at=now,
            last_sign_in_at=now,
        )
        .on_conflict_do_update(
            index_elements=[SiteAccount.site_id, SiteAccount.email_hash],
            set_={"last_sign_in_at": now},
        )
        .returning(SiteAccount.id)
    ).scalar_one()

    replaced = _digest(old_session)
    if replaced is not None:
        db.execute(
            delete(SiteSession)
            .where(SiteSession.token_sha256 == replaced, SiteSession.site_id == site_id)
            .execution_options(synchronize_session=False)
        )
    session = secrets.token_urlsafe(32)
    expires_at = now + SESSION_LIFE
    db.add(
        SiteSession(
            token_sha256=_digest(session),
            tenant_id=tenant_id,
            site_id=site_id,
            account_id=account_id,
            created_at=now,
            expires_at=expires_at,
        )
    )
    db.flush()
    others = (SiteSession.account_id == account_id, SiteSession.token_sha256 != _digest(session))
    newest = (
        select(SiteSession.token_sha256)
        .where(*others)
        .order_by(SiteSession.created_at.desc(), SiteSession.token_sha256)
        .limit(SESSIONS_KEPT - 1)
    )
    db.execute(
        delete(SiteSession)
        .where(*others, SiteSession.token_sha256.notin_(newest))
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return session, expires_at


# --- the signed-in buyer -------------------------------------------------------------------------------


def _session_expired() -> PublicApiError:
    return PublicApiError(401, "session_expired", "Please sign in again.")


def checkout_email(db: Session, site: Site, session: str | None) -> str | None:
    """At checkout: the signed-in buyer's address, which replaces the typed one, or None for a guest.
    A session that was sent and does not resolve is `session_expired` (the renderer drops its cookie),
    also while sign-in is switched off. A guest is `sign_in_required` where the site asks for it and
    sign-in is on."""
    if session is not None:
        if not available():
            raise _session_expired()
        return session_account(db, site.id, session).email
    if site.buyers_must_sign_in and available():
        raise PublicApiError(401, "sign_in_required", "Sign in to order from this shop.")
    return None


def session_account(db: Session, site_id: UUID, session: Any) -> SiteAccount:
    """The account a session on THIS site belongs to, or 401 `session_expired` (none sent, unknown,
    revoked, expired or another site's: one answer)."""
    digest = _digest(session)
    account = None
    if digest is not None:
        account = db.execute(
            select(SiteAccount)
            .join(SiteSession, SiteSession.account_id == SiteAccount.id)
            .where(
                SiteSession.token_sha256 == digest,
                SiteSession.site_id == site_id,
                SiteSession.expires_at > datetime.now(UTC),
                SiteAccount.site_id == site_id,
            )
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
    if account is None:
        raise _session_expired()
    return account


def _locked_account(db: Session, site_id: UUID, session: Any) -> SiteAccount:
    """The session's account, for a change: under the site's and the address's locks, and read again
    once they are held."""
    lock_site(db, site_id)
    account = session_account(db, site_id, session)
    lock(db, account_lock_key(site_id, account.email_hash))
    return session_account(db, site_id, session)


def profile(account: SiteAccount) -> dict[str, Any]:
    return {
        "email": account.email,
        "name": account.name,
        "phone": account.phone,
        "addresses": list(account.addresses or []),
    }


def account_view(db: Session, site: Site, session: Any) -> dict[str, Any]:
    """The account page: what the buyer saved, and the orders paid with the proven address on this
    site, newest first. No buyer field of any order."""
    account = session_account(db, site.id, session)
    rows = db.execute(
        select(SiteOrder)
        .where(
            SiteOrder.site_id == site.id,
            SiteOrder.buyer_email_hash == account.email_hash,
            SiteOrder.status == OrderStatus.PAID,
        )
        .order_by(SiteOrder.created_at.desc(), SiteOrder.id)
        .limit(ORDERS_SHOWN)
    ).scalars()
    return {
        "account": profile(account),
        "orders": [
            {**orders.tracking_view(order), "test": order.mode == PaymentMode.TEST}
            for order in rows
        ],
    }


def _field(value: Any, limit: int) -> tuple[str, str | None]:
    """`(cleaned text, problem)` of one text the buyer typed; None and "" are empty."""
    if value is None:
        return "", None
    if not isinstance(value, str) or any(unicodedata.category(c) == "Cs" for c in value):
        return "", "invalid"  # a lone surrogate cannot be stored
    cleaned = orders._clean(value) or ""
    return cleaned, "too_long" if len(cleaned) > limit else None


def parse_profile(raw: dict[str, Any]) -> tuple[str | None, str | None, list[str]]:
    """`(name, phone, addresses)` of a `PUT account` body. It replaces: what is left out is cleared."""
    errors: dict[str, str] = {}
    name, problem = _field(raw.get("name"), _LIMITS["name"])
    if problem:
        errors["name"] = problem
    phone, problem = _field(raw.get("phone"), _LIMITS["phone"])
    digits = sum(c.isdigit() for c in phone)
    if not problem and phone and (not _PHONE_CHARS.match(phone) or not 7 <= digits <= 15):
        problem = "invalid"
    if problem:
        errors["phone"] = problem
    addresses: list[str] = []
    sent = raw.get("addresses")
    if sent is not None and not isinstance(sent, list):
        errors["addresses"] = "invalid"
    elif sent and len(sent) > MAX_ADDRESSES:
        errors["addresses"] = "too_many"
    else:
        for value in sent or []:
            address, problem = _field(value, _LIMITS["address"])
            if problem or value is None:
                errors["addresses"] = problem or "invalid"
            elif address:
                addresses.append(address)
    if errors:
        raise PublicApiError(
            422,
            "validation_failed",
            "Please check the highlighted fields.",
            details={"fields": errors},
        )
    return name or None, phone or None, addresses


def save_profile(db: Session, site: Site, session: Any, raw: dict[str, Any]) -> dict[str, Any]:
    account = _locked_account(db, site.id, session)
    name, phone, addresses = parse_profile(raw)
    account.name, account.phone, account.addresses = name, phone, addresses
    view = {"account": profile(account)}
    db.commit()
    return view


def sign_out(db: Session, site: Site, session: Any, *, everywhere: bool) -> None:
    account = _locked_account(db, site.id, session)
    which = (
        SiteSession.account_id == account.id
        if everywhere
        else SiteSession.token_sha256 == _digest(session)
    )
    db.execute(delete(SiteSession).where(which).execution_options(synchronize_session=False))
    db.commit()


def delete_account(db: Session, site: Site, session: Any) -> None:
    """The account and its sessions go and its links are voided. Orders stay with the shop; the same
    address signing in again sees them again."""
    site_id = site.id
    account = _locked_account(db, site_id, session)
    db.execute(
        update(SiteLoginLink)
        .where(SiteLoginLink.site_id == site_id, SiteLoginLink.email_hash == account.email_hash)
        .values(_voided(datetime.now(UTC)))
        .execution_options(synchronize_session=False)
    )
    for statement in (
        delete(SiteSession).where(SiteSession.account_id == account.id),
        delete(SiteAccount).where(SiteAccount.id == account.id),
    ):
        db.execute(statement.execution_options(synchronize_session=False))
    db.expunge(account)
    db.commit()
