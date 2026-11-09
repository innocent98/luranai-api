"""Flutterwave implementation of BillingProvider (plain httpx, no SDK).

Amounts go to Flutterwave as decimal strings built from integer minor units and come back
through Decimal; no float math. Response bodies, headers and the secret key are never put
into exceptions or logs (only the HTTP status and endpoint path are).
"""

import asyncio
import hmac
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from loguru import logger
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.billing.money import Currency, plan_price_minor
from app.services.billing.providers.base import (
    BillingProvider,
    CheckoutSession,
    InvalidReferenceError,
    ProviderError,
    VerifiedCharge,
)
from app.services.plan_service import PlanService

_TIMEOUT = httpx.Timeout(connect=5, read=20, write=10, pool=5)
_ERROR_MESSAGE = "Payment provider error"
_MAX_PLAN_PAGES = 20
_MAX_SUBSCRIPTION_PAGES = 20
_DIGITS = re.compile(r"[0-9]{1,20}")
_RETRY_BACKOFF_SECONDS = 0.3
_INTERVALS = {"monthly": "monthly", "annual": "yearly", "yearly": "yearly"}


def _decimal_from_minor(minor: int) -> str:
    """15 USD cents-> "15.00"; built from integers only."""
    sign = "-" if minor < 0 else ""
    major, frac = divmod(abs(minor), 100)
    return f"{sign}{major}.{frac:02d}"


def _minor_from_amount(value: Any) -> int:
    """Convert a provider decimal amount to integral minor units, else ProviderError."""
    try:
        cents = Decimal(str(value)) * 100
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ProviderError(_ERROR_MESSAGE) from exc
    if not cents.is_finite() or cents != cents.to_integral_value() or cents < 0:
        raise ProviderError("Payment provider returned an invalid amount")
    return int(cents)


def _parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _card_country(card: Any) -> str | None:
    """ "NIGERIA NG" -> "NG": last token, upper-cased, when it is exactly two letters."""
    if not isinstance(card, dict):
        return None
    country = card.get("country")
    if not isinstance(country, str) or not country.split():
        return None
    token = country.split()[-1].upper()
    return token if len(token) == 2 and token.isascii() and token.isalpha() else None


