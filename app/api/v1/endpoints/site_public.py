"""Site Builder public API (`/api/v1/public/sites`): what the renderer reads.

Implements luran-sites `docs/public-api.md` sections 1 and 3 (the host lookup, a version for the
editor preview, a site's hosts). Callers are the renderer's SERVER only, authenticated with
`X-Renderer-Key`; errors use the public envelope `{"error": {"code", "message"}}`.

Deliberately NOT behind `SITE_BUILDER_ENABLED`: that switch stops people building and publishing.
Sites that are already live keep being served when it is off; a takedown is a suspension, which this
API honours (a suspended site's content is never sent).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
from datetime import UTC, datetime
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from loguru import logger
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import settings
from app.db.models.site import Site, SiteVersion
from app.db.models.site_collection import CollectionStatus, SiteCollection
from app.schemas.site_collection import PublicSubmit
from app.services.enhanced_audit_service import EnhancedAuditService
from app.site_builder import buyer_signin, collections, public
from app.site_builder.hosts import normalise_host, resolve_host, site_hosts
from app.site_builder.secure_hosts import resolve_secure_host
from app.site_builder.public_errors import (
    PublicApiError,
    site_not_found,
    unauthorized,
    version_not_found,
)
from app.utils.http_rate_limiter import (
    enforce_identifier_limit_nonblocking,
    site_form_capped_notice_limiter,
    site_form_collection_day_limiter,
    site_form_visitor_collection_day_limiter,
    site_form_ip_day_limiter,
    site_form_ip_minute_limiter,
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
_BOUND_HEADERS = {"Vary": "X-Renderer-Key, X-Renderer-Features"}


def _renderer_reads(x_renderer_features: str | None = Header(default=None)) -> dict[str, bool]:
    """`X-Renderer-Features: options, gallery`: what the renderer understands beyond the first
    contract (item options; every photo of an item), as `public.build` takes it. A renderer deployed
    before a feature does not name it and gets the shape it knows."""
    features = {f.strip() for f in (x_renderer_features or "").split(",")}
    return {"with_options": "options" in features, "with_gallery": "gallery" in features}


@router.get("/by-host")
def by_host(
    request: Request,
    host: str | None = Query(default=None, max_length=300),
    db: Session = Depends(get_db),
    reads: dict[str, bool] = Depends(_renderer_reads),
):
    """Resolve a host to the site it serves and what to show (state, spec, bound data)."""
    clean = normalise_host(host)
    if clean is None:
        raise PublicApiError(400, "invalid_host", "The host is missing or not a valid hostname.")
    site = resolve_host(db, clean)
    if site is None:
        raise site_not_found()
    try:
        payload = public.build(db, site, clean, **reads)
    except ValueError as exc:  # a stored spec that no longer validates: an incident, not a 500 page
        raise PublicApiError(500, "internal_error", "Something went wrong on our side.") from exc
    etag = payload["etag"]
    headers = {"ETag": etag, "Cache-Control": "no-cache", **_BOUND_HEADERS}
    if public.matches_etag(request.headers.get("if-none-match"), etag):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    return JSONResponse(payload, headers=headers)


def _sign_in(db: Session, site: Site) -> dict[str, bool]:
    offered = buyer_signin.sign_in_open(db, site)
    return {"enabled": offered, "required": offered and site.buyers_must_sign_in}


@router.get("/secure-host")
def secure_host(host: str | None = Query(default=None), db: Session = Depends(get_db)):
    """Which site a secure host belongs to, and whether it may sell right now. Never cached: a
    takedown must show at once.

    Anything that is not a secure host of a site is a 404 in the public error envelope, whatever is
    wrong with it (so no length limit on `host` here): the renderer reads any other answer as an
    outage."""
    clean = normalise_host(host)
    site = resolve_secure_host(db, clean) if clean else None
    if site is None:
        raise site_not_found()
    return JSONResponse(
        {
            "siteId": str(site.id),
            "publicHost": site_hosts(db, site)[1],
            "state": "published" if public.is_serving(db, site) else "offline",
            "signIn": _sign_in(db, site),
        },
        headers=_NO_STORE,
    )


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
def site_version(
    site_id: str,
    version_id: str,
    db: Session = Depends(get_db),
    reads: dict[str, bool] = Depends(_renderer_reads),
):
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
        payload = public.build(db, site, host, version=version, **reads)
    except ValueError as exc:
        raise PublicApiError(500, "internal_error", "Something went wrong on our side.") from exc
    return JSONResponse(payload, headers={"Cache-Control": "no-store", **_BOUND_HEADERS})


# --- form submissions (public-api.md section 4) --------------------------------------------------------

MAX_FORM_BODY = 16 * 1024
FORM_RETRY_AFTER_S = 300
_NO_STORE = {"Cache-Control": "no-store", **_JSON_HEADERS}


async def _read_body(request: Request) -> bytes:
    """The request body, refused as soon as it passes the limit (never buffered whole)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_FORM_BODY:
        raise PublicApiError(413, "payload_too_large", "The submission is too large.")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_FORM_BODY:
            raise PublicApiError(413, "payload_too_large", "The submission is too large.")
    return bytes(body)


