"""Site checkout, public side: what the renderer calls for a buyer, and Paystack's webhook.

* `POST /api/v1/public/sites/{host}/checkout`: price the cart on the server and start a Paystack
  payment with the TENANT's key. The tenant is derived from the host, never from the request.
* `GET /api/v1/public/sites/{host}/checkout/return?reference=`: the buyer's return page asks for the
  order's state; the server verifies with Paystack before answering (a reference of another host is a
  404, and nothing personal beyond the buyer's own name is returned).
* `POST /api/v1/public/site-checkout/webhook`: Paystack's signed event. NEVER trusted by itself: a
  valid signature only makes us run the same server-side verify as the return page and the poller.

Renderer calls carry `X-Renderer-Key` (like every `/public/sites` route) and the visitor's address in
`X-Luran-Client-Ip`; errors use the public envelope `{"error": {"code", "message"}}`.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.v1.endpoints.site_public import (
    _NO_STORE,
    _client_ip,
    _read_body,
    _take,
    require_renderer_key,
)
from app.db.models.site import Site
from app.db.models.site_commerce import SitePaymentSettings
from app.site_builder import collections, orders, payments, public
from app.site_builder.hosts import normalise_host, resolve_host, site_hosts
from app.site_builder.public_errors import PublicApiError, site_not_found
from app.utils.http_rate_limiter import (
    site_checkout_ip_limiter,
    site_checkout_return_ip_limiter,
    site_checkout_site_limiter,
    site_checkout_webhook_ip_limiter,
)

router = APIRouter(dependencies=[Depends(require_renderer_key)])
webhook_router = APIRouter()

CHECKOUT_RETRY_AFTER_S = 60


def _site_for_host(db: Session, raw_host: str, *, serving: bool) -> tuple[Site, str]:
    """The site this host belongs to (404 for anything else, whatever the reason). `serving` also
    requires it to be showing to visitors now: creating a checkout does, reading an order back does
    not (a buyer who already paid must still see their order if the site lapsed meanwhile)."""
    host = normalise_host(raw_host)
    if host is None:
        raise PublicApiError(400, "invalid_host", "The host is missing or not a valid hostname.")
    site = resolve_host(db, host)
    if site is None or host not in site_hosts(db, site)[0]:
        raise site_not_found()
    if serving and not public.is_serving(db, site):
        raise site_not_found()
    return site, host


def _checkout_limited() -> PublicApiError:
    return PublicApiError(
        429,
        "rate_limited",
        "Too many attempts. Try again in a minute.",
        details={"retryAfterSeconds": CHECKOUT_RETRY_AFTER_S},
        headers={"Retry-After": str(CHECKOUT_RETRY_AFTER_S)},
    )


def _json_object(body: bytes) -> dict[str, Any]:
    try:
        raw = json.loads(body)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise PublicApiError(422, "invalid_json", "The request body is not valid JSON.") from None
    if not isinstance(raw, dict):
        raise PublicApiError(422, "invalid_json", "The request body must be a JSON object.")
    return raw


@router.post("/{host}/checkout", status_code=201)
async def create_checkout(
    host: str,
    request: Request,
    db: Session = Depends(get_db),
    x_luran_client_ip: str | None = Header(default=None),
):
    if "application/json" not in (request.headers.get("content-type") or "").lower():
        raise PublicApiError(415, "unsupported_media_type", "Send application/json.")
    body = await _read_body(request)
    raw = _json_object(body)
    ip = _client_ip(x_luran_client_ip)
    site, clean_host = await run_in_threadpool(_site_for_host, db, host, serving=True)

    ip_digest = collections.ip_hash(ip)
    visitor = f"{site.id}:{ip_digest}"
    if not (
        await _take(site_checkout_ip_limiter, visitor)
        and await _take(site_checkout_site_limiter, str(site.id))
    ):
        raise _checkout_limited()

    result = await run_in_threadpool(orders.create_checkout, db, site, clean_host, raw, ip_digest)
    return JSONResponse(result, status_code=201, headers=_NO_STORE)


@router.get("/{host}/checkout/return")
async def checkout_return(
    host: str,
    reference: str = Query(default=""),
    db: Session = Depends(get_db),
    x_luran_client_ip: str | None = Header(default=None),
):
    ip = _client_ip(x_luran_client_ip)
    if not await _take(site_checkout_return_ip_limiter, collections.ip_hash(ip)):
        raise _checkout_limited()

    def _read() -> dict[str, Any]:
        site, _ = _site_for_host(db, host, serving=False)
        order = orders.get_by_reference(db, reference)
        if order is None or order.site_id != site.id:  # another host's reference is just not found
            raise PublicApiError(404, "order_not_found", "No order with that reference.")
        return orders.buyer_view(orders.verify_for_buyer(db, order))

    return JSONResponse({"order": await run_in_threadpool(_read)}, headers=_NO_STORE)


MAX_WEBHOOK_BODY = 128 * 1024  # Paystack's charge events carry a log and an authorization block


async def _read_webhook_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_WEBHOOK_BODY:
        raise PublicApiError(413, "payload_too_large", "The event is too large.")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_WEBHOOK_BODY:
            raise PublicApiError(413, "payload_too_large", "The event is too large.")
    return bytes(body)


@webhook_router.post("/webhook")
async def paystack_webhook(
    request: Request,
    db: Session = Depends(get_db),
    x_paystack_signature: str | None = Header(default=None),
):
    """Paystack's event, relayed straight to us (no renderer key: Paystack does not have one). The
    signature is HMAC-SHA512 of the raw body with the tenant's secret key, so which tenant it is for
    comes from the order its reference names. A valid event only triggers a verify; it never marks
    anything paid on its own. An unknown reference and a bad signature get the identical answer (200
    `ignored`), so the endpoint cannot be used to find out which references exist, and a Paystack account
    shared with other products does not see this URL fail for their events."""
    ip = request.client.host if request.client else "unknown"
    if not await _take(site_checkout_webhook_ip_limiter, ip):
        raise _checkout_limited()
    body = await _read_webhook_body(request)
    ignored = JSONResponse({"status": "ignored"}, headers=_NO_STORE)
    try:
        event = json.loads(body)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return ignored
    data = event.get("data") if isinstance(event, dict) else None
    reference = data.get("reference") if isinstance(data, dict) else None
    if not isinstance(reference, str):
        return ignored

    def _handle() -> JSONResponse:
        order = orders.get_by_reference(db, reference)
        keys = db.get(SitePaymentSettings, order.tenant_id) if order is not None else None
        if order is None or keys is None:
            return ignored
        if not payments.signature_valid(keys.secret_key, body, x_paystack_signature):
            return ignored  # the same answer as an unknown reference: nothing here confirms either
        if event.get("event") != "charge.success":
            return ignored
        orders.verify_order(db, order)
        return JSONResponse({"status": "ok"}, headers=_NO_STORE)

    return await run_in_threadpool(_handle)
