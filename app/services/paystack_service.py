"""Paystack payment integration service."""

import hashlib
import hmac
import json
import logging
import re
from typing import Any, cast
from uuid import uuid4

import httpx
from fastapi import HTTPException, status
from loguru import logger
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.plan_service import PlanService


# Paystack: lowercase letters, digits, "-" and "_"; at least 16 characters; we cap at 100.
_TRANSFER_REFERENCE_RE = re.compile(r"^[a-z0-9_-]{16,100}$")
_TRANSFER_TIMEOUT = httpx.Timeout(connect=5.0, read=30.0, write=10.0, pool=5.0)
# Bank list / account lookups sit behind a form the admin is waiting on, so they give up sooner.
_LOOKUP_TIMEOUT = httpx.Timeout(connect=4.0, read=8.0, write=5.0, pool=4.0)
_BANK_PAGE_SIZE = 100
_BANK_MAX_PAGES = 10

# httpx logs every request URL at INFO, and the account-resolve call carries the account number in
# its query string (Paystack offers no other way). Keep that logger quiet whatever the root level.
logging.getLogger("httpx").setLevel(logging.WARNING)


class PaystackTransferError(Exception):
    """A Paystack Transfers call did not give a usable answer.

    ``definitive`` is True only when Paystack answered with an HTTP 4xx, i.e. it refused the
    request, so a transfer was NOT created by it. Timeouts, connection errors, 5xx and unreadable
    2xx bodies are ambiguous (``definitive=False``): the request may or may not have been acted on,
    so the caller must not assume either way. The message never contains the request body, the
    account details or the Authorization header.
    """

    def __init__(self, message: str, *, definitive: bool, status_code: int | None = None):
        super().__init__(message)
        self.definitive = definitive
        self.status_code = status_code


