"""Platform admin subscription management endpoints."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from loguru import logger
from sqlalchemy.orm import Session

from app.api.deps import get_current_super_admin, get_db
from app.db.models.tenant import Tenant
from app.schemas.platform_admin import PlatformAdminResponse
from app.schemas.platform_subscription import (
    BillingCurrencyOverrideRequest,
    BillingCurrencyOverrideResponse,
    BillingFlagResolveRequest,
    BillingFlagResponse,
    EnterpriseOfferRequest,
    EnterpriseOfferResponse,
    PaymentTransactionResponse,
    SubscriptionOverrideResponse,
    TenantSubscriptionDetailResponse,
    TrialReminderHistoryResponse,
    TenantSubscriptionOverrideRequest,
    TrialExtensionRequest,
    TrialExtensionResponse,
)
from app.services.billing.currency import (
    CurrencyUnchangedError,
    OverrideNotRecordedError,
    TenantNotFoundError,
    override_billing_currency,
)
from app.services.billing.enterprise import (
    MembersTooLargeError,
    OfferNotRecordedError,
    OfferUnavailableError,
    create_offer,
    get_open_offer,
    offer_view,
)
from app.services.billing.providers.base import ProviderError
from app.services.platform_subscription_service import PlatformSubscriptionService
from app.services.subscription_service import SubscriptionChangedError
from app.utils.http_rate_limiter import platform_admin_rate_limit

router = APIRouter()

_CURRENCY_UNCHANGED = {
    "code": "currency_unchanged",
    "message": "The tenant already bills in this currency.",
}
_TENANT_NOT_FOUND = {"code": "tenant_not_found", "message": "Tenant not found"}
_PROVIDER_ERROR = {"code": "provider_error", "message": "Payment provider error"}
_SUBSCRIPTION_CHANGED = {
    "code": "subscription_changed",
    "message": (
        "The subscription changed while this request was processed. "
        "Review the tenant and try again."
    ),
}
_OVERRIDE_NOT_RECORDED = {
    "code": "override_not_recorded_retry",
    "message": (
        "The payment provider subscription was cancelled but the change could not be saved. "
        "Retry the override."
    ),
}
_MEMBERS_TOO_LARGE = {
    "code": "members_too_large",
    "message": "That team size is above the largest Enterprise price that can be charged online.",
}
_CHECKOUT_UNAVAILABLE = {
    "code": "checkout_unavailable",
    "message": "No card provider is configured for this tenant's currency.",
}
_OFFER_NOT_FOUND = {"code": "offer_not_found", "message": "No open Enterprise offer"}
_OFFER_NOT_RECORDED = {
    "code": "offer_not_recorded",
    "message": "The offer could not be saved. Nothing was offered to the tenant; retry.",
}
_FLAG_NOT_FOUND = {"code": "flag_not_found", "message": "Billing flag not found"}
_ALREADY_RESOLVED = {
    "code": "already_resolved",
    "message": "This billing flag has already been resolved.",
}


@router.post(
    "/{tenant_id}/override",
    response_model=SubscriptionOverrideResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(platform_admin_rate_limit)],
)
def override_tenant_subscription(
    tenant_id: UUID,
    request: TenantSubscriptionOverrideRequest,
    db: Session = Depends(get_db),
    current_admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """
    Manually override a tenant's subscription (platform admin only).

    Use cases:
    - Enterprise deals negotiated offline
    - Promotional upgrades
    - VIP customer exceptions
    - Support resolutions

    The override is recorded in subscription history for audit trail.

    Args:
        tenant_id: Tenant UUID to override
        request: Override details (tier, billing_cycle, reason, apply_tier_capabilities)
        db: Database session
        current_admin: Current platform admin

    Returns:
        SubscriptionOverrideResponse with success message and details
    """
    service = PlatformSubscriptionService(db)

    try:
        result = service.override_tenant_subscription(
            tenant_id=tenant_id,
            tier=request.tier,
            billing_cycle=request.billing_cycle,
            reason=request.reason,
            admin_id=current_admin.id,
            admin_name=current_admin.email,
            apply_tier_capabilities=request.apply_tier_capabilities,
        )
        return result
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to override subscription: {str(e)}",
        ) from e


@router.post(
    "/{tenant_id}/trial/extend",
    response_model=TrialExtensionResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(platform_admin_rate_limit)],
)
def extend_trial_period(
    tenant_id: UUID,
    request: TrialExtensionRequest,
    db: Session = Depends(get_db),
    current_admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """
    Extend a tenant's trial period (platform admin only).

    Use cases:
    - Sales demos require more time
    - Support issues delayed customer evaluation
    - Re-engagement campaigns for expired trials
    - Special promotional extensions

    Can extend active trials or reactivate expired trials.
    Only works for tenants on trial tier.

    Args:
        tenant_id: Tenant UUID to extend
        request: Extension details (days, reason)
        db: Database session
        current_admin: Current platform admin

    Returns:
        TrialExtensionResponse with new trial end date
    """
    service = PlatformSubscriptionService(db)

    try:
        result = service.extend_trial(
            tenant_id=tenant_id,
            days=request.days,
            reason=request.reason,
            admin_id=current_admin.id,
            admin_name=current_admin.email,
        )
        return result
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to extend trial: {str(e)}",
        ) from e


@router.post(
    "/{tenant_id}/billing-currency",
    response_model=BillingCurrencyOverrideResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(platform_admin_rate_limit)],
)
async def override_tenant_billing_currency(
    tenant_id: UUID,
    request: BillingCurrencyOverrideRequest,
    db: Session = Depends(get_db),
    current_admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """
    Set a tenant's billing currency (super admin only). The admin's choice is a lock.

    With a live paid subscription in the other currency, its provider subscription is cancelled
    (stored id only) and access runs to the end of the paid period; the tenant re-subscribes in
    the new currency. Audited in the subscription history and the platform audit log.

    Errors: 400 currency_unchanged, 404 tenant_not_found, 409 subscription_changed,
    502 provider_error (nothing changed).
    """
    try:
        return await override_billing_currency(
            db,
            tenant_id,
            request.currency,
            request.reason,
            current_admin.id,
            current_admin.full_name,  # a display name: audit rows never carry e-mails
        )
    except TenantNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_TENANT_NOT_FOUND) from e
    except CurrencyUnchangedError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=_CURRENCY_UNCHANGED
        ) from e
    except ProviderError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_PROVIDER_ERROR) from e
    except SubscriptionChangedError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=_SUBSCRIPTION_CHANGED
        ) from e
    except OverrideNotRecordedError as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_OVERRIDE_NOT_RECORDED
        ) from e
    except Exception as e:
        logger.error("Billing currency override failed: {}", type(e).__name__)
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to override billing currency.",
        ) from e


@router.post(
    "/{tenant_id}/enterprise-offer",
    response_model=EnterpriseOfferResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(platform_admin_rate_limit)],
)
async def create_enterprise_offer(
    tenant_id: UUID,
    request: EnterpriseOfferRequest,
    db: Session = Depends(get_db),
    current_admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """
    Create an Enterprise offer for a tenant (super admin only).

    The price is members x the per-member rate (annual = 10 x monthly) in the tenant's own billing
    currency; the request carries no amount. A custom card plan is created at the tenant's
    provider, and any previous open offer for the tenant is voided. The tenant then pays through
    the normal checkout with ``tier: "enterprise"``. Offers expire after 14 days.

    Errors: 404 tenant_not_found, 422 members_too_large, 409 subscription_changed,
    502 provider_error (nothing stored), 503 checkout_unavailable, 500 offer_not_recorded.
    """
    try:
        offer = await create_offer(
            db,
            tenant_id,
            request.members,
            request.billing_cycle,
            request.reason,
            current_admin.id,
            current_admin.full_name,  # a display name: audit rows never carry e-mails
        )
    except TenantNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_TENANT_NOT_FOUND) from e
    except MembersTooLargeError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=_MEMBERS_TOO_LARGE
        ) from e
    except OfferUnavailableError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_CHECKOUT_UNAVAILABLE
        ) from e
    except ProviderError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_PROVIDER_ERROR) from e
    except SubscriptionChangedError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=_SUBSCRIPTION_CHANGED
        ) from e
    except OfferNotRecordedError as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_OFFER_NOT_RECORDED
        ) from e
    except Exception as e:
        logger.error("Enterprise offer creation failed: {}", type(e).__name__)
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create the Enterprise offer.",
        ) from e
    return offer_view(offer)


@router.get(
    "/{tenant_id}/enterprise-offer",
    response_model=EnterpriseOfferResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(platform_admin_rate_limit)],
)
def get_enterprise_offer(
    tenant_id: UUID,
    db: Session = Depends(get_db),
    current_admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """The tenant's open (unexpired) Enterprise offer, or 404 offer_not_found (super admin only).
    A paid, void or expired offer is not returned. 404 tenant_not_found for an unknown tenant."""
    if db.get(Tenant, tenant_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_TENANT_NOT_FOUND)
    offer = get_open_offer(db, tenant_id)
    if offer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_OFFER_NOT_FOUND)
    return offer_view(offer)


# Declared before "/{tenant_id}": a single-segment path would otherwise be taken as a tenant id.
@router.get(
    "/billing-flags",
    response_model=list[BillingFlagResponse],
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(platform_admin_rate_limit)],
)
def list_billing_flags(
    status_filter: Literal["open", "resolved", "all"] = Query(
        "open", alias="status", description="open (default), resolved or all"
    ),
    db: Session = Depends(get_db),
    current_admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """
    List billing review flags, newest first (super admin only).

    A flag is raised when a non-Nigerian card pays a tenant's first Naira charge. The payment
    stands; the flag is for review only.
    """
    return PlatformSubscriptionService(db).list_billing_flags(status_filter)


@router.post(
    "/billing-flags/{flag_id}/resolve",
    response_model=BillingFlagResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(platform_admin_rate_limit)],
)
def resolve_billing_flag(
    flag_id: UUID,
    request: BillingFlagResolveRequest,
    db: Session = Depends(get_db),
    current_admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """Resolve a billing review flag (super admin only). Errors: 404 flag_not_found,
    409 already_resolved."""
    try:
        return PlatformSubscriptionService(db).resolve_billing_flag(
            flag_id, current_admin.id, current_admin.full_name, request.resolution
        )
    except LookupError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_FLAG_NOT_FOUND) from e
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_ALREADY_RESOLVED) from e


@router.get(
    "/{tenant_id}",
    response_model=TenantSubscriptionDetailResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(platform_admin_rate_limit)],
)
def get_tenant_subscription_details(
    tenant_id: UUID,
    db: Session = Depends(get_db),
    current_admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """
    Get complete subscription details for a tenant (platform admin only).

    Returns:
    - Current subscription status and tier
    - Trial and billing dates
    - Manual capability overrides
    - Recent subscription history
    - Payment statistics

    Args:
        tenant_id: Tenant UUID
        db: Database session
        current_admin: Current platform admin

    Returns:
        TenantSubscriptionDetailResponse with full details
    """
    service = PlatformSubscriptionService(db)

    try:
        details = service.get_subscription_details(tenant_id)
        return details
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        ) from e
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get subscription details: {str(e)}",
        ) from e


@router.get(
    "/payments/all",
    response_model=list[PaymentTransactionResponse],
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(platform_admin_rate_limit)],
)
def list_payment_transactions(
    tenant_id: UUID | None = Query(None, description="Filter by tenant"),
    status_filter: str | None = Query(None, description="Filter by payment status"),
    limit: int = Query(100, ge=1, le=1000, description="Maximum results"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    db: Session = Depends(get_db),
    current_admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """
    List payment transactions (platform admin only).

    Use cases:
    - Financial reconciliation
    - Review failed payments
    - Audit trail
    - Revenue reporting

    Supports filtering by tenant, status, and pagination.

    Args:
        tenant_id: Optional tenant filter
        status_filter: Optional status filter (success, pending, failed)
        limit: Maximum results (1-1000)
        offset: Pagination offset
        db: Database session
        current_admin: Current platform admin

    Returns:
        List of payment transactions with tenant names
    """
    service = PlatformSubscriptionService(db)

    try:
        transactions = service.get_payment_transactions(
            tenant_id=tenant_id,
            status=status_filter,
            limit=limit,
            offset=offset,
        )
        return transactions
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list transactions: {str(e)}",
        ) from e


@router.get(
    "/reminders/trial",
    response_model=TrialReminderHistoryResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(platform_admin_rate_limit)],
)
def list_trial_reminder_history(
    tenant_id: UUID | None = Query(None, description="Filter by tenant"),
    days_remaining: int | None = Query(
        None,
        ge=0,
        le=365,
        description="Filter by reminder window in days (e.g., 14, 7, 3, 1, 0)",
    ),
    status_filter: str | None = Query(
        None,
        description="Filter by delivery status (sent, failed, skipped, pending)",
    ),
    limit: int = Query(100, ge=1, le=1000, description="Maximum results"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    db: Session = Depends(get_db),
    current_admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """
    List trial reminder email history (platform admin only).

    Useful for auditing reminder delivery and troubleshooting notification gaps.
    """
    service = PlatformSubscriptionService(db)

    try:
        return service.get_trial_reminder_history(
            tenant_id=tenant_id,
            days_remaining=days_remaining,
            status=status_filter,
            limit=limit,
            offset=offset,
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch trial reminder history: {str(e)}",
        ) from e


@router.get(
    "/reminders/renewal",
    response_model=TrialReminderHistoryResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(platform_admin_rate_limit)],
)
def list_renewal_reminder_history(
    tenant_id: UUID | None = Query(None, description="Filter by tenant"),
    days_remaining: int | None = Query(
        None,
        ge=1,
        le=365,
        description="Filter by reminder window in days (e.g., 7, 3, 1)",
    ),
    status_filter: str | None = Query(
        None,
        description="Filter by delivery status (sent, failed, skipped, pending)",
    ),
    limit: int = Query(100, ge=1, le=1000, description="Maximum results"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    db: Session = Depends(get_db),
    current_admin: PlatformAdminResponse = Depends(get_current_super_admin),
):
    """
    List paid-subscription renewal reminder email history (platform admin only).

    Useful for auditing renewal reminder delivery before charge dates.
    """
    service = PlatformSubscriptionService(db)

    try:
        return service.get_renewal_reminder_history(
            tenant_id=tenant_id,
            days_remaining=days_remaining,
            status=status_filter,
            limit=limit,
            offset=offset,
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch renewal reminder history: {str(e)}",
        ) from e
