"""Paystack implementation of BillingProvider; delegates to the existing PaystackService."""

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
from fastapi import HTTPException
from loguru import logger
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.billing.money import Currency
from app.services.billing.providers.base import (
    BillingProvider,
    CheckoutSession,
    ProviderError,
    VerifiedCharge,
)
from app.services.paystack_service import PaystackService


_TIMEOUT = httpx.Timeout(connect=5, read=30, write=10, pool=5)
_ERROR_MESSAGE = "Payment provider error"
_PLAN_CODE = re.compile(r"[A-Za-z0-9_]{1,100}")
_INTERVALS = {"monthly": "monthly", "annual": "annually"}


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

    def __init__(self, db: Session, transport: httpx.AsyncBaseTransport | None = None):
        self.db = db
        self._service = PaystackService(db)
        self._transport = transport  # tests inject an httpx.MockTransport (plan / custom init)

    async def _post(self, path: str, payload: dict) -> dict:
        """POST to Paystack; return the JSON dict of a ``status: true`` answer.

        Every failure becomes a ``ProviderError`` with a generic message: the response body,
        headers and secret key are never put into an exception or a log line (HTTP status and
        path only).
        """
        try:
            async with httpx.AsyncClient(
                base_url=settings.PAYSTACK_BASE_URL,
                transport=self._transport,
                timeout=_TIMEOUT,
                headers={"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"},
            ) as client:
                resp = await client.post(path, json=payload)
        except httpx.HTTPError:
            logger.warning("Paystack POST {} request failed", path)
            raise ProviderError(_ERROR_MESSAGE) from None
        if not 200 <= resp.status_code < 300:
            logger.warning("Paystack POST {} -> HTTP {}", path, resp.status_code)
            raise ProviderError(_ERROR_MESSAGE, status_code=resp.status_code)
        try:
            body = resp.json()
        except ValueError:
            raise ProviderError(_ERROR_MESSAGE, status_code=resp.status_code) from None
        if not isinstance(body, dict) or body.get("status") is not True:
            raise ProviderError(_ERROR_MESSAGE, status_code=resp.status_code)
        return body

    async def create_plan(
        self, name: str, amount_minor: int, interval: str, currency: Currency
    ) -> str:
        """Create a recurring Paystack plan (NGN only) and return its plan code."""
        if currency != "NGN":
            raise ProviderError("Paystack plans support NGN only")
        if isinstance(amount_minor, bool) or not isinstance(amount_minor, int) or amount_minor <= 0:
            raise ProviderError("Invalid plan amount")
        if interval not in _INTERVALS:
            raise ProviderError("Unsupported billing interval")
        body = await self._post(
            "/plan",
            {
                "name": name,
                "amount": amount_minor,
                "interval": _INTERVALS[interval],
                "currency": "NGN",
            },
        )
        code = (
            (body.get("data") or {}).get("plan_code")
            if isinstance(body.get("data"), dict)
            else None
        )
        if not isinstance(code, str) or not _PLAN_CODE.fullmatch(code):
            raise ProviderError(_ERROR_MESSAGE)
        return code

    async def _initialize_with_plan(
        self,
        *,
        tenant_id: str,
        email: str,
        tier: str,
        billing_cycle: str,
        currency: str,
        amount_minor: int | None,
        callback_url: str,
        plan_id: str,
    ) -> CheckoutSession:
        """Direct ``/transaction/initialize`` charging one custom plan (an Enterprise offer)."""
        if currency != "NGN":
            raise ProviderError("Paystack checkout supports NGN only")
        if (
            amount_minor is None
            or isinstance(amount_minor, bool)
            or not isinstance(amount_minor, int)
            or amount_minor <= 0
        ):
            raise ProviderError("Invalid checkout amount")
        if not isinstance(plan_id, str) or not _PLAN_CODE.fullmatch(plan_id):
            raise ProviderError("Invalid plan id")
        reference = f"luran_ent_{tenant_id[:8]}_{uuid4().hex[:12]}"
        body = await self._post(
            "/transaction/initialize",
            {
                "email": email,
                "amount": amount_minor,
                "plan": plan_id,
                "reference": reference,
                "callback_url": callback_url,
                "metadata": {
                    "tenant_id": tenant_id,
                    "tier": tier,
                    "billing_cycle": billing_cycle,
                    "subscription_type": "recurring",
                },
            },
        )
        data = body.get("data")
        data = data if isinstance(data, dict) else {}
        url = data.get("authorization_url")
        if not isinstance(url, str) or not url or data.get("reference") != reference:
            raise ProviderError(_ERROR_MESSAGE)
        access_code = data.get("access_code")
        return CheckoutSession(
            provider=self.name,
            authorization_url=url,
            reference=reference,
            amount=amount_minor,
            currency="NGN",
            access_code=access_code if isinstance(access_code, str) else None,
        )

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
        plan_id: str | None = None,
    ) -> CheckoutSession:
        if plan_id is not None:
            # An Enterprise offer's custom plan: our own reference (`luran_ent_...`).
            return await self._initialize_with_plan(
                tenant_id=tenant_id,
                email=email,
                tier=tier,
                billing_cycle=billing_cycle,
                currency=currency,
                amount_minor=amount_minor,
                callback_url=callback_url,
                plan_id=plan_id,
            )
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
