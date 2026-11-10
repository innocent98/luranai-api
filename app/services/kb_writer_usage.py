"""Knowledge Writer monthly turn counter (a limit and money path).

Turns are reserved BEFORE the model call and refunded if the call fails, so concurrent requests
cannot overshoot the cap. Every change is one SQL statement: there is no read-then-write anywhere
in here, so two requests racing for the last turn cannot both win.

The period is `conversation_counting.month_start()` (calendar month, UTC): the same month as the
conversation limits, never a second definition.

Transactions: these functions run their statement on the caller's session and do NOT commit. The
caller must commit right after `reserve_turns` (before the slow model call), so the reservation is
visible to other requests and the row lock is not held while the model runs; and must commit the
refund too. Pass the same `now` to `reserve_turns` and `refund_turns` for one request, so a refund
after midnight on the 1st still lands on the month that was charged.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.conversation_counting import month_start

# The INSERT arm is guarded too (INSERT ... SELECT ... WHERE): ON CONFLICT's WHERE only guards the
# UPDATE arm, so without it a first reservation of 3 against a limit of 2 would insert a row.
# `:limit IS NULL` means unlimited. A refused reservation matches no row and returns nothing.
_RESERVE_SQL = text(
    """
    INSERT INTO kb_writer_usage (id, tenant_id, period_start, turns_used, prompt_tokens,
                                 completion_tokens)
    SELECT CAST(:id AS uuid), CAST(:tenant_id AS uuid), :period_start, CAST(:n AS integer), 0, 0
    WHERE CAST(:limit AS integer) IS NULL OR CAST(:n AS integer) <= CAST(:limit AS integer)
    ON CONFLICT (tenant_id, period_start) DO UPDATE
    SET turns_used = kb_writer_usage.turns_used + CAST(:n AS integer), updated_at = now()
    WHERE CAST(:limit AS integer) IS NULL
       OR kb_writer_usage.turns_used + CAST(:n AS integer) <= CAST(:limit AS integer)
    RETURNING turns_used
    """
)

_REFUND_SQL = text(
    """
    UPDATE kb_writer_usage
    SET turns_used = GREATEST(turns_used - CAST(:n AS integer), 0), updated_at = now()
    WHERE tenant_id = CAST(:tenant_id AS uuid) AND period_start = :period_start
    """
)

_TOKENS_SQL = text(
    """
    INSERT INTO kb_writer_usage (id, tenant_id, period_start, turns_used, prompt_tokens,
                                 completion_tokens)
    VALUES (CAST(:id AS uuid), CAST(:tenant_id AS uuid), :period_start, 0,
            CAST(:prompt AS bigint), CAST(:completion AS bigint))
    ON CONFLICT (tenant_id, period_start) DO UPDATE
    SET prompt_tokens = kb_writer_usage.prompt_tokens + CAST(:prompt AS bigint),
        completion_tokens = kb_writer_usage.completion_tokens + CAST(:completion AS bigint),
        updated_at = now()
    """
)

_GET_SQL = text(
    """
    SELECT turns_used FROM kb_writer_usage
    WHERE tenant_id = CAST(:tenant_id AS uuid) AND period_start = :period_start
    """
)


class CapReached(Exception):
    """The reservation would pass the monthly cap; nothing was charged."""

    def __init__(self, turns_used: int, turns_limit: int) -> None:
        super().__init__(f"Knowledge Writer turn cap reached ({turns_used}/{turns_limit})")
        self.turns_used = turns_used
        self.turns_limit = turns_limit


def reserve_turns(
    db: Session, tenant_id: UUID, n: int, limit: int | None, now: datetime | None = None
) -> int:
    """Atomically add `n` turns to this month's count; return the new total.

    `limit=None` is unlimited (still counted). Raises `CapReached` when the whole `n` does not fit
    under `limit`: the count is left exactly as it was (no partial charge).
    """
    if n < 1:
        raise ValueError("n must be at least 1")
    period = month_start(now)
    new_total = db.execute(
        _RESERVE_SQL,
        {
            "id": str(uuid4()),
            "tenant_id": str(tenant_id),
            "period_start": period,
            "n": n,
            "limit": limit,
        },
    ).scalar_one_or_none()
    if new_total is None:
        # Only the message needs the current number; the refusal itself was already decided atomically.
        raise CapReached(get_usage(db, tenant_id, now), limit if limit is not None else 0)
    return new_total


def refund_turns(db: Session, tenant_id: UUID, n: int, now: datetime | None = None) -> None:
    """Give `n` turns back (never below 0). A month with no row is a no-op."""
    if n < 1:
        return
    db.execute(
        _REFUND_SQL,
        {"tenant_id": str(tenant_id), "period_start": month_start(now), "n": n},
    )


def record_tokens(
    db: Session, tenant_id: UUID, prompt: int, completion: int, now: datetime | None = None
) -> None:
    """Add model token usage to this month's totals (informational; never charges a turn)."""
    db.execute(
        _TOKENS_SQL,
        {
            "id": str(uuid4()),
            "tenant_id": str(tenant_id),
            "period_start": month_start(now),
            "prompt": max(prompt, 0),
            "completion": max(completion, 0),
        },
    )


def get_usage(db: Session, tenant_id: UUID, now: datetime | None = None) -> int:
    """Turns used this month; 0 when the tenant has no row yet."""
    used = db.execute(
        _GET_SQL, {"tenant_id": str(tenant_id), "period_start": month_start(now)}
    ).scalar_one_or_none()
    return used or 0
