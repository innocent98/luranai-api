"""Flutterwave provider skeleton; the implementation lands in the next task."""

from collections.abc import Mapping

import httpx
from sqlalchemy.orm import Session

from app.services.billing.providers.base import BillingProvider, CheckoutSession, VerifiedCharge


class FlutterwaveProvider(BillingProvider):
    name = "flutterwave"

    def __init__(self, db: Session, transport: httpx.AsyncBaseTransport | None = None):
        self.db = db
        self.transport = transport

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
        raise NotImplementedError

    async def verify(self, transaction_ref: str) -> VerifiedCharge:
        raise NotImplementedError

    async def cancel(self, subscription_id: str, *, email_token: str | None = None) -> None:
        raise NotImplementedError

    async def get_subscription(self, subscription_id: str) -> dict:
        raise NotImplementedError

    def verify_webhook(self, body: bytes, headers: Mapping[str, str]) -> bool:
        raise NotImplementedError
