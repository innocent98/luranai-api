"""The edge's TLS "ask" question: may we obtain a certificate for this host? (`/api/v1/internal/site-domains/ask`)

Caddy's `on_demand_tls { ask <url> }` (and an nginx/OpenResty equivalent) calls this before it asks a
certificate authority for a name it has never seen; without it anyone could point a domain at the edge
and make us issue certificates for it until the CA rate limit bites. `GET ?domain=<host>`:

* `200 {"allowed": true}` only for a custom domain that is proven, routed to us and whose site is
  not taken down (`domains.may_issue_certificate`). Anything else is `403 {"allowed": false}`: the
  answer never says WHY, so it cannot be used to probe who is a customer.
* Callers authenticate with a shared secret from `SITE_DOMAIN_ASK_KEYS` (up to two, each at least 32
  characters, so one can be rotated by overlap), as `Authorization: Bearer <key>`, as the password of
  `Authorization: Basic` (what a URL like `http://edge:<key>@api:8000/...` makes Go's HTTP client
  send, which is how Caddy can authenticate) or as `X-Edge-Key`. No key configured: 404 to everyone,
  as if the route did not exist. A wrong key is 401, and repeated failures from one address are 429.
* INTERNAL: the public edge must answer 404 for `/api/v1/internal/` (docs/sop/site-custom-domains-tls.md).
"""

from __future__ import annotations

import base64
import binascii
import hmac

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import settings
from app.site_builder import domains
from app.site_builder.public_errors import PublicApiError
from app.utils.http_rate_limiter import (
    enforce_identifier_limit_nonblocking,
    site_domain_ask_rate_limiter,
    site_public_auth_fail_limiter,
)

MIN_KEY_CHARS = 32
router = APIRouter()
_HEADERS = {"Cache-Control": "no-store"}


def _configured_keys() -> list[str]:
    keys = [k.strip() for k in (settings.SITE_DOMAIN_ASK_KEYS or "").split(",") if k.strip()][:2]
    return [k for k in keys if len(k) >= MIN_KEY_CHARS]


def _presented(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    scheme, _, value = auth.partition(" ")
    value = value.strip()
    if scheme.lower() == "bearer" and value:
        return value
    if scheme.lower() == "basic" and value:
        try:
            return base64.b64decode(value, validate=True).decode().partition(":")[2]
        except (binascii.Error, UnicodeDecodeError):
            return ""
    return request.headers.get("x-edge-key", "").strip()


def _key_matches(presented: str) -> bool:
    ok = False
    for key in _configured_keys():
        ok |= hmac.compare_digest(presented.encode(), key.encode())  # every key, no early exit
    return ok


async def require_edge_key(request: Request) -> None:
    if not _configured_keys():
        raise PublicApiError(404, "not_found", "Not found.")
    if _key_matches(_presented(request)):
        return
    ip = request.client.host if request.client else "unknown"
    try:
        allowed = await site_public_auth_fail_limiter.try_acquire(f"domain-ask:{ip}")
    except Exception:  # noqa: BLE001 - rate limiting is fail-open, like the other limiters
        allowed = True
    if not allowed:
        raise PublicApiError(
            429, "rate_limited", "Too many failed attempts.", headers={"Retry-After": "60"}
        )
    raise PublicApiError(401, "unauthorized", "Missing or invalid edge key.")


@router.get("/ask", dependencies=[Depends(require_edge_key)])
async def ask(
    request: Request,
    domain: str | None = Query(default=None, max_length=300),
    db: Session = Depends(get_db),
):
    ip = request.client.host if request.client else "unknown"
    try:
        await enforce_identifier_limit_nonblocking(site_domain_ask_rate_limiter, f"ip:{ip}")
    except HTTPException as exc:
        if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
            raise
        raise PublicApiError(
            429, "rate_limited", "Too many requests.", headers={"Retry-After": "60"}
        ) from exc
    allowed = await run_in_threadpool(domains.may_issue_certificate, db, domain)
    return JSONResponse({"allowed": allowed}, status_code=200 if allowed else 403, headers=_HEADERS)
