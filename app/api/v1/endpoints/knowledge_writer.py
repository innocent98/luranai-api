"""Knowledge Writer endpoints: usage, turn, draft.

Handlers stay thin; the logic lives in `kb_writer_service` (the model call), `kb_writer_usage`
(the turn counter) and `schemas.kb_writer` (request validation). Saving a finished draft is NOT
here: the dashboard calls the existing `POST /knowledge/upload`.

Order inside `/turn` and `/draft`, and why (see the `kb_writer_usage` docstring for the rules):

1. kill switch, 2. rate limit, 3. `validate_request`: all three can reject, so none of them
   touches the counter.
4. `reserve_turns`, then `commit` BEFORE the model call, so no transaction (and no row lock) is
   held across a slow model call. A refused reservation rolls back at once for the same reason.
5. `run_turn`. Any failure after a successful reserve refunds the exact reservation and commits.
6. `record_tokens` and commit. Tokens are cost telemetry only; they are never charged to the tenant.

Known accepted gap: a crash between the reserve commit and the refund keeps the turn charged.
"""

from uuid import UUID

from fastapi import APIRouter, Depends
from loguru import logger
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant_admin, get_db, verify_subscription_active
from app.core.config import settings
from app.schemas.kb_writer import (
    WriterTurnRequest,
    WriterTurnResponse,
    WriterUsageResponse,
    validate_request,
)
from app.schemas.user import UserResponse
from app.services.conversation_counting import month_start
from app.services.kb_writer_service import run_turn
from app.services.kb_writer_usage import (
    CapReached,
    Reservation,
    get_usage,
    record_tokens,
    refund_turns,
    reserve_turns,
)
from app.services.knowledge_service import KnowledgeService
from app.services.tenant_service import TenantService
from app.utils.http_rate_limiter import enforce_kb_writer_rate_limit
from app.utils.kb_writer_errors import CAP_REACHED, DISABLED, KbWriterError

router = APIRouter()

TURN_COST = 1
DRAFT_COST = 3  # (re)generating the whole draft


def _turn_limit(db: Session, tenant_id: UUID) -> int | None:
    """The tenant's monthly cap from its current capabilities; `None` = unlimited.

    A tenant with no capabilities row is treated as unlimited (still counted and rate-limited).
    """
    capabilities = TenantService(db).get_capabilities(tenant_id)
    return capabilities.max_kb_writer_turns_per_month if capabilities else None


def _refund(
    db: Session, tenant_id: UUID, reservation: Reservation, prompt: int = 0, completion: int = 0
) -> None:
    """Give the reserved turns back and commit, THEN record billed tokens separately.

    Two transactions on purpose: a failing token write (telemetry only) must never undo or block
    the refund, so the refund is committed first. Neither failure may hide the real error that
    is being re-raised by the caller: both are logged and swallowed.
    """
    try:
        refund_turns(db, tenant_id, reservation)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Knowledge Writer refund failed for tenant {}", tenant_id)
        return
    if prompt or completion:
        try:
            record_tokens(db, tenant_id, reservation, prompt, completion)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Knowledge Writer token recording failed for tenant {}", tenant_id)


async def _charged_call(
    req: WriterTurnRequest,
    *,
    user: UserResponse,
    db: Session,
    cost: int,
    regenerate: bool,
    require_last_user: bool,
) -> WriterTurnResponse:
    if not settings.KB_WRITER_ENABLED:
        raise KbWriterError(DISABLED)
    await enforce_kb_writer_rate_limit(user.tenant_id)
    validate_request(req, require_last_user=require_last_user)

    tenant_id = user.tenant_id
    limit = _turn_limit(db, tenant_id)
    try:
        reservation = reserve_turns(db, tenant_id, cost, limit)
    except CapReached as exc:
        db.rollback()  # a refused reserve still holds the counter row's lock until this ends
        raise KbWriterError(
            CAP_REACHED, turns_used=exc.turns_used, turns_limit=exc.turns_limit
        ) from exc
    db.commit()  # the turn(s) are charged before the model runs; no transaction spans the call

    try:
        result = await run_turn(req, regenerate=regenerate)
    except BaseException as exc:  # includes cancellation (client gone): never delivered
        _refund(
            db,
            tenant_id,
            reservation,
            getattr(exc, "prompt_tokens", 0),
            getattr(exc, "completion_tokens", 0),
        )
        raise

    try:
        record_tokens(db, tenant_id, reservation, result.prompt_tokens, result.completion_tokens)
        db.commit()
    except Exception:
        # Telemetry only: the tenant already got a real answer and was charged for it.
        db.rollback()
        logger.exception("Knowledge Writer token recording failed for tenant {}", tenant_id)

    return WriterTurnResponse(
        reply=result.reply,
        draft=result.draft,
        topics_covered=result.topics_covered,
        turns_used=reservation.turns_used,
        turns_limit=limit,
    )


@router.get("/usage", response_model=WriterUsageResponse)
async def writer_usage(
    db: Session = Depends(get_db),
    current_user: UserResponse = Depends(get_current_tenant_admin),
    _subscription_check: None = Depends(verify_subscription_active),
) -> WriterUsageResponse:
    """This month's turns, the plan cap, and how many knowledge-source slots are free.

    Stays 200 with `enabled: false` when the kill switch is off, so the dashboard can show the
    tab disabled instead of hiding it.
    """
    tenant_id = current_user.tenant_id
    capabilities = TenantService(db).get_capabilities(tenant_id)
    max_sources = capabilities.max_knowledge_sources if capabilities else None
    return WriterUsageResponse(
        enabled=settings.KB_WRITER_ENABLED,
        turns_used=get_usage(db, tenant_id),
        turns_limit=capabilities.max_kb_writer_turns_per_month if capabilities else None,
        period_start=month_start(),
        free_source_slots=KnowledgeService(db).free_source_slots(tenant_id, max_sources),
    )


@router.post("/turn", response_model=WriterTurnResponse)
async def writer_turn(
    req: WriterTurnRequest,
    db: Session = Depends(get_db),
    current_user: UserResponse = Depends(get_current_tenant_admin),
    _subscription_check: None = Depends(verify_subscription_active),
) -> WriterTurnResponse:
    """One interview turn: costs 1 turn; the last message must come from the tenant."""
    return await _charged_call(
        req,
        user=current_user,
        db=db,
        cost=TURN_COST,
        regenerate=False,
        require_last_user=True,
    )


@router.post("/draft", response_model=WriterTurnResponse)
async def writer_draft(
    req: WriterTurnRequest,
    db: Session = Depends(get_db),
    current_user: UserResponse = Depends(get_current_tenant_admin),
    _subscription_check: None = Depends(verify_subscription_active),
) -> WriterTurnResponse:
    """Regenerate the whole draft from the transcript: costs 3 turns."""
    return await _charged_call(
        req,
        user=current_user,
        db=db,
        cost=DRAFT_COST,
        regenerate=True,
        require_last_user=False,
    )
