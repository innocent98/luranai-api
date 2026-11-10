"""Knowledge Writer monthly turn counter (a limit and money path).

Turns are reserved BEFORE the model call and refunded if the call fails, so concurrent requests
cannot overshoot the cap. Every change is one SQL statement: there is no read-then-write anywhere
in here, so two requests racing for the last turn cannot both win.

The period is `conversation_counting.month_start()` (calendar month, UTC): the same month as the
conversation limits, never a second definition. `reserve_turns` returns a `Reservation` that
carries the exact period it charged; `refund_turns` and `record_tokens` take that reservation, so
a refund after midnight on the 1st still lands on the month that was charged, never the new one.

Transaction rules for the caller (the endpoint). These functions run on the caller's session and
do NOT commit:

1. Validate everything that can reject the request BEFORE reserving (shape, lengths, roles, rate
   limit, capability), so a rejected request never touches the counter.
2. Reserve, then `db.commit()` BEFORE the model call. Never hold the transaction across the model
   call: the reserve statement leaves the tenant's counter row locked until the transaction ends,
   and every other writer request for that tenant would queue behind the model. The commit also
   flushes any other dirty ORM state in the session, so keep the session clean at that point.
3. When `reserve_turns` raises `CapReached`, call `db.rollback()` (or commit) IMMEDIATELY, before
   building the error response: a refused `ON CONFLICT DO UPDATE ... WHERE <false>` still locks
   the existing row until the transaction ends.
4. On model failure, or malformed output after the single retry: `refund_turns(db, tenant_id,
   reservation)` then `db.commit()`. The retry never reserves again.
5. On success: `record_tokens(db, tenant_id, reservation, prompt, completion)` then `db.commit()`.

Refund budget: a failed call refunds its turns, but only within `KB_WRITER_MAX_REFUNDS_PER_DAY`
refunds per tenant per UTC day (`kb_writer_refund_budget`, counted in Redis). Past the budget the
failed turn stays CHARGED and `kb_writer_refund_budget_exhausted` is logged; if Redis is down the
refund goes ahead (tenant-friendly, like the fail-open limiter) and that is logged too. Without
the budget a tenant could cause failures on purpose and spend model calls for free, bounded only
by the per-minute rate limit. The refund commit comes first; billed tokens are then recorded in
a separate transaction, so a token-write failure can never undo a refund.

Known accepted gap: a crash between the reserve commit and the refund leaves the turn charged (the
tenant loses a turn; the cap is never overshot).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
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


@dataclass(frozen=True)
class Reservation:
    """What `reserve_turns` charged: the new total, the exact period, and how many turns."""

    turns_used: int
    period_start: datetime
    n: int


def _period(now: datetime | None) -> datetime:
    """`month_start` of `now`, with a timezone-aware `now` converted to naive UTC first.

    The column is `timestamp without time zone`: binding an aware value could shift the period.
    """
    if now is not None and now.tzinfo is not None:
        now = now.astimezone(UTC).replace(tzinfo=None)
    return month_start(now)


def reserve_turns(
    db: Session, tenant_id: UUID, n: int, limit: int | None, now: datetime | None = None
) -> Reservation:
    """Atomically add `n` turns to this month's count and return the `Reservation`.

    `limit=None` is unlimited (still counted). Raises `CapReached` when the whole `n` does not fit
    under `limit`: the count is left exactly as it was (no partial charge). See the module
    docstring for the commit/rollback rules the caller must follow.
    """
    if n < 1:
        raise ValueError("n must be at least 1")
    period = _period(now)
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
    return Reservation(turns_used=new_total, period_start=period, n=n)


def refund_turns(db: Session, tenant_id: UUID, reservation: Reservation) -> None:
    """Give the reservation's turns back to the period it charged (never below 0; no row = no-op).

    A reservation with `n < 1` (hand-built; `reserve_turns` never makes one) is a no-op.
    """
    if reservation.n < 1:
        return
    db.execute(
        _REFUND_SQL,
        {
            "tenant_id": str(tenant_id),
            "period_start": reservation.period_start,
            "n": reservation.n,
        },
    )


def record_tokens(
    db: Session, tenant_id: UUID, reservation: Reservation, prompt: int, completion: int
) -> None:
    """Add model token usage to the reservation's period (informational; never charges a turn)."""
    db.execute(
        _TOKENS_SQL,
        {
            "id": str(uuid4()),
            "tenant_id": str(tenant_id),
            "period_start": reservation.period_start,
            "prompt": max(prompt, 0),
            "completion": max(completion, 0),
        },
    )


def get_usage(db: Session, tenant_id: UUID, now: datetime | None = None) -> int:
    """Turns used this month; 0 when the tenant has no row yet."""
    used = db.execute(
        _GET_SQL, {"tenant_id": str(tenant_id), "period_start": _period(now)}
    ).scalar_one_or_none()
    return used or 0
