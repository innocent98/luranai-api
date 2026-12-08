"""Subscription management endpoints."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from loguru import logger
from sqlalchemy.orm import Session

from app.api.deps import get_current_tenant_admin, get_current_user, get_db
from app.core.config import settings
from app.db.models.tenant import Tenant
from app.schemas.payment import (
    PaymentInitializeRequest,
    PaymentInitializeResponse,
    PaymentVerificationRequest,
    PaymentVerificationResponse,
)
from app.schemas.platform_subscription import PricingPlanResponse, SubscriptionHistoryResponse
from app.schemas.subscription import (
    MySubscriptionResponse,
    SubscriptionCancelRequest,
    SubscriptionCancelResponse,
    SubscriptionDowngradeRequest,
    SubscriptionDowngradeResponse,
)
from app.schemas.user import UserResponse
from app.services.billing import checkout
from app.services.billing.providers.base import InvalidReferenceError, ProviderError
from app.services.plan_catalog import NO_PAID_SUBSCRIPTION_TIERS
from app.services.platform_subscription_service import PlatformSubscriptionService
from app.services.subscription_service import (
    SubscriptionChangedError,
    SubscriptionService,
    settle_ended_trial,
)
from app.utils.http_rate_limiter import (
    payment_rate_limit,
    subscription_rate_limit,
    subscription_read_rate_limit,
)

router = APIRouter()

_CHECKOUT_UNAVAILABLE = {
    "code": "checkout_unavailable",
    "message": "Card checkout in this currency is not available yet. Please contact us.",
}
_PAYMENT_MISMATCH = {
    "code": "payment_mismatch",
    "message": (
        "This payment does not match the checkout. You have not been upgraded; "
        "contact support if you were charged."
    ),
}
_PROVIDER_ERROR = {"code": "provider_error", "message": "Payment provider error"}
_SUBSCRIPTION_CHANGED = {
    "code": "subscription_changed",
    "message": (
        "Your subscription changed while we processed this request. "
        "Please review it and try again."
    ),
}
_INVALID_TRANSACTION = {
    "code": "invalid_transaction",
    "message": "Invalid transaction reference",
}
_SETTLE_FAILED = {
    "code": "settlement_failed",
    "message": "We could not complete your upgrade. Please try again or contact support.",
}


@router.post(
    "/upgrade/initialize",
    response_model=PaymentInitializeResponse,
    dependencies=[Depends(payment_rate_limit)],
)
async def initialize_subscription_payment(
    payment_request: PaymentInitializeRequest,
    current_user: UserResponse = Depends(get_current_tenant_admin),
    db: Session = Depends(get_db),
):
    """
    Initialize payment for subscription upgrade.

    Creates a Paystack transaction and returns payment URL.
    User will be redirected to Paystack to complete payment.

    After payment, webhook will handle subscription upgrade automatically.

    Args:
        payment_request: Payment initialization request with tier and billing cycle
        current_user: Current authenticated tenant admin
        db: Database session

    Returns:
        Payment initialization response with authorization URL

    Raises:
        HTTPException 400: Invalid tier or billing cycle
        HTTPException 402: Trial expired or subscription inactive
    """
    # Validate tier and billing cycle
    # "enterprise" is allowed through only to reach the offer check in checkout.start_checkout
    # (400 without an open offer for this tenant); it has no standard price of its own.
    if payment_request.tier not in ["lite", "professional", "growth", "enterprise"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid tier. Choose 'lite', 'professional', or 'growth'. For Enterprise, contact sales.",
        )

    if payment_request.billing_cycle not in ["monthly", "annual"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid billing cycle. Choose 'monthly' or 'annual'.",
        )

    from app.db.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == current_user.tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")

    try:
        session = await checkout.start_checkout(
            db,
            tenant,
            current_user.email,
            payment_request.tier,
            payment_request.billing_cycle,
            f"{settings.FRONTEND_URL}/dashboard/settings/subscription/callback",
            payment_request.checkout_country,
        )
    except checkout.CheckoutUnavailable as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_CHECKOUT_UNAVAILABLE
        ) from e
    except ProviderError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_PROVIDER_ERROR) from e
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to initialize payment.",
        ) from e

    return PaymentInitializeResponse(
        authorization_url=session.authorization_url,
        access_code=session.access_code,
        reference=session.reference,
        amount=session.amount,
        currency=session.currency,
        provider=session.provider,
    )


@router.post(
    "/upgrade/verify",
    response_model=PaymentVerificationResponse,
    dependencies=[Depends(payment_rate_limit)],
)
async def verify_subscription_payment(
    verification_request: PaymentVerificationRequest,
    current_user: UserResponse = Depends(get_current_tenant_admin),
    db: Session = Depends(get_db),
):
    """
    Verify a payment after the provider redirect.

    Paystack (NGN): verifies the payment for UI feedback; the webhook performs the upgrade.
    Flutterwave (USD): re-verifies the charge with Flutterwave and, only if status, reference,
    currency and amount all match the checkout, upgrades the subscription (idempotent).

    Raises:
        HTTPException 400: Invalid transaction reference
        HTTPException 403: Transaction belongs to a different tenant
        HTTPException 404: Transaction not found
        HTTPException 409: Charge does not match the checkout (payment_mismatch)
        HTTPException 502: Provider error (retry later)
    """
    try:
        outcome = await checkout.complete_checkout(
            db,
            current_user.tenant_id,
            verification_request.reference,
            verification_request.transaction_id,
        )
    except checkout.TransactionNotFound as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found"
        ) from e
    except checkout.TransactionForbidden as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unauthorized: Transaction belongs to different tenant",
        ) from e
    except checkout.InvalidTransactionReference as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=_INVALID_TRANSACTION
        ) from e
    except checkout.CheckoutMismatch as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_PAYMENT_MISMATCH) from e
    except InvalidReferenceError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=_INVALID_TRANSACTION
        ) from e
    except ProviderError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_PROVIDER_ERROR) from e
    except checkout.CheckoutSettleError as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=_SETTLE_FAILED
        ) from e
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to verify payment.",
        ) from e

    transaction, charge = outcome.transaction, outcome.charge
    if transaction.provider != "flutterwave" and charge is not None:
        # Paystack: live provider status for UI feedback (the webhook settles).
        return PaymentVerificationResponse(
            status=charge.status,
            reference=charge.reference,
            amount=charge.amount,
            currency=charge.currency,
            paid_at=charge.raw.get("paid_at"),
            channel=charge.raw.get("channel"),
            customer_email=charge.customer_email,
            subscription_code=transaction.subscription_code,
            provider=transaction.provider,
            tier=transaction.tier,
            billing_cycle=transaction.billing_cycle,
        )
    return PaymentVerificationResponse(
        status="success" if transaction.status == "success" else "pending",
        reference=transaction.reference,
        amount=transaction.amount,
        currency=transaction.currency,
        paid_at=transaction.paid_at,
        channel=transaction.channel,
        customer_email=transaction.customer_email,
        subscription_code=transaction.subscription_code,
        provider=transaction.provider,
        tier=transaction.tier,
        billing_cycle=transaction.billing_cycle,
    )


@router.get(
    "/plans",
    response_model=list[PricingPlanResponse],
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(subscription_read_rate_limit)],
)
async def get_pricing_plans(
    currency: Literal["NGN", "USD"] | None = None,
    db: Session = Depends(get_db),
):
    """
    Get public pricing information for all subscription tiers.

    This endpoint is PUBLIC (no authentication required) and designed for:
    - Marketing website pricing pages
    - Signup flow tier selection
    - Mobile app pricing display
    - Customer self-service portals

    Returns pricing in both kobo (Nigerian smallest currency unit) and Naira,
    along with capabilities, features list, and savings calculations.

    Args:
        currency: NGN (default) or USD; selects the monthly_price/annual_price fields
        db: Database session

    Returns:
        List of all subscription tiers with pricing and features
    """
    service = PlatformSubscriptionService(db)

    try:
        plans = service.get_pricing_plans(currency or "NGN")
        return plans
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get pricing plans: {str(e)}",
        ) from e


@router.get(
    "/my-subscription",
    response_model=MySubscriptionResponse,
    dependencies=[Depends(subscription_read_rate_limit)],
)
async def get_my_subscription(
    current_user: UserResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get current user's subscription details.

    Returns complete subscription information including:
    - Current tier and status
    - Billing cycle and dates (trial end, subscription start/end, next billing)
    - Capabilities (can upgrade, can cancel)
    - Days until expiry

    This endpoint is available to all authenticated users (not just tenant admins).

    Args:
        current_user: Current authenticated user
        db: Database session

    Returns:
        MySubscriptionResponse with subscription details

    Raises:
        HTTPException 404: Tenant not found
        HTTPException 500: Server error
    """
    # One of the dashboard's first calls after login: settle an ended trial onto Free before
    # reading, so the page never shows a lapsed trial (Free tier spec §3). Outside the try so a
    # missing Free plan row fails loudly instead of reading as "tenant not found".
    tenant = db.get(Tenant, current_user.tenant_id)
    if tenant is not None:
        settle_ended_trial(db, tenant)

    subscription_service = SubscriptionService(db)

    try:
        subscription_data = subscription_service.get_my_subscription(current_user.tenant_id)
        return MySubscriptionResponse(**subscription_data)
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


