"""Daily refund budget: a per-tenant, per-UTC-day Redis counter (needs a reachable Redis)."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
import redis.asyncio as aioredis

from app.core.config import settings
from app.services import kb_writer_refund_budget
from app.services.kb_writer_refund_budget import refund_allowed

NOON = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
NEXT_DAY = datetime(2026, 11, 11, 0, 0, 1, tzinfo=UTC)


async def _ttl(tenant_id, now) -> int:
    client = aioredis.from_url(settings.REDIS_URL)
    try:
        return await client.ttl(kb_writer_refund_budget._key(tenant_id, now))
    finally:
        await client.aclose()


async def test_first_refunds_within_budget_then_denied(monkeypatch):
    monkeypatch.setattr(settings, "KB_WRITER_MAX_REFUNDS_PER_DAY", 3)
    tenant = uuid4()

    assert [await refund_allowed(tenant, NOON) for _ in range(5)] == [
        True,
        True,
        True,
        False,
        False,
    ]


async def test_budget_is_per_tenant_and_per_utc_day(monkeypatch):
    monkeypatch.setattr(settings, "KB_WRITER_MAX_REFUNDS_PER_DAY", 1)
    a, b = uuid4(), uuid4()

    assert await refund_allowed(a, NOON) is True
    assert await refund_allowed(a, NOON) is False
    assert await refund_allowed(b, NOON) is True  # another tenant
    assert await refund_allowed(a, NEXT_DAY) is True  # a new UTC day


async def test_key_expires_in_about_two_days():
    tenant = uuid4()
    await refund_allowed(tenant, NOON)

    ttl = await _ttl(tenant, NOON)

    assert 0 < ttl <= 2 * 24 * 60 * 60


async def test_redis_failure_allows_the_refund(monkeypatch):
    def broken(*args, **kwargs):
        raise ConnectionError("redis down")

    monkeypatch.setattr(kb_writer_refund_budget.aioredis, "from_url", broken)
    monkeypatch.setattr(settings, "KB_WRITER_MAX_REFUNDS_PER_DAY", 0)

    assert await refund_allowed(uuid4(), NOON) is True


@pytest.mark.parametrize("tz_hour", [23])
async def test_the_day_is_utc(tz_hour):
    from datetime import timedelta, timezone

    late_lagos = datetime(2026, 11, 10, tz_hour, 30, tzinfo=timezone(timedelta(hours=1)))
    assert kb_writer_refund_budget._key("t", late_lagos).endswith("2026-11-10")
    late_new_york = datetime(2026, 11, 10, 20, 0, tzinfo=timezone(timedelta(hours=-5)))
    assert kb_writer_refund_budget._key("t", late_new_york).endswith("2026-11-11")  # 01:00 UTC
