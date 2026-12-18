"""Cloudinary clean-up for deleted sites, kept off the delete's critical path.

The delete (and an account purge) writes the image ids into `site_pending_asset_deletions` inside its
own transaction; once that has committed the ids are destroyed one by one and each row removed only
when Cloudinary confirms. A failure leaves the row for the next attempt, so an image is never lost
and a Cloudinary outage never fails or rolls back a delete. Every later `flush_pending` retries the
oldest leftovers (the offering photos use the same best-effort rule with an orphan sweep).
"""

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.site import SitePendingAssetDeletion
from app.services.offering_media import destroy_assets

BATCH = 50


def queue_asset_deletions(db: Session, public_ids: list[str]) -> None:
    """Record ids to destroy; call inside the deleting transaction (no commit here)."""
    have = (
        set(
            db.execute(
                select(SitePendingAssetDeletion.public_id).where(
                    SitePendingAssetDeletion.public_id.in_(public_ids)
                )
            ).scalars()
        )
        if public_ids
        else set()
    )
    for public_id in dict.fromkeys(p for p in public_ids if p and p not in have):
        db.add(SitePendingAssetDeletion(public_id=public_id))
    db.flush()


def flush_pending(db: Session, limit: int = BATCH) -> tuple[int, int]:
    """Destroy up to `limit` queued images. Returns (destroyed, still_pending_failures). Commits."""
    rows = list(
        db.execute(
            select(SitePendingAssetDeletion)
            .order_by(SitePendingAssetDeletion.created_at)
            .limit(limit)
        ).scalars()
    )
    destroyed = failed = 0
    for row in rows:
        if destroy_assets([row.public_id]) == 0:
            db.delete(row)
            destroyed += 1
        else:
            row.attempts += 1
            failed += 1
            logger.warning(
                "site asset not destroyed yet ({}, attempt {}); it stays queued",
                row.public_id,
                row.attempts,
            )
    db.commit()
    return destroyed, failed