@router.post(
    "/cancel",
    response_model=SubscriptionCancelResponse,
    dependencies=[Depends(subscription_rate_limit)],
)
async def cancel_my_subscription(
    cancel_request: SubscriptionCancelRequest,
    current_user: UserResponse = Depends(get_current_tenant_admin),
    db: Session = Depends(get_db),
):
    """
    Cancel current user's subscription.

    Only TENANT_ADMIN users can cancel subscriptions.

    Cancellation options:
    - **Immediate**: Cancel right away (may be eligible for prorated refund)
    - **End of billing period**: Cancel at the end of current billing cycle (no refund)

    USD (Flutterwave) tenants: always end of billing period (``immediate`` is ignored, no
    refund). The provider subscription is cancelled so renewals stop; access continues to the
    period end. ``provider_cancel`` is ``"ok"`` or ``"not_found"`` (no provider subscription
    could be found: renewals may have to be stopped manually). Provider failure: 502
    ``provider_error``, nothing changed.

    After cancellation:
    - You'll have a 30-day grace period to reactivate before data deletion
    - Your data will be archived and accessible during grace period
    - After grace period, your data will be permanently deleted

    Cannot cancel:
    - Trial subscriptions (they expire automatically)
    - Already canceled subscriptions

    Args:
        cancel_request: Cancellation request with reason and immediate flag
        current_user: Current authenticated tenant admin
        db: Database session

    Returns:
        SubscriptionCancelResponse with cancellation details

    Raises:
        HTTPException 400: Cannot cancel trial or already canceled
        HTTPException 403: User is not tenant admin
        HTTPException 404: Tenant not found
        HTTPException 500: Server error
    """
    subscription_service = SubscriptionService(db)

    from app.db.models.tenant import Tenant

    tenant = db.query(Tenant).filter(Tenant.id == current_user.tenant_id).first()
    if tenant is not None and tenant.billing_provider == "flutterwave":
        # USD: always end of period (``immediate`` does not apply: there is no refund path).
        try:
            usd_data = await subscription_service.cancel_usd_subscription(
                tenant, cancel_request.reason, current_user.id, current_user.email
            )
            return SubscriptionCancelResponse(**usd_data)
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
        except ProviderError as e:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY, detail=_PROVIDER_ERROR
            ) from e
        except SubscriptionChangedError as e:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=_SUBSCRIPTION_CHANGED
            ) from e
        except Exception as e:
            logger.error("Error cancelling USD subscription: {}", type(e).__name__)
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to cancel subscription.",
            ) from e

    try:
        cancellation_data = subscription_service.cancel_subscription(
            tenant_id=current_user.tenant_id,
            reason=cancel_request.reason,
            immediate=cancel_request.immediate,
            user_id=current_user.id,
            user_email=current_user.email,
        )
        return SubscriptionCancelResponse(**cancellation_data)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to cancel subscription: {str(e)}",
        ) from e


