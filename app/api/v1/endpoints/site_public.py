"""Site Builder public API (`/api/v1/public/sites`): what the renderer reads.

Implements luran-sites `docs/public-api.md` sections 1 and 3 (the host lookup, a version for the
editor preview, a site's hosts). Callers are the renderer's SERVER only, authenticated with
`X-Renderer-Key`; errors use the public envelope `{"error": {"code", "message"}}`.

Deliberately NOT behind `SITE_BUILDER_ENABLED`: that switch stops people building and publishing.
Sites that are already live keep being served when it is off; a takedown is a suspension, which this
API honours (a suspended site's content is never sent).
"""

from __future__ import annotations

import hashlib
import hmac
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import settings
from app.db.models.site import Site, SiteVersion
from app.site_builder import public
from app.site_builder.hosts import normalise_host, resolve_host
from app.site_builder.public_errors import (
    PublicApiError,
    site_not_found,
    unauthorized,
    version_not_found,
)
from app.utils.http_rate_limiter import (
    enforce_identifier_limit_nonblocking,
    site_public_auth_fail_limiter,
    site_public_rate_limiter,
)

MIN_KEY_CHARS = 32


def _configured_keys() -> list[str]:
    """At most two keys (rotation by overlap), each at least 32 characters: a shorter one is
    ignored (the API then answers 401 to everyone rather than accept a guessable key)."""
    keys = [k.strip() for k in (settings.SITE_RENDERER_KEYS or "").split(",") if k.strip()][:2]
    return [k for k in keys if len(k) >= MIN_KEY_CHARS]


def _key_matches(presented: str) -> bool:
    ok = False
    for key in _configured_keys():
        # Always compare against every configured key: no early exit to time.
        ok |= hmac.compare_digest(presented.encode(), key.encode())
    return ok


async def _refuse(request: Request) -> None:
    """A wrong or missing key. Failed attempts are counted per client address; past the limit the
    answer is 429 instead of 401, so the key cannot be guessed at speed."""
    ip = request.client.host if request.client else "unknown"
    try:
        allowed = await site_public_auth_fail_limiter.try_acquire(f"ip:{ip}")
    except Exception:  # noqa: BLE001 - rate limiting is fail-open, like the other limiters
        allowed = True
    if not allowed:
        raise PublicApiError(
            429,
            "rate_limited",
            "Too many failed attempts.",
            headers={"Retry-After": str(site_public_auth_fail_limiter.window_seconds)},
        )
    raise unauthorized()


async def require_renderer_key(
    request: Request, x_renderer_key: str | None = Header(default=None)
) -> None:
    if not x_renderer_key or not _key_matches(x_renderer_key):
        await _refuse(request)
    ident = "key:" + hashlib.sha256(x_renderer_key.encode()).hexdigest()[:16]
    try:
        await enforce_identifier_limit_nonblocking(site_public_rate_limiter, ident)
    except HTTPException as exc:
        if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
            raise
        window = site_public_rate_limiter.window_seconds
        raise PublicApiError(
            429,
            "rate_limited",
            "Too many requests from this renderer key.",
            headers={"Retry-After": str(window)},
        ) from exc


router = APIRouter(dependencies=[Depends(require_renderer_key)])

_JSON_HEADERS = {"Vary": "X-Renderer-Key"}


@router.get("/by-host")
def by_host(
    request: Request,
    host: str | None = Query(default=None, max_length=300),
    db: Session = Depends(get_db),
):
    """Resolve a host to the site it serves and what to show (state, spec, bound data)."""
    clean = normalise_host(host)
    if clean is None:
        raise PublicApiError(400, "invalid_host", "The host is missing or not a valid hostname.")
    site = resolve_host(db, clean)
    if site is None:
        raise site_not_found()
    try:
        payload = public.build(db, site, clean)
    except ValueError as exc:  # a stored spec that no longer validates: an incident, not a 500 page
        raise PublicApiError(500, "internal_error", "Something went wrong on our side.") from exc
    etag = payload["etag"]
    headers = {"ETag": etag, "Cache-Control": "no-cache", **_JSON_HEADERS}
    if public.matches_etag(request.headers.get("if-none-match"), etag):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    return JSONResponse(payload, headers=headers)


def _site(db: Session, raw: str) -> Site | None:
    try:
        return db.get(Site, UUID(raw))
    except ValueError:
        return None


@router.get("/{site_id}/hosts")
def site_hosts_route(site_id: str, db: Session = Depends(get_db)):
    """Every host of a site, so the renderer can purge them all (public-api.md section 3)."""
    site = _site(db, site_id)
    if site is None:
        raise site_not_found()
    return JSONResponse(
        public.hosts_body(db, site), headers={"Cache-Control": "no-store", **_JSON_HEADERS}
    )


@router.get("/{site_id}/versions/{version_id}")
def site_version(site_id: str, version_id: str, db: Session = Depends(get_db)):
    """One version of a site for the editor's preview iframe (state `draft`). The renderer calls
    this only after verifying a signed preview token for exactly this site and version."""
    site = _site(db, site_id)
    try:
        version_uuid = UUID(version_id)
    except ValueError:
        raise version_not_found() from None
    if site is None:
        raise version_not_found()
    version = db.execute(
        select(SiteVersion).where(SiteVersion.id == version_uuid, SiteVersion.site_id == site.id)
    ).scalar_one_or_none()
    if version is None:
        raise version_not_found()
    from app.site_builder.hosts import subdomain_host

    host = subdomain_host(site.slug) or f"{site.slug}.invalid"
    try:
        payload = public.build(db, site, host, version=version)
    except ValueError as exc:
        raise PublicApiError(500, "internal_error", "Something went wrong on our side.") from exc
    return JSONResponse(payload, headers={"Cache-Control": "no-store", **_JSON_HEADERS})