def _validation(fields: dict[str, str]) -> PublicApiError:
    return PublicApiError(
        422,
        "validation_failed",
        "Please check the highlighted fields.",
        details={"fields": fields},
    )


def _parse_submit(body: bytes) -> PublicSubmit:
    try:
        raw = json.loads(body)
    except (
        ValueError,
        UnicodeDecodeError,
        RecursionError,
    ):  # 16 KiB of "[" is deep enough to blow the stack
        raise _validation({"body": "invalid_json"}) from None
    if not isinstance(raw, dict):
        raise _validation({"body": "invalid_json"})
    try:
        return PublicSubmit.model_validate(raw)
    except RecursionError:
        raise _validation({"body": "invalid_json"}) from None
    except ValidationError as exc:
        # Report the field's name and a code only: the submitted values are customer data.
        problems: dict[str, str] = {}
        for err in exc.errors():
            where = str(err["loc"][0]) if err["loc"] else "body"
            problems[where[:40]] = (
                "unknown_field" if err["type"] == "extra_forbidden" else "invalid"
            )
        raise _validation(problems) from None


def _client_ip(raw: str | None) -> str:
    try:
        return str(ipaddress.ip_address((raw or "").strip()))
    except ValueError:
        raise PublicApiError(
            400, "invalid_request", "X-Luran-Client-Ip must be the visitor's IP address."
        ) from None


def _live_collection(
    db: Session, site_id: str, key: str, host_header: str | None
) -> tuple[Site, SiteCollection]:
    """The site and form a submission is for, or 404 (the same answer whatever the reason: an
    unknown, unpublished, suspended or lapsed site, a host that is not the site's, a missing form).
    """
    site = _site(db, site_id)
    if site is None or not public.is_serving(db, site):
        raise site_not_found()
    host = normalise_host(host_header)
    if host is None:
        raise PublicApiError(400, "invalid_request", "X-Luran-Host must be the site's host.")
    if host not in site_hosts(db, site)[0]:
        raise site_not_found()
    collection = db.execute(
        select(SiteCollection).where(
            SiteCollection.site_id == site.id,
            SiteCollection.key == key,
            SiteCollection.status == CollectionStatus.ACTIVE,
        )
    ).scalar_one_or_none()
    if collection is None:
        raise PublicApiError(404, "collection_not_found", "That form does not exist on this site.")
    return site, collection


FORM_DOWN_RETRY_AFTER_S = 60


def _rate_limited(seconds: int) -> PublicApiError:
    return PublicApiError(
        429,
        "rate_limited",
        "Too many submissions. Try again in a few minutes.",
        details={"retryAfterSeconds": seconds},
        headers={"Retry-After": str(seconds)},
    )


def _rebind(limiter) -> None:
    """Drop the limiter's cached Redis client when it was made on an event loop that is gone."""
    loop = asyncio.get_running_loop()
    if getattr(limiter, "_bound_loop", loop) is not loop:
        limiter._redis = None
    limiter._bound_loop = loop


async def _take_form(collection_id) -> str:
    """ "ok", "over" (the form's daily limit is used up) or "down" (the limiter could not be asked).

    A failed call is retried once on a fresh connection (the limiter's cached client can be tied to
    a connection or event loop that is gone). If it still fails this fails CLOSED, unlike the
    visitor limiters: this one protects the owner's inbox from a flood, and a limiter outage must
    not switch the cap off."""
    _rebind(site_form_collection_day_limiter)
    for attempt in (1, 2):
        try:
            ok = await site_form_collection_day_limiter.try_acquire(str(collection_id))
            return "ok" if ok else "over"
        except Exception:  # noqa: BLE001
            site_form_collection_day_limiter._redis = None
            if attempt == 2:
                logger.warning("form limiter unavailable: refusing a submission to keep the cap")
    return "down"


def _note_capped(db: Session, site: Site, collection: SiteCollection) -> None:
    """Tell the owner (their audit log), once a day per form, that the daily limit was reached.
    Carries no visitor data: only the form's key and the limit."""
    try:
        if not anyio.from_thread.run(_notice_due, str(collection.id)):
            return
        EnhancedAuditService(db).log_action(
            action_type="site_form_capped",
            performed_by_type="system",
            performed_by_id=None,
            performed_by_name="Site Builder",
            target_type="site_collection",
            target_id=collection.id,
            description=f"The form '{collection.key}' reached its daily limit of submissions",
            severity="medium",
            metadata={
                "site_id": str(site.id),
                "collection_key": collection.key,
                "daily_limit": site_form_collection_day_limiter.max_calls,
            },
            tenant_id=site.tenant_id,
        )
    except Exception:  # noqa: BLE001 - a notice must never turn a clean 429 into a 500
        logger.exception("could not record the form-capped notice")


async def _notice_due(identifier: str) -> bool:
    _rebind(site_form_capped_notice_limiter)
    try:
        return await site_form_capped_notice_limiter.try_acquire(identifier)
    except Exception:  # noqa: BLE001
        return False