class FlutterwaveProvider(BillingProvider):
    name = "flutterwave"

    def __init__(self, db: Session, transport: httpx.AsyncBaseTransport | None = None):
        self.db = db
        self._transport = transport

    # ---- HTTP plumbing -------------------------------------------------------------

    def _client(self) -> httpx.AsyncClient:
        key = settings.FLUTTERWAVE_SECRET_KEY
        if not key:
            raise ProviderError("checkout_unavailable")
        return httpx.AsyncClient(
            base_url=settings.FLUTTERWAVE_BASE_URL,
            transport=self._transport,
            timeout=_TIMEOUT,
            headers={"Authorization": f"Bearer {key}"},
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict | None = None,
        params: dict | None = None,
        retry: bool = False,
    ) -> dict:
        """Send one request (GETs may retry once on connect error / 5xx); return JSON dict."""
        attempts = 2 if retry else 1
        async with self._client() as client:
            for attempt in range(attempts):
                last = attempt == attempts - 1
                try:
                    resp = await client.request(method, path, json=json, params=params)
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    if last:
                        logger.warning("Flutterwave {} {} connection failed", method, path)
                        raise ProviderError(_ERROR_MESSAGE) from None
                    await asyncio.sleep(_RETRY_BACKOFF_SECONDS)
                    continue
                except httpx.HTTPError:
                    logger.warning("Flutterwave {} {} request failed", method, path)
                    raise ProviderError(_ERROR_MESSAGE) from None
                if resp.status_code >= 500 and not last:
                    await asyncio.sleep(_RETRY_BACKOFF_SECONDS)
                    continue
                if not 200 <= resp.status_code < 300:
                    logger.warning("Flutterwave {} {} -> HTTP {}", method, path, resp.status_code)
                    raise ProviderError(_ERROR_MESSAGE, status_code=resp.status_code)
                try:
                    body = resp.json()
                except ValueError:
                    raise ProviderError(_ERROR_MESSAGE, status_code=resp.status_code) from None
                if not isinstance(body, dict):
                    raise ProviderError(_ERROR_MESSAGE, status_code=resp.status_code)
                return body
        raise ProviderError(_ERROR_MESSAGE)  # pragma: no cover

    @staticmethod
    def _check_subscription_id(subscription_id: str) -> None:
        if not isinstance(subscription_id, str) or not _DIGITS.fullmatch(subscription_id):
            raise ProviderError("Invalid subscription id")

    # ---- Plans ---------------------------------------------------------------------

    def plan_id(self, tier: str, billing_cycle: str) -> str:
        value = getattr(settings, f"FLUTTERWAVE_PLAN_{tier.upper()}_{billing_cycle.upper()}", None)
        if not value:
            raise ProviderError("checkout_unavailable")
        return str(value)

    async def create_plan(
        self, name: str, amount_minor: int, interval: str, currency: Currency = "USD"
    ) -> str:
        if currency != "USD":
            raise ProviderError("Flutterwave plans support USD only")
        if amount_minor <= 0:
            raise ProviderError("Invalid plan amount")
        if interval not in _INTERVALS:
            raise ProviderError("Unsupported billing interval")
        body = await self._request(
            "POST",
            "/payment-plans",
            json={
                "amount": _decimal_from_minor(amount_minor),
                "name": name,
                "interval": _INTERVALS[interval],
                "currency": "USD",
            },
        )
        data = body.get("data")
        plan_id = data.get("id") if isinstance(data, dict) else None
        # The id goes into later request bodies and checkout calls: digits only, like every
        # other provider id (a malformed answer is a provider error, never stored).
        if isinstance(plan_id, bool) or not _DIGITS.fullmatch(str(plan_id)):
            raise ProviderError(_ERROR_MESSAGE)
        return str(plan_id)

    async def list_plans(self) -> list[dict]:
        plans: list[dict] = []
        for page in range(1, _MAX_PLAN_PAGES + 1):
            body = await self._request("GET", "/payment-plans", params={"page": page}, retry=True)
            data = body.get("data")
            if isinstance(data, list):
                plans.extend(p for p in data if isinstance(p, dict))
            meta = body.get("meta")
            page_info = meta.get("page_info") if isinstance(meta, dict) else None
            total = page_info.get("total_pages") if isinstance(page_info, dict) else None
            if not isinstance(total, int) or isinstance(total, bool):
                if isinstance(data, list) and data:
                    # Stopping here would hand back a possibly truncated list, and the
                    # plan-creation script would create duplicates of the plans it missed.
                    raise ProviderError("Payment plan list pagination is unreadable")
                break
            if page >= total:
                break
        else:
            # Never hand back a silently truncated list: callers that dedupe against it
            # (the plan-creation script) would create duplicates.
            raise ProviderError("Payment plan list exceeds the page cap")
        return plans

    # ---- BillingProvider -----------------------------------------------------------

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
        if currency != "USD":
            raise ProviderError("Flutterwave checkout supports USD only")
        if plan_id is not None:
            # An Enterprise offer's custom plan: the amount is the offer's, never a tier price.
            if not isinstance(plan_id, str) or not _DIGITS.fullmatch(plan_id):
                raise ProviderError("Invalid plan id")
            if amount_minor is None:
                raise ProviderError("Invalid checkout amount")
        else:
            plan_id = self.plan_id(tier, billing_cycle)
        if amount_minor is None:
            plan = PlanService(self.db).get_plan(tier)
            amount_minor = plan_price_minor(plan, "USD", billing_cycle)
        if amount_minor <= 0:
            raise ProviderError("Invalid checkout amount")
        body = await self._request(
            "POST",
            "/payments",
            json={
                "tx_ref": reference,
                "amount": _decimal_from_minor(amount_minor),
                "currency": "USD",
                "redirect_url": callback_url,
                "payment_plan": plan_id,
                "payment_options": "card",
                "customer": {"email": email},
                "meta": {"tenant_id": tenant_id, "tier": tier, "billing_cycle": billing_cycle},
                "customizations": {"title": "Luran"},
            },
        )
        link = (body.get("data") or {}).get("link")
        if not isinstance(link, str) or not link:
            raise ProviderError(_ERROR_MESSAGE)
        return CheckoutSession(
            provider=self.name,
            authorization_url=link,
            reference=reference,
            amount=amount_minor,
            currency="USD",
            access_code=None,
        )

    async def verify(self, transaction_ref: str) -> VerifiedCharge:
        """`transaction_ref` is Flutterwave's numeric transaction id."""
        if not isinstance(transaction_ref, str) or not _DIGITS.fullmatch(transaction_ref):
            raise InvalidReferenceError("Invalid transaction reference")
        body = await self._request("GET", f"/transactions/{transaction_ref}/verify", retry=True)
        data = body.get("data")
        if not isinstance(data, dict):
            raise ProviderError(_ERROR_MESSAGE)
        if data.get("id") is None or str(data["id"]) != transaction_ref:
            raise ProviderError("Payment provider returned a mismatched transaction")
        tx_ref = data.get("tx_ref")
        if not isinstance(tx_ref, str) or not tx_ref:
            raise ProviderError(_ERROR_MESSAGE)
        raw_status = str(data.get("status") or "").lower()
        status = {"successful": "success", "failed": "failed"}.get(raw_status, "pending")
        customer = data.get("customer") if isinstance(data.get("customer"), dict) else {}
        return VerifiedCharge(
            provider=self.name,
            transaction_id=transaction_ref,
            reference=tx_ref,
            status=status,
            amount=_minor_from_amount(data.get("amount")),
            currency=str(data.get("currency") or "").upper(),
            customer_email=customer.get("email"),
            card_country=_card_country(data.get("card")),
            paid_at=_parse_dt(data.get("created_at")),
            raw=data,
        )

    async def cancel(self, subscription_id: str, *, email_token: str | None = None) -> None:
        self._check_subscription_id(subscription_id)
        await self._request("PUT", f"/subscriptions/{subscription_id}/cancel")

    async def get_subscription(self, subscription_id: str) -> dict:
        """Flutterwave has no get-by-id; scan the subscription list for it."""
        self._check_subscription_id(subscription_id)
        for page in range(1, _MAX_SUBSCRIPTION_PAGES + 1):
            body = await self._request("GET", "/subscriptions", params={"page": page}, retry=True)
            data = body.get("data")
            if isinstance(data, list):
                for sub in data:
                    if isinstance(sub, dict) and str(sub.get("id")) == str(subscription_id):
                        return sub
            total = ((body.get("meta") or {}).get("page_info") or {}).get("total_pages")
            if not isinstance(total, int) or page >= total:
                break
        else:
            # Never a false "not found" for a subscription that may sit beyond the cap: the
            # callers (cancel confirmation, the webhook) must see a provider failure instead.
            raise ProviderError("Subscription list exceeds the page cap")
        raise ProviderError("Subscription not found", status_code=404)

    async def find_subscription_id(self, email: str, plan_id: str) -> str | None:
        body = await self._request(
            "GET", "/subscriptions", params={"email": email, "status": "active"}, retry=True
        )
        data = body.get("data")
        if not isinstance(data, list):
            return None
        matches = [s for s in data if isinstance(s, dict) and str(s.get("plan")) == str(plan_id)]
        if not matches:
            return None
        newest = max(
            matches,
            key=lambda s: _parse_dt(s.get("created_at")) or datetime.min.replace(tzinfo=UTC),
        )
        return str(newest["id"])

    def verify_webhook(self, body: bytes, headers: Mapping[str, str]) -> bool:
        expected = settings.FLUTTERWAVE_WEBHOOK_HASH
        if not expected:
            return False
        received = next((v for k, v in headers.items() if k.lower() == "verif-hash"), None)
        if not received:
            return False
        return hmac.compare_digest(received.encode(), expected.encode())