@router.get(
    "/history",
    response_model=list[SubscriptionHistoryResponse],
    dependencies=[Depends(subscription_read_rate_limit)],
)
async def get_subscription_history(
    limit: int = 20,
    current_user: UserResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get subscription change history for current tenant.

    Returns a chronological list of all subscription changes including:
    - Upgrades/downgrades
    - Tier changes
    - Cancellations
    - Trial extensions (by platform admin)
    - Manual overrides (by platform admin)

    This endpoint is available to all authenticated users (not just tenant admins).

    Args:
        limit: Maximum number of history records (default 20, max 100)
        current_user: Current authenticated user
        db: Database session

    Returns:
        List of SubscriptionHistoryResponse records, most recent first

    Raises:
        HTTPException 400: Invalid limit parameter
        HTTPException 404: Tenant not found
        HTTPException 500: Server error
    """
    # Validate limit
    if limit < 1 or limit > 100:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Limit must be between 1 and 100",
        )

    subscription_service = SubscriptionService(db)

    try:
        history = subscription_service.get_subscription_history(
            tenant_id=current_user.tenant_id,
            limit=limit,
        )
        return [SubscriptionHistoryResponse.model_validate(h) for h in history]
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        ) from e
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get subscription history: {str(e)}",
        ) from e


@router.post(
    "/downgrade",
    response_model=SubscriptionDowngradeResponse,
    status_code=status.HTTP_200_OK,
    summary="Downgrade subscription to lower tier",
    description="Self-service downgrade with data validation. Validates tenant data fits within new tier limits before allowing downgrade.",
    dependencies=[Depends(subscription_rate_limit)],
)
async def downgrade_subscription(
    downgrade_request: SubscriptionDowngradeRequest,
    db: Session = Depends(get_db),
    current_user: UserResponse = Depends(get_current_tenant_admin),
):
    """
    Downgrade subscription to a lower tier.

    Validates that current tenant data (knowledge sources, storage, team members)
    fits within the new tier's limits before allowing the downgrade.

    **Immediate downgrade**: Takes effect immediately, new pricing on next billing cycle.

    **USD (Flutterwave) tenants**: end of period instead. Renewals stop now, the current tier
    stays until ``effective_at``, and ``checkout_required`` is true: the customer checks out on
    the smaller plan at that point.

    **No refund**: Current billing cycle is not refunded (you paid for the full period).

    **Paystack update**: Automatically updates your Paystack subscription to ensure
    correct pricing on next auto-renewal.

    Only TENANT_ADMIN users can downgrade subscriptions.

    Args:
        downgrade_request: Downgrade request with tier and optional reason
        db: Database session
        current_user: Current authenticated tenant admin

    Returns:
        SubscriptionDowngradeResponse with new tier, billing info, and warnings

    Raises:
        HTTPException 400: Invalid tier, not a downgrade, or data exceeds limits
        HTTPException 402: Current subscription not eligible for downgrade
        HTTPException 403: User is not tenant admin
        HTTPException 500: Internal error during downgrade
    """
    from loguru import logger

    subscription_service = SubscriptionService(db)

    try:
        # Check if tenant has active paid subscription
        from app.db.models.tenant import Tenant

        tenant = db.query(Tenant).filter(Tenant.id == current_user.tenant_id).first()
        if not tenant:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")

        if tenant.subscription_tier in NO_PAID_SUBSCRIPTION_TIERS:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=(
                    "Cannot downgrade from trial. Please upgrade first."
                    if tenant.subscription_tier == "trial"
                    else "You are on the Free plan, the lowest plan. Upgrade to change plans."
                ),
            )

        if tenant.subscription_status not in ["active"]:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=f"Subscription {tenant.subscription_status}. Cannot downgrade inactive subscriptions.",
            )

        # Perform downgrade
        result = await subscription_service.downgrade_subscription(
            tenant_id=current_user.tenant_id,
            new_tier=downgrade_request.tier,
            reason=downgrade_request.reason,
            user_id=current_user.id,
            user_email=current_user.email,
        )

        return SubscriptionDowngradeResponse(**result)

    except ValueError as e:
        # Handle validation errors
        error_detail: str | dict[str, Any] = str(e)
        if isinstance(e.args[0], dict):
            error_detail = e.args[0]

        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_detail) from e

    except ProviderError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_PROVIDER_ERROR) from e

    except SubscriptionChangedError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=_SUBSCRIPTION_CHANGED
        ) from e

    except HTTPException:
        raise  # the 402/404 guards above keep their own status (they used to surface as 500)

    except Exception as e:
        logger.error(f"Error downgrading subscription: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to downgrade subscription: {str(e)}",
        ) from e