async def _take(limiter, identifier: str) -> bool:
    try:
        return await limiter.try_acquire(identifier)
    except Exception:  # noqa: BLE001 - rate limiting is fail-open, like the other limiters
        return True


def _looks_automatic(started_at: str | None, site, collection, now: datetime) -> bool:
    """True when the entry should be dropped silently (the same 202 as a real one, so a bot learns nothing).

    A validly signed `startedAt` is trusted: shown under 2 seconds ago is a bot. In `monitor` mode (the
    default, while the renderer that signs is rolling out) nothing else changes: a legacy ISO time stays
    advisory, and a value that LOOKS signed but fails (tampered, another form's, future, too old) is only
    logged, so a key mismatch between the two deployments shows up in the log and does not lose entries.
    In `enforce` mode only a valid, fresh, old-enough signed value counts as a person."""
    reason, _age = collections.started_at_verdict(
        started_at,
        site_id=str(site.id),
        form_key=collection.key,
        renderer_keys=_configured_keys(),
        now=now,
    )
    enforce = settings.SITE_FORM_STARTED_AT_MODE == "enforce"
    if reason in ("invalid", "future", "expired") or (reason == "unsigned" and enforce):
        # No visitor data: a site, a form and a reason. (`unsigned` is routine from an older renderer or a bot.)
        (logger.info if reason == "unsigned" else logger.warning)(
            "form startedAt {}: site={} form={} mode={}",
            reason,
            site.id,
            collection.key,
            settings.SITE_FORM_STARTED_AT_MODE,
        )
    if reason == "ok":
        return False
    if reason == "too_fast":
        return True
    if enforce:
        return True
    # monitor: signed-but-bad and unsigned values keep today's advisory rule on a readable ISO time
    return collections.too_fast(started_at, now)


@router.post("/{site_id}/collections/{key}/entries")
async def submit_entry(
    site_id: str,
    key: str,
    request: Request,
    db: Session = Depends(get_db),
    x_luran_client_ip: str | None = Header(default=None),
    x_luran_host: str | None = Header(default=None),
    idempotency_key: str | None = Header(default=None, max_length=120),
):
    """A visitor's form submission, relayed by the renderer. The only success is 202 with a fixed
    body: an accepted entry, a honeypot hit and a too-fast submit look identical."""
    if "application/json" not in (request.headers.get("content-type") or "").lower():
        raise PublicApiError(415, "unsupported_media_type", "Send application/json.")
    body = await _read_body(request)
    submit = _parse_submit(body)
    ip = _client_ip(x_luran_client_ip)
    site, collection = await run_in_threadpool(_live_collection, db, site_id, key, x_luran_host)

    ip_digest = collections.ip_hash(ip)
    visitor = f"{site.id}:{ip_digest}"  # hashed from the IPv4 address or the IPv6 /64
    if not (
        await _take(site_form_ip_minute_limiter, visitor)
        and await _take(site_form_ip_day_limiter, visitor)
    ):
        raise _rate_limited(FORM_RETRY_AFTER_S)

    received = {"status": "received", "message": collection.success_message}
    now = datetime.now(UTC)
    if submit.hp or _looks_automatic(submit.started_at, site, collection, now):
        return JSONResponse(received, status_code=202, headers=_NO_STORE)

    payload, errors = collections.validate_submission(collection.fields, submit.fields)
    if errors:
        raise _validation(errors)
    card_fields = collections.card_details_in(collection.fields, payload)
    if card_fields:
        # Names only: the values are never logged or stored.
        raise PublicApiError(
            422,
            "validation_failed",
            "Please do not enter card details here.",
            details={"fields": {name: "invalid" for name in card_fields}},
        )

    # One visitor may take only a share of the form's day (fail-open like the other visitor limiters):
    # checked BEFORE the shared allowance, so a rival over their share spends none of it.
    if not await _take(site_form_visitor_collection_day_limiter, f"{collection.id}:{ip_digest}"):
        raise _rate_limited(FORM_RETRY_AFTER_S)

    # The form's own daily limit is charged only now, for an entry that WILL be stored: a honeypot
    # hit, a too-fast or an invalid submission must not be able to use up the business's allowance
    # and lock real customers out. It fails closed (a limiter outage must not lift the cap).
    state = await _take_form(collection.id)
    if state != "ok":
        if state == "over":
            await run_in_threadpool(_note_capped, db, site, collection)
        raise _rate_limited(FORM_RETRY_AFTER_S if state == "over" else FORM_DOWN_RETRY_AFTER_S)

    def _store() -> None:
        page = (submit.page or "").strip()
        collections.CollectionService(db).submit_public(
            collection,
            payload,
            page=page if page.startswith("/") else None,
            ip_digest=ip_digest,
            idem=collections.idempotency_hash(
                collection.id, idempotency_key, ip_digest, submit.started_at, payload, now
            ),
            now=now,
        )

    try:
        await run_in_threadpool(_store)
    except collections.CollectionFull:
        raise _rate_limited(3600) from None
    return JSONResponse(received, status_code=202, headers=_NO_STORE)
