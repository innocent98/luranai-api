"""Paystack implementation of BillingProvider; delegates to the existing PaystackService."""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from loguru import logger
from sqlalchemy.orm import Session

from app.services.billing.providers.base import (
    BillingProvider,
    CheckoutSession,
    ProviderError,
    VerifiedCharge,
)
from app.services.paystack_service import PaystackService


def _parse_paid_at(value: Any) -> datetime | None:
    """Parse Paystack's ISO-8601 timestamp (trailing "Z") to an aware datetime."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _translate(exc: HTTPException) -> ProviderError:
    """Generic, safe ProviderError; the raw detail (may embed provider text) is not kept."""
    logger.error("Paystack provider call failed with status {}", exc.status_code)
    return ProviderError("Payment provider error", status_code=exc.status_code)


class PaystackProvider(BillingProvider):
    name = "paystack"

    def __init__(self, db: Session):
        self.db = db
        self._service = PaystackService(db)

    async def initialize_subscription(
        self,
        *,
        tenant_id: str,
        email: str,
        tier: str,
        billing_cycle: str,
        currency: str,
        amount_minor: int | None,
        reference: str,
        callback_url: str,
    ) -> CheckoutSession:
        # `reference` is ignored: Paystack generates its own and we use the returned one.
        if currency != "NGN":
            raise ProviderError("Paystack checkout supports NGN only")
        if amount_minor is not None:
            raise ProviderError("Paystack checkout does not support a custom first charge")
        try:
            result = await self._service.initialize_subscription(
                email, tier, billing_cycle, tenant_id, callback_url
            )
        except HTTPException as exc:
            if exc.status_code >= 500:
                raise _translate(exc) from exc
            raise
        return CheckoutSession(
            provider=self.name,
            authorization_url=result["authorization_url"],
            reference=result["reference"],
            amount=result["amount"],
            currency=result.get("currency", "NGN"),
            access_code=result.get("access_code"),
        )

    async def verify(self, transaction_ref: str) -> VerifiedCharge:
        """Verify a transaction.

        card_country is read from ``authorization.country_code`` when present, but
        PaystackService.verify_transaction returns a trimmed dict without
        ``authorization``, so it is None here; the charge.success webhook path reads
        it from the webhook payload instead.
        """
        try:
            raw = await self._service.verify_transaction(transaction_ref)
        except HTTPException as exc:
            if exc.status_code >= 500:
                raise _translate(exc) from exc
            raise
        country = (raw.get("authorization") or {}).get("country_code")
        return VerifiedCharge(
            provider=self.name,
            transaction_id=str(raw["reference"]),
            reference=str(raw["reference"]),
            status=raw["status"],
            amount=raw["amount"],
            currency=raw["currency"],
            customer_email=raw.get("customer_email"),
            card_country=country.upper() if isinstance(country, str) and country else None,
            paid_at=_parse_paid_at(raw.get("paid_at")),
            raw=raw,
        )

    async def cancel(self, subscription_id: str, *, email_token: str | None = None) -> None:
        if not email_token:
            raise ProviderError("Paystack cancellation requires an email token")
        try:
            await self._service.cancel_subscription(subscription_id, email_token)
        except HTTPException as exc:
            if exc.status_code >= 500:
                raise _translate(exc) from exc
            raise

    async def get_subscription(self, subscription_id: str) -> dict:
        try:
            return await self._service.get_subscription(subscription_id)
        except HTTPException as exc:
            if exc.status_code >= 500:
                raise _translate(exc) from exc
            raise

    def verify_webhook(self, body: bytes, headers: Mapping[str, str]) -> bool:
        return self._service.verify_webhook_signature(body, headers.get("x-paystack-signature", ""))
