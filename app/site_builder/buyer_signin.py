"""Buyer sign-in by emailed link on a site's secure address."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import case, delete, func, update
from sqlalchemy.orm import Session

from app.db.models.site_commerce import EmailStatus, SiteAccount, SiteLoginLink, SiteSession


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
