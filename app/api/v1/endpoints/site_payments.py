"""Site Builder payment settings (tenant API): `/api/v1/site-payments`.

The tenant's own Paystack keys, entered in Settings > Payments (never in chat). The secret is stored
encrypted and is never returned: `GET` answers with the mode and the last four characters only.

* Saving needs a tenant admin on a plan that can publish a site (a checkout is only reachable from a
  published site) and is behind the Site Builder kill switch. Reading and removing are not: a lapsed
  plan or a switched-off builder must never trap a tenant's keys on the platform.
"""

from collections.abc import Callable, Coroutine
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant_admin, get_db
from app.api.v1.endpoints.sites import require_site_builder_enabled
from app.schemas.site_commerce import PaymentKeysPut
from app.schemas.user import UserResponse
from app.services.enhanced_audit_service import EnhancedAuditService
from app.services.entitlements import require_feature
from app.site_builder import payments
from app.site_builder.errors import SiteError
from app.utils.http_rate_limiter import (
    enforce_identifier_limit_nonblocking,
    site_payment_keys_limiter,
)


class _NoEchoRoute(APIRoute):
    """FastAPI's 422 body repeats the rejected value (`input`). On this route that value can be a Paystack
    secret key, so a malformed body gets a fixed message instead and nothing the caller sent is reflected.
    """

    message = "Send public_key and secret_key as text, exactly as Paystack shows them."

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()
        message = self.message

        async def handler(request: Request) -> Response:
            try:
                return await original(request)
            except RequestValidationError:
                raise SiteError(422, "invalid_request", message) from None

        return handler


router = APIRouter(route_class=_NoEchoRoute)


async def _limit_key_saves(user: UserResponse = Depends(get_current_tenant_admin)) -> None:
    """Saving makes a Paystack call with whatever key was typed: without a limit the endpoint would
    be an oracle for testing stolen keys. Per tenant, so rotating users does not help."""
    try:
        await enforce_identifier_limit_nonblocking(
            site_payment_keys_limiter, f"tenant:{user.tenant_id}"
        )
    except HTTPException as exc:
        if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
            raise
        window = site_payment_keys_limiter.window_seconds
        raise SiteError(
            429,
            "rate_limited",
            "Too many attempts to save payment keys. Try again later.",
            headers={"Retry-After": str(window)},
            retry_after_seconds=window,
        ) from exc


def _audit(
    db: Session,
    user: UserResponse,
    action: str,
    description: str,
    *,
    target_type: str = "site_payment_settings",
    target_id: UUID | None = None,
    **meta,
) -> None:
    """A record of who changed what and when (never the keys, not even their last characters)."""
    EnhancedAuditService(db).log_action(
        action_type=action,
        performed_by_type="tenant_admin",
        performed_by_id=user.id,
        performed_by_name=user.email,
        target_type=target_type,
        target_id=target_id or user.tenant_id,
        description=description,
        severity="medium",
        metadata=meta,
        tenant_id=user.tenant_id,
    )


@router.get("")
def get_payment_settings(
    db: Session = Depends(get_db), user: UserResponse = Depends(get_current_tenant_admin)
):
    return {"data": payments.settings_dict(payments.get_settings(db, user.tenant_id))}


@router.put("", dependencies=[Depends(require_site_builder_enabled), Depends(_limit_key_saves)])
def put_payment_settings(
    body: PaymentKeysPut,
    db: Session = Depends(get_db),
    user: UserResponse = Depends(get_current_tenant_admin),
):
    require_feature(db, user.tenant_id, "site_publish")
    row = payments.save_keys(db, user.tenant_id, body.public_key, body.secret_key)
    db.commit()
    _audit(db, user, "site_payment_keys_saved", "Paystack keys saved", mode=row.mode.value)
    return {"data": payments.settings_dict(row)}


@router.delete("")
def delete_payment_settings(
    db: Session = Depends(get_db), user: UserResponse = Depends(get_current_tenant_admin)
):
    removed = payments.delete_keys(db, user.tenant_id)
    db.commit()
    if removed:
        _audit(db, user, "site_payment_keys_removed", "Paystack keys removed")
    return {"data": payments.settings_dict(None)}
