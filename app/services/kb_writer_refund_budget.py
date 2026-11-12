"""Daily refund budget for Knowledge Writer failures (see the `kb_writer_usage` docstring).

A failed model call refunds the turns it reserved. Without a limit, a tenant could make calls fail
on purpose and spend model calls that are never charged, bounded only by the per-minute rate
limit. So each tenant gets `KB_WRITER_MAX_REFUNDS_PER_DAY` refunds per UTC day; past that the
failed turn stays charged.

The count lives in Redis (`kb_writer_refunds:{tenant_id}:{YYYY-MM-DD}`, INCR with a ~2 day
expiry), reached the same way the rate limiters reach it (`settings.REDIS_URL`, `redis.asyncio`).
If Redis is unavailable the refund goes ahead: tenant-friendly and consistent with the fail-open
default of the rate limiter. That path is logged.
"""

from datetime import UTC, datetime
from uuid import UUID

import redis.asyncio as aioredis
from loguru import logger

from app.core.config import settings

# Longer than the UTC day it counts, so a key never lapses mid-day, and cleans itself up.
_KEY_TTL_SECONDS = 2 * 24 * 60 * 60

EXHAUSTED_TAG = "kb_writer_refund_budget_exhausted"
REDIS_DOWN_TAG = "kb_writer_refund_budget_redis_unavailable"


def _key(tenant_id: UUID | str, now: datetime | None) -> str:
    day = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%d")
    return f"kb_writer_refunds:{tenant_id}:{day}"


async def refund_allowed(tenant_id: UUID | str, now: datetime | None = None) -> bool:
    """Count one refund for this tenant today; True while it is within the daily budget.

    Attempts past the budget are counted too (harmless: the key only drives a comparison).
    Any Redis error answers True (refund) and is logged.
    """
    key = _key(tenant_id, now)
    try:
        # A short-lived client per call: refunds are rare, and a cached client would be tied to
        # the event loop that created it.
        client = aioredis.from_url(settings.REDIS_URL, encoding="utf-8", decode_responses=True)
        try:
            pipe = client.pipeline()
            pipe.incr(key)
            pipe.expire(key, _KEY_TTL_SECONDS)
            count, _ = await pipe.execute()
        finally:
            await client.aclose()
    except Exception as exc:
        logger.warning(
            "{} tenant_id={} error={}; refunding", REDIS_DOWN_TAG, tenant_id, type(exc).__name__
        )
        return True
    return int(count) <= settings.KB_WRITER_MAX_REFUNDS_PER_DAY
