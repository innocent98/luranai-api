"""Daily 90-day retention for explore_events (privacy).

Deliberately NOT gated by any Explore feature flag: rows must age out even when a flag is
switched off. Logs counts only, never row contents.
"""

from datetime import timedelta

from loguru import logger
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models.explore import ExploreEvent
from app.db.session import SessionLocal
from app.utils.datetime import utcnow_aware

EVENT_RETENTION_DAYS = 90
BATCH_SIZE = 5000
MAX_BATCHES = 40


async def purge_old_explore_events(ctx: dict) -> int:
    """Delete explore_events older than EVENT_RETENTION_DAYS; returns rows deleted."""
    db: Session = SessionLocal()
    deleted = 0
    try:
        cutoff = utcnow_aware() - timedelta(days=EVENT_RETENTION_DAYS)
        for _ in range(MAX_BATCHES):
            oldest = (
                select(ExploreEvent.id)
                .where(ExploreEvent.created_at < cutoff)
                .order_by(ExploreEvent.created_at)
                .limit(BATCH_SIZE)
            )
            res = db.execute(delete(ExploreEvent).where(ExploreEvent.id.in_(oldest)))
            db.commit()
            if not res.rowcount:
                break
            deleted += res.rowcount
        logger.info("Explore events retention: {} rows deleted", deleted)
        return deleted
    except Exception as e:
        logger.error("Error in purge_old_explore_events: {}", type(e).__name__)
        db.rollback()
        return deleted
    finally:
        db.close()
