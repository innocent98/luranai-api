"""Buyer sign-in and account, public side: what the renderer calls for the secure address.

All under `/api/v1/public/sites/{host}`, with `X-Renderer-Key` and `X-Luran-Client-Ip`, secure hosts
only, errors in the public envelope, every answer `no-store`. **No route takes a token or an email
address in its path or query** (the access log records both): a link token and an address travel in
the JSON body, a session in `X-Luran-Session`.

* `POST account/link` `{email}`: always 202 `{"ok": true}` for a well-formed address.
* `POST account/link/peek` `{token}` -> `{email}`, changes nothing; `POST account/link/consume`
  `{token}` -> `{session, expires_at}`, once. 404 `link_invalid` for anything else.
* `GET account` -> `{account, orders}`; `PUT account` `{name, phone, addresses}` -> `{account}`;
  `POST account/sign-out` `{everywhere}` and `POST account/delete` `{}` -> 204. 401 `session_expired`.

Common errors: 400 `invalid_host`, 404 `site_not_found`, 404 `sign_in_unavailable` (switched off, or
not a shop; it never depends on the address), 415, 422 `invalid_json`, 429 `rate_limited`.
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.v1.endpoints.site_checkout import _json_object, _site_for_host
from app.api.v1.endpoints.site_public import (
    _NO_STORE,
    _client_ip,
    _read_body,
    _take,
    require_renderer_key,
)
from app.db.models.site import Site
from app.site_builder import buyer_keys, buyer_signin, collections
from app.site_builder.public_errors import PublicApiError
from app.utils.http_rate_limiter import site_account_ip_limiter, site_sign_in_ip_limiter

RETRY_AFTER_S = 60


class _NoStoreRoute(APIRoute):
    """`no-store` on every answer, refusals included."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                response = await original(request)
            except PublicApiError as exc:
                response = JSONResponse(
                    exc.body(), status_code=exc.status_code, headers=exc.headers
                )
            response.headers.update(_NO_STORE)
            return response

        return handler


router = APIRouter(route_class=_NoStoreRoute, dependencies=[Depends(require_renderer_key)])


def _open_site(db: Session, host: str) -> Site:
    """The site of a secure host that offers sign-in."""
    site, _ = _site_for_host(db, host, serving=False, public_host=False, secure_host=True)
    if not buyer_signin.sign_in_open(db, site):
        raise PublicApiError(404, "sign_in_unavailable", "Sign-in is not available on this site.")
    return site


def _limited() -> PublicApiError:
    return PublicApiError(
        429,
        "rate_limited",
        "Too many attempts. Wait a minute, then try again.",
        details={"retryAfterSeconds": RETRY_AFTER_S},
        headers={"Retry-After": str(RETRY_AFTER_S)},
    )


async def _json_body(request: Request) -> dict[str, Any]:
    if "application/json" not in (request.headers.get("content-type") or "").lower():
        raise PublicApiError(415, "unsupported_media_type", "Send application/json.")
    return _json_object(await _read_body(request))


def _invalid(fields: dict[str, str]) -> PublicApiError:
    return PublicApiError(
        422,
        "validation_failed",
        "Please check the highlighted fields.",
        details={"fields": fields},
    )


async def _gate(limiter, site: Site, ip_digest: str) -> None:
    """The cheap per-minute gate in front of the database. Fails open."""
    if not await _take(limiter, f"{site.id}:{ip_digest}"):
        raise _limited()


@router.post("/{host}/account/link", status_code=202)
async def ask_for_link(
    host: str,
    request: Request,
    db: Session = Depends(get_db),
    x_luran_client_ip: str | None = Header(default=None),
):
    raw = await _json_body(request)
    ip_digest = collections.ip_hash(_client_ip(x_luran_client_ip))
    site = await run_in_threadpool(_open_site, db, host)
    await _gate(site_sign_in_ip_limiter, site, ip_digest)
    sent = raw.get("email")
    email = buyer_keys.normalise_email(sent)
    if email is None:
        raise _invalid({"email": "invalid" if sent else "required"})
    await run_in_threadpool(buyer_signin.request_link, db, site, email, ip_digest)
    return JSONResponse({"ok": True}, status_code=202)


async def _open(db: Session, host: str, x_luran_client_ip: str | None) -> Site:
    """The site, for every call but the link request: gated per visitor too."""
    ip_digest = collections.ip_hash(_client_ip(x_luran_client_ip))
    site = await run_in_threadpool(_open_site, db, host)
    await _gate(site_account_ip_limiter, site, ip_digest)
    return site


@router.post("/{host}/account/link/peek")
async def peek_link(
    host: str,
    request: Request,
    db: Session = Depends(get_db),
    x_luran_client_ip: str | None = Header(default=None),
):
    raw = await _json_body(request)
    site = await _open(db, host, x_luran_client_ip)
    email = await run_in_threadpool(buyer_signin.peek, db, site, raw.get("token"))
    return JSONResponse({"email": email})


@router.post("/{host}/account/link/consume")
async def consume_link(
    host: str,
    request: Request,
    db: Session = Depends(get_db),
    x_luran_client_ip: str | None = Header(default=None),
    x_luran_session: str | None = Header(default=None),
):
    raw = await _json_body(request)
    site = await _open(db, host, x_luran_client_ip)
    session, expires_at = await run_in_threadpool(
        buyer_signin.consume, db, site, raw.get("token"), x_luran_session
    )
    return JSONResponse({"session": session, "expires_at": expires_at.isoformat()})


@router.get("/{host}/account")
async def get_account(
    host: str,
    db: Session = Depends(get_db),
    x_luran_client_ip: str | None = Header(default=None),
    x_luran_session: str | None = Header(default=None),
):
    site = await _open(db, host, x_luran_client_ip)
    return JSONResponse(
        await run_in_threadpool(buyer_signin.account_view, db, site, x_luran_session)
    )


@router.put("/{host}/account")
async def put_account(
    host: str,
    request: Request,
    db: Session = Depends(get_db),
    x_luran_client_ip: str | None = Header(default=None),
    x_luran_session: str | None = Header(default=None),
):
    raw = await _json_body(request)
    site = await _open(db, host, x_luran_client_ip)
    return JSONResponse(
        await run_in_threadpool(buyer_signin.save_profile, db, site, x_luran_session, raw)
    )


@router.post("/{host}/account/sign-out", status_code=204)
async def sign_out(
    host: str,
    request: Request,
    db: Session = Depends(get_db),
    x_luran_client_ip: str | None = Header(default=None),
    x_luran_session: str | None = Header(default=None),
):
    raw = await _json_body(request)
    site = await _open(db, host, x_luran_client_ip)
    everywhere = raw.get("everywhere", False)
    if not isinstance(everywhere, bool):
        raise _invalid({"everywhere": "invalid"})
    await run_in_threadpool(buyer_signin.sign_out, db, site, x_luran_session, everywhere=everywhere)
    return Response(status_code=204)


@router.post("/{host}/account/delete", status_code=204)
async def delete_account(
    host: str,
    request: Request,
    db: Session = Depends(get_db),
    x_luran_client_ip: str | None = Header(default=None),
    x_luran_session: str | None = Header(default=None),
):
    await _json_body(request)  # `{}`: a JSON body, like every other change
    site = await _open(db, host, x_luran_client_ip)
    await run_in_threadpool(buyer_signin.delete_account, db, site, x_luran_session)
    return Response(status_code=204)