class PaystackService:
    """Service for handling Paystack payment operations."""

    # Fallback Paystack plan codes for older environments.
    DEFAULT_PLAN_CODES = {
        "lite_monthly": "PLN_skd2aqpks7mdfcm",
        "lite_annual": "PLN_v8nn8nfmnqx5m1z",
        "professional_monthly": "PLN_o7773e3msry7irw",
        "professional_annual": "PLN_3n37oa3jgeu7rnf",
        "growth_monthly": "PLN_gh2uycf1yg8juwo",
        "growth_annual": "PLN_372yln228q6ngfs",
    }

    def __init__(self, db: Session, transport: httpx.BaseTransport | None = None):
        self.db = db
        # Only the sync Transfers client uses it (tests inject an httpx.MockTransport here).
        self._transport = transport
        self.plan_service = PlanService(db)
        self.base_url = settings.PAYSTACK_BASE_URL
        self.secret_key = settings.PAYSTACK_SECRET_KEY
        self.headers = {
            "Authorization": f"Bearer {self.secret_key}",
            "Content-Type": "application/json",
        }
        self.plan_codes = {
            "lite_monthly": settings.PAYSTACK_PLAN_LITE_MONTHLY
            or self.DEFAULT_PLAN_CODES["lite_monthly"],
            "lite_annual": settings.PAYSTACK_PLAN_LITE_ANNUAL
            or self.DEFAULT_PLAN_CODES["lite_annual"],
            "professional_monthly": settings.PAYSTACK_PLAN_PROFESSIONAL_MONTHLY
            or self.DEFAULT_PLAN_CODES["professional_monthly"],
            "professional_annual": settings.PAYSTACK_PLAN_PROFESSIONAL_ANNUAL
            or self.DEFAULT_PLAN_CODES["professional_annual"],
            "growth_monthly": settings.PAYSTACK_PLAN_GROWTH_MONTHLY
            or self.DEFAULT_PLAN_CODES["growth_monthly"],
            "growth_annual": settings.PAYSTACK_PLAN_GROWTH_ANNUAL
            or self.DEFAULT_PLAN_CODES["growth_annual"],
        }

    def get_amount(self, tier: str, billing_cycle: str) -> int:
        """
        Get subscription amount in kobo.

        Args:
            tier: Subscription tier (lite, professional, growth, enterprise)
            billing_cycle: Billing cycle (monthly, annual)

        Returns:
            Amount in kobo (₦1 = 100 kobo)

        Raises:
            ValueError: If invalid tier or billing cycle
        """
        if billing_cycle not in ["monthly", "annual"]:
            raise ValueError(f"Invalid billing cycle: {billing_cycle}")

        # Get price from database
        amount_kobo = self.plan_service.get_pricing(tier, billing_cycle)

        if amount_kobo == 0 and tier == "enterprise":
            raise ValueError("Enterprise pricing is custom. Please contact sales.")

        return amount_kobo

    def get_plan_code(self, tier: str, billing_cycle: str) -> str:
        """
        Get Paystack plan code for subscription.

        Args:
            tier: Subscription tier
            billing_cycle: Billing cycle

        Returns:
            Paystack plan code

        Raises:
            ValueError: If invalid tier or enterprise tier
        """
        if tier == "enterprise":
            raise ValueError("Enterprise subscriptions require custom pricing")

        plan_key = f"{tier}_{billing_cycle}"
        if plan_key not in self.plan_codes:
            raise ValueError(f"No plan code for {tier} {billing_cycle}")

        return self.plan_codes[plan_key]

    @staticmethod
    def _extract_response_json(response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
            return payload if isinstance(payload, dict) else {}
        except json.JSONDecodeError:
            return {}

    @staticmethod
    def _is_interval_match(plan_interval: str, billing_cycle: str) -> bool:
        normalized = plan_interval.strip().lower()
        expected = {
            "monthly": {"monthly", "month"},
            "annual": {"annual", "annually", "yearly", "year"},
        }
        return normalized in expected.get(billing_cycle, {billing_cycle})

    def _find_matching_plan_code(
        self,
        plans: list[dict[str, Any]],
        *,
        tier: str,
        billing_cycle: str,
        amount: int,
        preferred_code: str,
    ) -> str | None:
        for plan in plans:
            if str(plan.get("plan_code", "")).strip() == preferred_code:
                return preferred_code

        normalized_tier = tier.strip().lower()

        for plan in plans:
            plan_amount = plan.get("amount")
            plan_interval = str(plan.get("interval", ""))
            searchable_text = " ".join(
                str(plan.get(field, "")) for field in ("name", "description", "plan_code")
            ).lower()

            if plan_amount != amount:
                continue
            if not self._is_interval_match(plan_interval, billing_cycle):
                continue
            if normalized_tier not in searchable_text:
                continue

            candidate = str(plan.get("plan_code", "")).strip()
            if candidate:
                return candidate

        return None

    async def _list_plans(self) -> list[dict[str, Any]]:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.base_url}/plan",
                headers=self.headers,
                timeout=30.0,
            )
            response.raise_for_status()

        result = self._extract_response_json(response)
        plans = result.get("data", [])
        if not result.get("status") or not isinstance(plans, list):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Unable to validate subscription plans with the payment provider.",
            )

        return [plan for plan in plans if isinstance(plan, dict)]

    async def resolve_plan_code(self, tier: str, billing_cycle: str, amount: int) -> str:
        preferred_code = self.get_plan_code(tier, billing_cycle)

        try:
            plans = await self._list_plans()
            matched_code = self._find_matching_plan_code(
                plans,
                tier=tier,
                billing_cycle=billing_cycle,
                amount=amount,
                preferred_code=preferred_code,
            )
            if matched_code:
                if matched_code != preferred_code:
                    logger.warning(
                        "Configured Paystack plan code {} did not match an active plan; "
                        "falling back to discovered plan code {} for {}/{}",
                        preferred_code,
                        matched_code,
                        tier,
                        billing_cycle,
                    )
                return matched_code
        except HTTPException as exc:
            logger.warning(
                "Unable to list Paystack plans before initialization for {}/{}: {}",
                tier,
                billing_cycle,
                exc.detail,
            )
        except httpx.HTTPError as exc:
            logger.warning(
                "Unable to list Paystack plans before initialization for {}/{}: {}",
                tier,
                billing_cycle,
                exc,
            )

        return preferred_code

    def _build_gateway_error_message(self, response: httpx.Response) -> str:
        payload = self._extract_response_json(response)
        raw_message = str(payload.get("message", "")).strip().lower()
        error_code = str(payload.get("code", "")).strip().lower()

        if raw_message == "plan not found." or error_code == "not_found":
            return (
                "The selected subscription plan is temporarily unavailable. "
                "Please try again shortly or contact support."
            )

        return (
            "We could not start payment right now. "
            "Please try again shortly or contact support if the issue continues."
        )

    async def initialize_subscription(
        self,
        email: str,
        tier: str,
        billing_cycle: str,
        tenant_id: str,
        callback_url: str | None = None,
    ) -> dict:
        """
        Initialize a recurring Paystack subscription.

        This creates a subscription that will automatically charge the customer
        at the specified interval (monthly or annually).

        Args:
            email: Customer email
            tier: Subscription tier
            billing_cycle: Billing cycle
            tenant_id: Tenant UUID
            callback_url: URL to redirect after payment

        Returns:
            dict with authorization_url, access_code, reference

        Raises:
            HTTPException: If initialization fails
        """
        try:
            # Get amount for display purposes
            amount = self.get_amount(tier, billing_cycle)
            # Resolve a valid plan code for recurring subscription
            plan_code = await self.resolve_plan_code(tier, billing_cycle, amount)

            # Generate unique reference
            reference = f"luran_sub_{tenant_id[:8]}_{uuid4().hex[:8]}"

            # Prepare request data for subscription initialization
            # Note: When using a plan, amount is still required by Paystack
            data = {
                "email": email,
                "amount": amount,  # Required even with plan
                "plan": plan_code,
                "reference": reference,
                "callback_url": callback_url
                or f"{settings.FRONTEND_URL}/dashboard/settings/subscription/callback",
                "metadata": {
                    "tenant_id": tenant_id,
                    "tier": tier,
                    "billing_cycle": billing_cycle,
                    "subscription_type": "recurring",
                    "custom_fields": [
                        {
                            "display_name": "Subscription Tier",
                            "variable_name": "tier",
                            "value": tier,
                        },
                        {
                            "display_name": "Billing Cycle",
                            "variable_name": "billing_cycle",
                            "value": billing_cycle,
                        },
                    ],
                },
            }

            logger.info(
                f"Initializing Paystack subscription: {reference} for {email} (plan: {plan_code})"
            )

            # Make API request to transaction/initialize with plan parameter
            # Paystack creates subscription automatically when plan is provided
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{self.base_url}/transaction/initialize",
                    json=data,
                    headers=self.headers,
                    timeout=30.0,
                )

                response.raise_for_status()
                result: dict[str, Any] = response.json()

                if not result.get("status"):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=result.get("message", "Failed to initialize subscription"),
                    )

                payment_data = result["data"]
                logger.info(f"Subscription initialized: {reference}")

                return {
                    "authorization_url": payment_data["authorization_url"],
                    "access_code": payment_data["access_code"],
                    "reference": payment_data["reference"],
                    "amount": amount,
                    "currency": "NGN",
                    "plan_code": plan_code,
                }

        except httpx.HTTPStatusError as e:
            logger.error(
                f"Paystack API error during subscription initialization: {e.response.text}"
            )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=self._build_gateway_error_message(e.response),
            ) from e
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Failed to initialize subscription: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to initialize subscription.",
            ) from e

    async def verify_transaction(self, reference: str) -> dict:
        """
        Verify a Paystack transaction.

        Args:
            reference: Transaction reference

        Returns:
            dict with transaction details

        Raises:
            HTTPException: If verification fails
        """
        try:
            logger.info(f"Verifying transaction: {reference}")

            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self.base_url}/transaction/verify/{reference}",
                    headers=self.headers,
                    timeout=30.0,
                )

                response.raise_for_status()
                result: dict[str, Any] = response.json()

                if not result.get("status"):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=result.get("message", "Transaction verification failed"),
                    )

                data = result["data"]
                logger.info(f"Transaction verified: {reference} - Status: {data['status']}")

                return {
                    "status": data["status"],
                    "reference": data["reference"],
                    "amount": data["amount"],
                    "currency": data["currency"],
                    "paid_at": data.get("paid_at"),
                    "channel": data.get("channel"),
                    "customer_email": data.get("customer", {}).get("email"),
                    "metadata": data.get("metadata", {}),
                }

        except httpx.HTTPStatusError as e:
            logger.error(f"Paystack API error: {e.response.text}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Payment verification error: {e.response.text}",
            ) from e
        except Exception as e:
            logger.error(f"Failed to verify transaction: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to verify transaction: {str(e)}",
            ) from e

    async def create_subscription(
        self,
        customer_code: str,
        plan_code: str,
        authorization_code: str,
    ) -> dict:
        """
        Create a subscription on Paystack.

        Args:
            customer_code: Paystack customer code
            plan_code: Paystack plan code
            authorization_code: Paystack authorization code from successful transaction

        Returns:
            dict with subscription details

        Raises:
            HTTPException: If subscription creation fails
        """
        try:
            data = {
                "customer": customer_code,
                "plan": plan_code,
                "authorization": authorization_code,
            }

            logger.info(f"Creating Paystack subscription: {plan_code} for {customer_code}")

            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{self.base_url}/subscription",
                    json=data,
                    headers=self.headers,
                    timeout=30.0,
                )

                response.raise_for_status()
                result: dict[str, Any] = response.json()

                if not result.get("status"):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=result.get("message", "Failed to create subscription"),
                    )

                subscription_data = result["data"]
                logger.info(f"Subscription created: {subscription_data['subscription_code']}")

                return cast(dict[str, Any], subscription_data)

        except httpx.HTTPStatusError as e:
            logger.error(f"Paystack API error: {e.response.text}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Subscription creation error: {e.response.text}",
            ) from e
        except Exception as e:
            logger.error(f"Failed to create subscription: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to create subscription: {str(e)}",
            ) from e

    def verify_webhook_signature(self, payload: bytes, signature: str) -> bool:
        """
        Verify Paystack webhook signature.

        Paystack computes webhook signatures using HMAC SHA-512 with your
        secret key (the same key used for API calls).

        See: https://paystack.com/docs/payments/webhooks/#verify-webhook-signature

        Args:
            payload: Raw request body as bytes
            signature: X-Paystack-Signature header value

        Returns:
            True if signature is valid, False otherwise
        """
        # Paystack uses your secret key (not a separate webhook secret)
        secret_key = self.secret_key  # Already loaded from settings.PAYSTACK_SECRET_KEY

        # Compute HMAC SHA-512 hash using your Paystack secret key
        computed_signature = hmac.new(
            secret_key.encode("utf-8"),
            payload,
            hashlib.sha512,
        ).hexdigest()

        is_valid = hmac.compare_digest(computed_signature, signature)

        if not is_valid:
            logger.warning(
                f"Webhook signature mismatch. "
                f"Expected: {computed_signature[:20]}... "
                f"Received: {signature[:20]}..."
            )

        return is_valid

    async def get_subscription(self, subscription_code: str) -> dict:
        """
        Get subscription details from Paystack.

        Args:
            subscription_code: Paystack subscription code

        Returns:
            dict with subscription details

        Raises:
            HTTPException: If request fails
        """
        try:
            logger.info(f"Fetching subscription: {subscription_code}")

            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self.base_url}/subscription/{subscription_code}",
                    headers=self.headers,
                    timeout=30.0,
                )

                response.raise_for_status()
                result: dict[str, Any] = response.json()

                if not result.get("status"):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=result.get("message", "Failed to fetch subscription"),
                    )

                return cast(dict[str, Any], result["data"])

        except httpx.HTTPStatusError as e:
            logger.error(f"Paystack API error: {e.response.text}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to fetch subscription: {e.response.text}",
            ) from e
        except Exception as e:
            logger.error(f"Failed to fetch subscription: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to fetch subscription: {str(e)}",
            ) from e

    async def cancel_subscription(self, subscription_code: str, email_token: str) -> dict:
        """
        Cancel a subscription on Paystack.

        Args:
            subscription_code: Paystack subscription code
            email_token: Token from subscription email

        Returns:
            dict with cancellation details

        Raises:
            HTTPException: If cancellation fails
        """
        try:
            data = {"code": subscription_code, "token": email_token}

            logger.info(f"Cancelling subscription: {subscription_code}")

            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{self.base_url}/subscription/disable",
                    json=data,
                    headers=self.headers,
                    timeout=30.0,
                )

                response.raise_for_status()
                result: dict[str, Any] = response.json()

                if not result.get("status"):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=result.get("message", "Failed to cancel subscription"),
                    )

                logger.info(f"Subscription cancelled: {subscription_code}")
                # Paystack's documented disable answer carries no `data`.
                return cast(dict[str, Any], result.get("data") or {})

        except httpx.HTTPStatusError as e:
            logger.error(f"Paystack API error: {e.response.text}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Cancellation error: {e.response.text}",
            ) from e
        except Exception as e:
            logger.error(f"Failed to cancel subscription: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to cancel subscription: {str(e)}",
            ) from e

    # ------------------------------------------------------------------ Transfers (payouts)
    # Synchronous on purpose: the payout code runs in a plain worker/endpoint session, and it must
    # be able to commit a claim before the call and record the result after it.

    def _transfers_request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
        timeout: httpx.Timeout = _TRANSFER_TIMEOUT,
    ) -> tuple[int, dict[str, Any]]:
        """Send one Transfers API request; returns (http_status, parsed_json_object).

        Raises ``PaystackTransferError`` for transport failures and for any non-2xx answer other
        than 404 on a GET (the caller decides what a 404 means). Never logs headers or bodies.
        """
        try:
            with httpx.Client(timeout=timeout, transport=self._transport) as client:
                response = client.request(
                    method,
                    f"{self.base_url}{path}",
                    headers=self.headers,
                    json=json_body,
                    params=params,
                )
        except httpx.HTTPError as exc:
            # Timeout / connection reset: Paystack may or may not have processed the request.
            raise PaystackTransferError(
                f"Paystack request failed ({type(exc).__name__})", definitive=False
            ) from exc

        payload = self._extract_response_json(response)
        message = str(payload.get("message", ""))[:200]
        if response.status_code == 404 and method == "GET":
            return response.status_code, payload
        if 400 <= response.status_code < 500:
            raise PaystackTransferError(
                f"Paystack rejected the request ({response.status_code}): {message}",
                definitive=True,
                status_code=response.status_code,
            )
        if not 200 <= response.status_code < 300:
            raise PaystackTransferError(
                f"Paystack error ({response.status_code})",
                definitive=False,
                status_code=response.status_code,
            )
        return response.status_code, payload

    def create_transfer_recipient(
        self, *, name: str, account_number: str, bank_code: str, currency: str = "NGN"
    ) -> str:
        """Create a NUBAN transfer recipient and return its ``recipient_code``.

        ``POST /transferrecipient``. Paystack returns the existing recipient for a duplicate
        account, so a repeat call is harmless.
        """
        _, payload = self._transfers_request(
            "POST",
            "/transferrecipient",
            json_body={
                "type": "nuban",
                "name": name,
                "account_number": account_number,
                "bank_code": bank_code,
                "currency": currency,
            },
        )
        data = payload.get("data")
        code = data.get("recipient_code") if isinstance(data, dict) else None
        if not payload.get("status") or not isinstance(code, str) or not code:
            raise PaystackTransferError("Paystack returned no recipient code", definitive=False)
        return code

    def initiate_transfer(
        self,
        *,
        amount_kobo: int,
        recipient_code: str,
        reference: str,
        reason: str,
        currency: str = "NGN",
    ) -> dict[str, Any]:
        """Initiate a transfer from the Paystack balance. ``POST /transfer``.

        Returns ``{"status": <data.status>, "reference", "transfer_code", "message"}``; the status
        is one of Paystack's values (``success``, ``pending``, ``otp``, ``failed`` ...). Paystack
        transfers are asynchronous: ``pending`` is the normal answer and the final state arrives by
        webhook or ``verify_transfer``. Re-sending the same ``reference`` never creates a second
        transfer. See ``PaystackTransferError`` for how failures are classified.
        """
        if not _TRANSFER_REFERENCE_RE.fullmatch(reference):
            raise ValueError("Transfer reference must be 16-100 chars of [a-z0-9_-]")
        if amount_kobo <= 0:
            raise ValueError("Transfer amount must be positive")
        _, payload = self._transfers_request(
            "POST",
            "/transfer",
            json_body={
                "source": "balance",
                "amount": amount_kobo,
                "recipient": recipient_code,
                "reference": reference,
                "reason": reason,
                "currency": currency,
            },
        )
        data = payload.get("data")
        if not payload.get("status") or not isinstance(data, dict) or not data.get("status"):
            raise PaystackTransferError(
                "Paystack returned an unreadable transfer", definitive=False
            )
        return {
            "status": str(data["status"]).lower(),
            "reference": data.get("reference") or reference,
            "transfer_code": data.get("transfer_code"),
            "message": str(payload.get("message", ""))[:200],
        }

    def verify_transfer(self, reference: str) -> dict[str, Any]:
        """Look a transfer up by reference. ``GET /transfer/verify/:reference``.

        Returns ``{"status": "not_found"}`` ONLY for an HTTP 404 whose body is a Paystack error
        saying the transfer was not found; any other unexpected answer raises
        ``PaystackTransferError`` so an unreadable reply can never be mistaken for "no transfer
        exists" (which would let the caller send the money again).
        """
        status_code, payload = self._transfers_request("GET", f"/transfer/verify/{reference}")
        if status_code == 404:
            message = str(payload.get("message", "")).lower()
            if payload.get("status") is False and "not found" in message:
                return {"status": "not_found", "reference": reference}
            raise PaystackTransferError(
                "Paystack 404 that is not a 'transfer not found' answer",
                definitive=False,
                status_code=404,
            )
        data = payload.get("data")
        if not payload.get("status") or not isinstance(data, dict) or not data.get("status"):
            raise PaystackTransferError(
                "Paystack returned an unreadable transfer", definitive=False
            )
        amount = data.get("amount")
        return {
            "status": str(data["status"]).lower(),
            "reference": data.get("reference") or reference,
            "amount_kobo": (
                amount if isinstance(amount, int) and not isinstance(amount, bool) else None
            ),
            "message": str(payload.get("message", ""))[:200],
        }

    # ------------------------------------------------------------------ Banks (lookups)

    def list_banks(self, country: str = "nigeria") -> list[dict[str, Any]]:
        """Every bank Paystack returns for ``country``, following cursor pages. ``GET /bank``.

        Returns Paystack's raw bank objects (the caller filters and trims them). Raises
        ``PaystackTransferError`` on any failure; a half-fetched list is never returned.
        """
        collected: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(_BANK_MAX_PAGES):
            query = {
                "country": country,
                "perPage": str(_BANK_PAGE_SIZE),
                "use_cursor": "true",
            }
            if cursor:
                query["next"] = cursor
            _, payload = self._transfers_request(
                "GET", "/bank", params=query, timeout=_LOOKUP_TIMEOUT
            )
            data = payload.get("data")
            if not payload.get("status") or not isinstance(data, list):
                raise PaystackTransferError(
                    "Paystack returned an unreadable bank list", definitive=False
                )
            collected.extend(row for row in data if isinstance(row, dict))
            meta = payload.get("meta")
            cursor = meta.get("next") if isinstance(meta, dict) else None
            if not isinstance(cursor, str) or not cursor:
                return collected
        raise PaystackTransferError("Paystack bank list has too many pages", definitive=False)

    def resolve_account(self, *, account_number: str, bank_code: str) -> str:
        """The holder name Paystack has for a bank account. ``GET /bank/resolve``.

        Raises ``PaystackTransferError`` with ``status_code`` 400/404/422 when Paystack says the
        account does not resolve, and with another status / ``None`` for anything else. The
        account number only ever travels in the request; it is not logged or put in an error.
        """
        status_code, payload = self._transfers_request(
            "GET",
            "/bank/resolve",
            params={"account_number": account_number, "bank_code": bank_code},
            timeout=_LOOKUP_TIMEOUT,
        )
        if status_code == 404:
            raise PaystackTransferError(
                "Paystack could not find the account", definitive=True, status_code=404
            )
        data = payload.get("data")
        name = data.get("account_name") if isinstance(data, dict) else None
        if not payload.get("status") or not isinstance(name, str) or not name.strip():
            raise PaystackTransferError(
                "Paystack returned no account name", definitive=False, status_code=status_code
            )
        return name.strip()
