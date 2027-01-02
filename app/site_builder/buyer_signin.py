"""Buyer sign-in by emailed link on a site's secure address.

* **Asking** (`request_link`) only queues a row. It never makes an account and always answers the same
  way, whether or not the address has one. The limits are counted in the database (the Redis limiters
  fail open), under advisory locks taken in one order: client address, mailbox, site, platform. The
  account or paid order of an address changes one thing only: the site and platform caps, which exist to
  stop mail to strangers, do not hold it.
* Sign-in exists only for a **shop** (`sign_in_open`), so a throwaway site cannot make Luran mail
  strangers.
* Every transaction here that writes first locks its site row `FOR KEY SHARE` (`lock_site`): the sign-in
  tables have no foreign key to `sites`, so this is what stops a row being added behind a site delete.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import case, delete, exists, func, select, text, update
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
from app.site_builder import buyer_keys, payments
from app.site_builder.public_errors import PublicApiError, site_not_found

ADDRESS_PER_HOUR = 30  # per site; mobile networks share addresses
MAILBOX_SITE_QUARTER = 3
MAILBOX_SITE_DAY = 10
MAILBOX_DAY = 20  # over all sites
SITE_UNKNOWN_DAY = 200
HOUR, QUARTER, DAY = timedelta(hours=1), timedelta(minutes=15), timedelta(days=1)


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
    a mailbox or cap limit is reached. Raises 429 only for the client address limit. Commits."""
    now = now or datetime.now(UTC)
    site_id, tenant_id = site.id, site.tenant_id
    email_hash = buyer_keys.email_hash(site_id, email)
    mailbox = buyer_keys.mailbox_hash(email)
    lock_site(db, site_id)
    lock(db, f"site-sign-in:address:{site_id}:{visitor}")
    lock(db, f"site-sign-in:mailbox:{mailbox}")
    lock(db, f"site-sign-in:site:{site_id}")

    def asked(window: timedelta, *where) -> int:
        return db.execute(
            select(func.count())
            .select_from(SiteLoginLink)
            .where(*where, SiteLoginLink.created_at > now - window)
        ).scalar_one()

    if (
        asked(HOUR, SiteLoginLink.ip_hash == visitor, SiteLoginLink.site_id == site_id)
        >= ADDRESS_PER_HOUR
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
    this_site = (SiteLoginLink.mailbox_hash == mailbox, SiteLoginLink.site_id == site_id)
    if (
        asked(QUARTER, *this_site) >= MAILBOX_SITE_QUARTER
        or asked(DAY, *this_site) >= MAILBOX_SITE_DAY
        or asked(DAY, SiteLoginLink.mailbox_hash == mailbox) >= MAILBOX_DAY
    ):
        db.commit()
        return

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
    if not known:
        unknown = SiteLoginLink.known.is_(False)
        if asked(DAY, unknown, SiteLoginLink.site_id == site_id) >= SITE_UNKNOWN_DAY:
            db.commit()
            return
        lock(db, "site-sign-in:platform")  # last, and only on this path
        if asked(DAY, unknown) >= settings.SITE_SIGN_IN_PLATFORM_DAILY:
            db.commit()
            return
    db.add(
        SiteLoginLink(
            tenant_id=tenant_id,
            site_id=site_id,
            email=email,
            email_hash=email_hash,
            mailbox_hash=mailbox,
            ip_hash=visitor,
            known=known,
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
