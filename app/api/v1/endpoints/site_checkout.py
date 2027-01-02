"""Site checkout, public side: what the renderer calls for a buyer, and Paystack's webhook.

* `POST /api/v1/public/sites/{host}/checkout`: price the cart on the server and start a Paystack
  payment with the TENANT's key. The tenant is derived from the host, never from the request, and the
  host must be a SECURE one (`secure_hosts`): a page that carries AI or owner code cannot take buyer
  details.
* `POST /api/v1/public/sites/{host}/checkout/quote`: the total for a cart, delivery choice and discount
  code, for the checkout page to show. Secure hosts only; stores nothing.
* A signed-in buyer's checkout carries `X-Luran-Session` (`site_accounts`): 401 `session_expired` for
  one that does not resolve, 401 `sign_in_required` for a guest where the site asks for sign-in.
* `GET /api/v1/public/sites/{host}/checkout/config`: `{enabled, currency, mode_ok, checkout_url,
  account_url}`, cacheable for a minute: whether the renderer should show a cart at all (no key material, not even
  the key's mode) and where its button goes.
* `GET /api/v1/public/sites/{host}/checkout/return?reference=`: the buyer's return page asks for the
  order's state; the server verifies with Paystack before answering (a reference of another site is a
  404, and no buyer field is returned). Either kind of host.
* `POST /api/v1/public/sites/{host}/orders/track` `{token}`: the order a private tracking link opens
  (`order_links`). Secure hosts only; nothing about the buyer is returned.
* `POST /api/v1/public/site-checkout/webhook`: Paystack's signed event. NEVER trusted by itself: a
  valid signature only makes us run the same server-side verify as the return page and the poller.

Renderer calls carry `X-Renderer-Key` (like every `/public/sites` route) and the visitor's address in
`X-Luran-Client-Ip`; errors use the public envelope `{"error": {"code", "message"}}`.
"""

from __future__ import annotations

import hashlib
import json
import re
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
from app.site_builder import buyer_signin, collections, order_links, orders, payments, public
from app.site_builder.hosts import normalise_host, resolve_host, site_hosts
from app.site_builder.public_errors import PublicApiError, site_not_found
from app.site_builder.secure_hosts import resolve_secure_host
from app.utils.http_rate_limiter import (
    site_checkout_ip_limiter,
    site_checkout_quote_ip_limiter,
    site_checkout_quote_site_limiter,
    site_checkout_return_ip_limiter,
    site_checkout_site_limiter,
    site_checkout_webhook_ip_limiter,
)

router = APIRouter(dependencies=[Depends(require_renderer_key)])
webhook_router = APIRouter()

CHECKOUT_RETRY_AFTER_S = 60


def _site_for_host(
    db: Session, raw_host: str, *, serving: bool, public_host: bool, secure_host: bool
) -> tuple[Site, str]:
    """The site this host belongs to (404 for anything else, whatever the reason). `public_host` and
    `secure_host` say which kinds of host the route answers on. `serving` also requires the site to
    be showing to visitors now: creating a checkout does, reading an order back does not (a buyer who
    already paid must still see their order if the site lapsed meanwhile)."""
    host = normalise_host(raw_host)
    if host is None:
        raise PublicApiError(400, "invalid_host", "The host is missing or not a valid hostname.")
    site = resolve_secure_host(db, host) if secure_host else None
    if site is None and public_host:
        site = resolve_host(db, host)
        if site is not None and host not in site_hosts(db, site)[0]:
            site = None
    if site is None:
        raise site_not_found()
    if serving and not public.is_serving(db, site):
        raise site_not_found()
    return site, host


def _checkout_limited() -> PublicApiError:
    return PublicApiError(
        429,
        "rate_limited",
        "Too many attempts. Wait a minute, then try again.",
        details={"retryAfterSeconds": CHECKOUT_RETRY_AFTER_S},
        headers={"Retry-After": str(CHECKOUT_RETRY_AFTER_S)},
    )


IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9_.:\-]{8,100}$")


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
    idempotency_key: str | None = Header(default=None),
    x_luran_session: str | None = Header(default=None),
):
    if "application/json" not in (request.headers.get("content-type") or "").lower():
        raise PublicApiError(415, "unsupported_media_type", "Send application/json.")
    body = await _read_body(request)
    raw = _json_object(body)
    ip = _client_ip(x_luran_client_ip)
    site, clean_host = await run_in_threadpool(
        _site_for_host, db, host, serving=True, public_host=False, secure_host=True
    )
    idempotency_hash = None
    if idempotency_key is not None:
        if not IDEMPOTENCY_KEY.match(idempotency_key.strip()):
            raise PublicApiError(
                422,
                "invalid_idempotency_key",
                "Idempotency-Key must be 8 to 100 letters, digits or - _ . : (a UUID works).",
            )
        idempotency_hash = hashlib.sha256(idempotency_key.strip().encode()).hexdigest()

    ip_digest = collections.ip_hash(ip)
    visitor = f"{site.id}:{ip_digest}"
    if not (
        await _take(site_checkout_ip_limiter, visitor)
        and await _take(site_checkout_site_limiter, str(site.id))
    ):
        raise _checkout_limited()

    # before any replay: a signed-out buyer gets no earlier answer back either
    account_email = await run_in_threadpool(buyer_signin.checkout_email, db, site, x_luran_session)
    result, replayed = await run_in_threadpool(
        orders.create_checkout,
        db,
        site,
        clean_host,
        raw,
        ip_digest,
        idempotency_hash,
        account_email,
    )
    headers = {**_NO_STORE, **({"Idempotent-Replayed": "true"} if replayed else {})}
    return JSONResponse(result, status_code=201, headers=headers)


@router.post("/{host}/checkout/quote")
async def quote_checkout(
    host: str,
    request: Request,
    db: Session = Depends(get_db),
    x_luran_client_ip: str | None = Header(default=None),
):
    """What this cart, delivery choice and code come to, as the server would charge it. Stores nothing
    and holds no code use. Secure hosts only, like the checkout it prices."""
    if "application/json" not in (request.headers.get("content-type") or "").lower():
        raise PublicApiError(415, "unsupported_media_type", "Send application/json.")
    raw = _json_object(await _read_body(request))
    ip = _client_ip(x_luran_client_ip)
    site, _ = await run_in_threadpool(
        _site_for_host, db, host, serving=True, public_host=False, secure_host=True
    )
    ip_digest = collections.ip_hash(ip)
    if not (
        await _take(site_checkout_quote_ip_limiter, f"{site.id}:{ip_digest}")
        and await _take(site_checkout_quote_site_limiter, str(site.id))
    ):
        raise _checkout_limited()
    result = await run_in_threadpool(orders.quote_checkout, db, site, raw, ip_digest)
    return JSONResponse(result, headers=_NO_STORE)


CONFIG_CACHE = {
    "Cache-Control": "public, max-age=60",
    **{k: v for k, v in _NO_STORE.items() if k != "Cache-Control"},
}


@router.get("/{host}/checkout/config")
async def checkout_config(
    host: str,
    db: Session = Depends(get_db),
    x_luran_client_ip: str | None = Header(default=None),
):
    """Should the renderer show a cart? Asked for a public host (404 for anything that is not showing
    to visitors). Answers only `{enabled, currency, mode_ok, checkout_url, account_url}`; nothing about
    the keys. `account_url` is null unless the site offers buyer sign-in.
    """
    ip = _client_ip(x_luran_client_ip)
    if not await _take(site_checkout_return_ip_limiter, collections.ip_hash(ip)):
        raise _checkout_limited()

    def _read() -> dict[str, Any]:
        site, _ = _site_for_host(db, host, serving=True, public_host=True, secure_host=False)
        return {
            **orders.checkout_config(db, site),
            "account_url": buyer_signin.account_url(db, site),
        }

    return JSONResponse(await run_in_threadpool(_read), headers=CONFIG_CACHE)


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
        site, _ = _site_for_host(db, host, serving=False, public_host=True, secure_host=True)
        order = orders.get_by_reference(db, reference)
        if order is None or order.site_id != site.id:  # another host's reference is just not found
            raise PublicApiError(404, "order_not_found", "No order with that reference.")
        return orders.buyer_view(orders.verify_for_buyer(db, order))

    return JSONResponse({"order": await run_in_threadpool(_read)}, headers=_NO_STORE)


@router.post("/{host}/orders/track")
async def track_order(
    host: str,
    request: Request,
    db: Session = Depends(get_db),
    x_luran_client_ip: str | None = Header(default=None),
):
    """The order a tracking link opens, on the SECURE host of its own site only, whether or not the
    shop is showing. The token is in the body so that no access log holds it."""
    if "application/json" not in (request.headers.get("content-type") or "").lower():
        raise PublicApiError(415, "unsupported_media_type", "Send application/json.")
    ip = _client_ip(x_luran_client_ip)
    if not await _take(site_checkout_return_ip_limiter, collections.ip_hash(ip)):
        raise _checkout_limited()
    token = _json_object(await _read_body(request)).get("token")

    def _read() -> dict[str, Any]:
        site, _ = _site_for_host(db, host, serving=False, public_host=False, secure_host=True)
        order = order_links.find(db, site.id, token)
        if order is None:
            raise PublicApiError(404, "order_not_found", "This link is no longer valid.")
        return orders.tracking_view(order)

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
