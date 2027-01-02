"""HTTP endpoint rate limiting using Redis."""

import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar

from fastapi import HTTPException, Request, status

from app.core.config import settings
from app.core.logger import log
from app.utils.kb_writer_errors import RATE_LIMITED, UNAVAILABLE, KbWriterError
from app.utils.rate_limiter import RedisRateLimiter

# Rate limiters for different endpoint types
# Staging and development need higher limits to accommodate E2E test runs.
_is_relaxed = settings.ENVIRONMENT in ("staging", "development")

# Regular user login - moderate protection
auth_rate_limiter = RedisRateLimiter(
    key_prefix="http_auth",
    max_calls=50 if _is_relaxed else 5,
    window_seconds=600,  # 5 per 10 minutes in prod (brute force protection)
)

# Platform admin login - stricter protection (more sensitive endpoint)
platform_admin_auth_rate_limiter = RedisRateLimiter(
    key_prefix="http_platform_admin_auth",
    max_calls=30 if _is_relaxed else 3,
    window_seconds=900,  # 3 per 15 minutes in prod (stricter for admin access)
)

# Marketer login / forgot-password / set-password: one shared per-IP budget across the three.
# Looser than the platform-admin login (3 per 15 min) because the budget is shared across the
# whole reset-then-login flow and marketers are not an admin surface; still brute-force bounded.
marketer_auth_rate_limiter = RedisRateLimiter(
    key_prefix="http_marketer_auth",
    max_calls=100 if _is_relaxed else 10,
    window_seconds=900,
)

# Marketer dashboard reads (keyed per marketer id, not IP; see endpoints/marketer.py). Generous
# for normal browsing, but bounds the cost of the referrals endpoint, which runs onboarding
# queries per in-trial row.
marketer_portal_rate_limiter = RedisRateLimiter(
    key_prefix="http_marketer_portal",
    max_calls=300 if _is_relaxed else 60,
    window_seconds=60,
)

chat_rate_limiter = RedisRateLimiter(
    key_prefix="http_chat",
    max_calls=20,
    window_seconds=60,
)

# Voice session-token minting — public, unauthenticated (like chat above),
# but a much lower ceiling than chat: each call that clears gating spends
# billable ElevenLabs quota, so the request *rate* needs its own throttle
# independent of the concurrency ceiling (which only caps how many can be
# simultaneously active, not how fast a single caller can churn through
# mint → fail → retry).
voice_rate_limiter = RedisRateLimiter(
    key_prefix="http_voice",
    max_calls=10,
    window_seconds=60,
)

# Voice custom-LLM turns — ElevenLabs calls this endpoint server-to-server
# for every tenant's every conversational turn, almost certainly from a
# small, shared pool of egress IPs. An IP- or user-keyed limit (like
# `voice_rate_limit` above) would throttle every unrelated tenant's call
# sharing that IP together. This is keyed by the already-resolved,
# unguessable voice token instead (see app/api/v1/endpoints/voice.py), so
# hitting the ceiling only throttles the one call spamming turns, not every
# voice caller on the platform.
voice_llm_turn_rate_limiter = RedisRateLimiter(
    key_prefix="http_voice_llm_turn",
    max_calls=30,
    window_seconds=60,
)

# Quote emailed to a visitor (sales agent): the address was typed into a public chat, so one
# conversation and one network each get a small daily budget. Keyed by conversation id / client IP
# (never by the address). The per-address and per-tenant caps live in the notification log.
quote_email_session_rate_limiter = RedisRateLimiter(
    key_prefix="http_quote_email_session",
    max_calls=settings.QUOTE_VISITOR_EMAIL_SESSION_CAP_24H,
    window_seconds=86400,
)
quote_email_ip_rate_limiter = RedisRateLimiter(
    key_prefix="http_quote_email_ip",
    max_calls=settings.QUOTE_VISITOR_EMAIL_IP_CAP_24H,
    window_seconds=86400,
)

upload_rate_limiter = RedisRateLimiter(
    key_prefix="http_upload",
    max_calls=10,
    window_seconds=3600,
)

# Offering photos: an owner fills a catalog item by item (dozens of photos in a sitting), so this
# is far looser than the public chat upload limiter above.
offering_upload_rate_limiter = RedisRateLimiter(
    key_prefix="http_offering_upload",
    max_calls=200,
    window_seconds=3600,
)

# ...and the same budget per tenant (keyed by the endpoint after sign-in), so a tenant cannot
# multiply it by changing address.
offering_tenant_upload_rate_limiter = RedisRateLimiter(
    key_prefix="http_offering_upload_tenant",
    max_calls=300,
    window_seconds=3600,
)

video_sign_rate_limiter = RedisRateLimiter(
    key_prefix="http_video", max_calls=5, window_seconds=3600
)
video_register_rate_limiter = RedisRateLimiter(
    key_prefix="http_video_register", max_calls=20, window_seconds=3600
)

# Public rating submit (N4): 20/hour/IP, own bucket so it never eats chat/upload quota.
rating_rate_limiter = RedisRateLimiter(key_prefix="http_rating", max_calls=20, window_seconds=3600)

# Public registration endpoints (IP-based, separate limits)
registration_rate_limiter = RedisRateLimiter(
    key_prefix="http_registration",
    max_calls=3,
    window_seconds=3600,  # 3 registrations per hour (prevent spam)
)

verification_rate_limiter = RedisRateLimiter(
    key_prefix="http_verification",
    max_calls=10,
    window_seconds=3600,  # 10 verifications per hour (user already registered)
)

resend_verification_rate_limiter = RedisRateLimiter(
    key_prefix="http_resend_verification",
    max_calls=5,
    window_seconds=3600,  # 5 resends per hour (allow retries, prevent spam)
)

# Public, unauthenticated account-deletion request (IP-based). Deliberately
# tight — this endpoint resolves an arbitrary email to an account/no-account
# outcome, so both abuse (spamming deletion emails at a victim) and
# enumeration-by-volume deserve a low ceiling, same posture as
# `resend_verification_rate_limiter`.
account_deletion_public_rate_limiter = RedisRateLimiter(
    key_prefix="http_account_deletion_public",
    max_calls=5,
    window_seconds=3600,  # 5 per hour
)

# Webhook endpoints (IP-based)
webhook_rate_limiter = RedisRateLimiter(
    key_prefix="http_webhook",
    max_calls=100,
    window_seconds=60,
)

# Payment operations (user-based)
payment_rate_limiter = RedisRateLimiter(
    key_prefix="http_payment",
    max_calls=5,
    window_seconds=300,  # 5 per 5 minutes
)

# Subscription operations (user-based)
subscription_rate_limiter = RedisRateLimiter(
    key_prefix="http_subscription",
    max_calls=10,
    window_seconds=60,
)

# Subscription reads (user-based, more permissive for dashboard navigation)
subscription_read_rate_limiter = RedisRateLimiter(
    key_prefix="http_subscription_read",
    max_calls=60,
    window_seconds=60,
)

# Platform admin operations (user-based)
platform_admin_rate_limiter = RedisRateLimiter(
    key_prefix="http_platform_admin",
    max_calls=60,
    window_seconds=60,
)

# Referral bank-account name lookups (keyed per platform admin id by the endpoint itself): each
# call is a Paystack API call that also reveals the holder name of any account number, so it gets
# its own tight budget on top of the general platform-admin one.
bank_resolve_rate_limiter = RedisRateLimiter(
    key_prefix="http_bank_resolve",
    max_calls=100 if _is_relaxed else 10,
    window_seconds=60,
)

# Platform analytics (user-based, more permissive)
platform_analytics_rate_limiter = RedisRateLimiter(
    key_prefix="http_platform_analytics",
    max_calls=100,
    window_seconds=60,
)

# Team management (user-based)
team_management_rate_limiter = RedisRateLimiter(
    key_prefix="http_team_mgmt",
    max_calls=20,
    window_seconds=60,
)

# WhatsApp: creating a connection triggers a pairing attempt (WhatsApp notifies the number's
# owner), so it is limited per tenant, and per target phone across ALL tenants, not just per IP.
whatsapp_create_rate_limiter = RedisRateLimiter(
    key_prefix="http_whatsapp_create",
    max_calls=10,
    window_seconds=600,
)
whatsapp_phone_rate_limiter = RedisRateLimiter(
    key_prefix="http_whatsapp_phone",
    max_calls=5,
    window_seconds=86400,
)
# New codes for one tenant's own connection to one number: keyed (tenant, number) so a tenant
# can never spend the cross-tenant per-number create budget above (victim lockout).
whatsapp_phone_pairing_rate_limiter = RedisRateLimiter(
    key_prefix="http_whatsapp_phone_pairing",
    max_calls=10,
    window_seconds=86400,
)
# ...but one number still has a hard ceiling of codes per day across ALL tenants.
whatsapp_phone_pairing_global_rate_limiter = RedisRateLimiter(
    key_prefix="http_whatsapp_phone_pairing_global",
    max_calls=20,
    window_seconds=86400,
)
whatsapp_pairing_conn_rate_limiter = RedisRateLimiter(
    key_prefix="http_whatsapp_pairing_conn",
    max_calls=5,
    window_seconds=600,
)

# WhatsApp pairing-code (re)generation: each code is a live pairing attempt on a real number
whatsapp_pairing_rate_limiter = RedisRateLimiter(
    key_prefix="http_whatsapp_pairing",
    max_calls=5,
    window_seconds=600,
)

# Customer Explore location writes (PUT /customer/explore/preferences): per customer, keyed on the
# JWT customer id. Deliberately NOT relaxed in staging/development (spec number, 10/min).
explore_location_rate_limiter = RedisRateLimiter(
    key_prefix="http_explore_location",
    max_calls=10,
    window_seconds=60,
)

# Customer Explore events batches (POST /customer/explore/events): per customer, keyed on the JWT
# customer id. Not relaxed in staging/development.
explore_events_rate_limiter = RedisRateLimiter(
    key_prefix="http_explore_events",
    max_calls=30,
    window_seconds=60,
)

# Customer Explore "Clear my activity" (DELETE /customer/explore/activity): per customer, keyed on
# the JWT customer id. Not relaxed in staging/development.
explore_activity_rate_limiter = RedisRateLimiter(
    key_prefix="http_explore_activity",
    max_calls=5,
    window_seconds=60,
)

# Customer Explore reactions (PUT and DELETE /customer/channels/{post_id}/reaction): one bucket
# for both verbs, per customer, keyed on the JWT customer id. Not relaxed in staging/development.
explore_reactions_rate_limiter = RedisRateLimiter(
    key_prefix="http_explore_reactions",
    max_calls=60,
    window_seconds=60,
)

# Public channel post permalink (GET /public/channels/{post_id}): no auth, so keyed on the
# client IP. Not relaxed in staging/development.
public_channel_rate_limiter = RedisRateLimiter(
    key_prefix="http_public_channel",
    max_calls=120,
    window_seconds=60,
)

# Knowledge Writer: every call costs model tokens, so a tenant gets a small per-minute budget,
# keyed by tenant id (never IP), shared by the turn and draft endpoints. Not relaxed in staging.
kb_writer_rate_limiter = RedisRateLimiter(
    key_prefix="http_kb_writer",
    max_calls=settings.KB_WRITER_MAX_CALLS_PER_MINUTE,
    window_seconds=60,
)

_last_rate_limiter_error_log_at = 0.0

# The caller's IP for code deep inside a request that has no `Request` (the chat handler's sales
# step). Set by `bind_client_ip`; stays None for channels with no IP (WhatsApp).
request_client_ip: ContextVar[str | None] = ContextVar("request_client_ip", default=None)


async def bind_client_ip(request: Request) -> None:
    """Dependency: remember the caller's IP for this request (same source as the IP limiters)."""
    request_client_ip.set(request.client.host if request.client else None)


async def check_rate_limit(
    request: Request,
    limiter: RedisRateLimiter,
    identifier_key: str = "ip",
) -> None:
    """Check rate limit for HTTP endpoint."""
    if identifier_key == "ip":
        identifier = request.client.host if request.client else "unknown"
    elif identifier_key == "user":
        user = getattr(request.state, "user", None)
        identifier = (
            str(user.id) if user else (request.client.host if request.client else "unknown")
        )
    else:
        identifier = request.client.host if request.client else "unknown"

    try:
        usage = await limiter.get_current_usage(identifier)

        if usage["calls"] >= limiter.max_calls:
            retry_after = limiter.window_seconds

            log.warning(
                f"Rate limit exceeded for {identifier}: " f"{usage['calls']}/{limiter.max_calls}"
            )

            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "error": "Rate limit exceeded",
                    "limit": limiter.max_calls,
                    "window_seconds": limiter.window_seconds,
                    "retry_after_seconds": retry_after,
                },
                headers={"Retry-After": str(retry_after)},
            )

        await limiter.acquire(identifier)

    except HTTPException:
        raise
    except Exception as e:
        global _last_rate_limiter_error_log_at
        now = time.time()
        cooldown = max(0, settings.RATE_LIMIT_ERROR_LOG_COOLDOWN_SECONDS)
        if now - _last_rate_limiter_error_log_at >= cooldown:
            log.error(f"Rate limiter error: {e}")
            _last_rate_limiter_error_log_at = now

        if settings.RATE_LIMIT_FAIL_OPEN:
            # Fail open by default for availability when Redis is unavailable.
            return

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Rate limiting temporarily unavailable",
        ) from e


def create_rate_limit_dependency(
    limiter: RedisRateLimiter, identifier_key: str = "ip"
) -> Callable[[Request], Awaitable[None]]:
    """Create FastAPI dependency for rate limiting."""

    async def rate_limit_dependency(request: Request) -> None:
        await check_rate_limit(request, limiter, identifier_key)

    return rate_limit_dependency


# Pre-configured dependencies
auth_rate_limit = create_rate_limit_dependency(auth_rate_limiter, "ip")
platform_admin_auth_rate_limit = create_rate_limit_dependency(
    platform_admin_auth_rate_limiter, "ip"
)
marketer_auth_rate_limit = create_rate_limit_dependency(marketer_auth_rate_limiter, "ip")
chat_rate_limit = create_rate_limit_dependency(chat_rate_limiter, "user")
voice_rate_limit = create_rate_limit_dependency(voice_rate_limiter, "user")
upload_rate_limit = create_rate_limit_dependency(upload_rate_limiter, "user")

# Public endpoints (each with separate rate limiter)
registration_rate_limit = create_rate_limit_dependency(registration_rate_limiter, "ip")
verification_rate_limit = create_rate_limit_dependency(verification_rate_limiter, "ip")
resend_verification_rate_limit = create_rate_limit_dependency(
    resend_verification_rate_limiter, "ip"
)
webhook_rate_limit = create_rate_limit_dependency(webhook_rate_limiter, "ip")
whatsapp_pairing_rate_limit = create_rate_limit_dependency(whatsapp_pairing_rate_limiter, "ip")
# Public (unauthenticated) chat image upload: key by IP, not user.
chat_upload_rate_limit = create_rate_limit_dependency(upload_rate_limiter, "ip")
# Public screen-recording endpoints (separate buckets so videos never consume image uploads).
offering_upload_rate_limit = create_rate_limit_dependency(offering_upload_rate_limiter, "ip")
chat_video_sign_rate_limit = create_rate_limit_dependency(video_sign_rate_limiter, "ip")
chat_video_register_rate_limit = create_rate_limit_dependency(video_register_rate_limiter, "ip")


async def rating_rate_limit(request: Request) -> None:
    """Public POST /reviews/session limiter; 429 uses the N4 object error shape."""
    try:
        await check_rate_limit(request, rating_rate_limiter, "ip")
    except HTTPException as exc:
        if exc.status_code != status.HTTP_429_TOO_MANY_REQUESTS:
            raise
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "rating_rate_limited",
                "message": "Too many ratings from this network. Try again later",
                "retry_after_seconds": rating_rate_limiter.window_seconds,
            },
            headers=exc.headers,
        ) from exc


# No `create_rate_limit_dependency` wrapper for account_deletion_public: the
# deletion-request endpoint is dual-mode (authed vs public) and must only
# rate-limit the public branch, so it calls `check_rate_limit` directly
# inside that branch instead of via a blanket `Depends`.

# Authenticated endpoints
payment_rate_limit = create_rate_limit_dependency(payment_rate_limiter, "user")
subscription_rate_limit = create_rate_limit_dependency(subscription_rate_limiter, "user")
subscription_read_rate_limit = create_rate_limit_dependency(subscription_read_rate_limiter, "user")
platform_admin_rate_limit = create_rate_limit_dependency(platform_admin_rate_limiter, "user")
platform_analytics_rate_limit = create_rate_limit_dependency(
    platform_analytics_rate_limiter, "user"
)
team_management_rate_limit = create_rate_limit_dependency(team_management_rate_limiter, "user")


# Site Builder: the address-availability probe, per user (it tells a caller which addresses exist).
site_slug_check_rate_limiter = RedisRateLimiter(
    key_prefix="http_site_slug_check",
    max_calls=300 if _is_relaxed else 30,
    window_seconds=60,
)


# Site Builder custom domains: adding a claim, re-checking one (a DNS lookup each), and the edge's
# TLS "ask" question (per caller address: the edge is one address, and a flood of unknown names at the
# edge becomes a flood of asks, so the cap is generous; the edge limits unknown-SNI handshakes itself).
site_domain_add_rate_limiter = RedisRateLimiter(
    key_prefix="http_site_domain_add",
    max_calls=1000 if _is_relaxed else settings.SITE_DOMAIN_ADD_PER_HOUR,
    window_seconds=3600,
)
site_domain_check_rate_limiter = RedisRateLimiter(
    key_prefix="http_site_domain_check",
    max_calls=1000 if _is_relaxed else settings.SITE_DOMAIN_CHECK_PER_HOUR,
    window_seconds=3600,
)
site_domain_ask_rate_limiter = RedisRateLimiter(
    key_prefix="http_site_domain_ask",
    max_calls=30000 if _is_relaxed else 3000,
    window_seconds=60,
)

# Site Builder: publishing re-validates the whole spec and (from B4) calls the renderer to revalidate
# its cache, so it is capped per user.
site_publish_rate_limiter = RedisRateLimiter(
    key_prefix="http_site_publish",
    max_calls=200 if _is_relaxed else 20,
    window_seconds=60,
)

# Site Builder editing: an AI edit spends model tokens, a direct edit writes a version.
site_edit_rate_limiter = RedisRateLimiter(
    key_prefix="http_site_edit",
    max_calls=200 if _is_relaxed else 20,
    window_seconds=60,
)
site_ops_rate_limiter = RedisRateLimiter(
    key_prefix="http_site_ops",
    max_calls=1200 if _is_relaxed else 120,
    window_seconds=60,
)


# Site Builder public API: the renderer's server calls, per renderer key (default 600 a minute, the
# renderer's published quota; `SITE_RENDERER_RATE_PER_MINUTE`).
site_public_rate_limiter = RedisRateLimiter(
    key_prefix="http_site_public",
    max_calls=max(1, settings.SITE_RENDERER_RATE_PER_MINUTE),
    window_seconds=60,
)

# Failed renderer-key attempts, per client address (counted only when the key is wrong or missing).
site_public_auth_fail_limiter = RedisRateLimiter(
    key_prefix="http_site_public_authfail",
    max_calls=20,
    window_seconds=60,
)

# Site Builder abuse gates. Publishing per tenant per day (settings.SITE_PUBLISH_PER_DAY), and the public
# "report this site" form per visitor address per hour and per site per day.
site_publish_day_limiter = RedisRateLimiter(
    key_prefix="http_site_publish_day",
    max_calls=settings.SITE_PUBLISH_PER_DAY,
    window_seconds=86400,
)
site_report_ip_limiter = RedisRateLimiter(
    key_prefix="http_site_report_ip",
    max_calls=settings.SITE_REPORT_IP_PER_HOUR,
    window_seconds=3600,
)
site_report_site_limiter = RedisRateLimiter(
    key_prefix="http_site_report_site",
    max_calls=settings.SITE_REPORT_PER_SITE_PER_DAY,
    window_seconds=86400,
)

# One overflow count per visitor per site per day (a visitor repeating a dropped report adds nothing).
site_report_overflow_seen_limiter = RedisRateLimiter(
    key_prefix="http_site_report_overflow_seen",
    max_calls=1,
    window_seconds=86400,
)

# One staff notice per site per day when its report allowance is used up.
site_report_capped_notice_limiter = RedisRateLimiter(
    key_prefix="http_site_report_capped_notice",
    max_calls=1,
    window_seconds=86400,
)

# Site Builder public form submits (per hashed visitor address per site, and per form).
site_form_ip_minute_limiter = RedisRateLimiter(
    key_prefix="http_site_form_ip_min",
    max_calls=max(1, settings.SITE_FORM_IP_PER_MINUTE),
    window_seconds=60,
)
site_form_ip_day_limiter = RedisRateLimiter(
    key_prefix="http_site_form_ip_day",
    max_calls=max(1, settings.SITE_FORM_IP_PER_DAY),
    window_seconds=86400,
)
site_form_collection_day_limiter = RedisRateLimiter(
    key_prefix="http_site_form_coll_day",
    max_calls=max(1, settings.SITE_FORM_COLLECTION_PER_DAY),
    window_seconds=86400,
)

# Site checkout: creating one calls Paystack with the tenant's key, so it is limited per visitor
# address per site and per site; the return page and the webhook have their own, wider limits.
site_payment_keys_limiter = RedisRateLimiter(
    key_prefix="http_site_payment_keys",
    max_calls=max(1, settings.SITE_PAYMENT_KEYS_PER_HOUR),
    window_seconds=3600,
)
site_checkout_ip_limiter = RedisRateLimiter(
    key_prefix="http_site_checkout_ip",
    max_calls=max(1, settings.SITE_CHECKOUT_IP_PER_MINUTE),
    window_seconds=60,
)
site_checkout_site_limiter = RedisRateLimiter(
    key_prefix="http_site_checkout_site",
    max_calls=max(1, settings.SITE_CHECKOUT_SITE_PER_MINUTE),
    window_seconds=60,
)
site_checkout_quote_ip_limiter = RedisRateLimiter(
    key_prefix="http_site_checkout_quote_ip",
    max_calls=max(1, settings.SITE_CHECKOUT_QUOTE_IP_PER_MINUTE),
    window_seconds=60,
)
site_checkout_quote_site_limiter = RedisRateLimiter(
    key_prefix="http_site_checkout_quote_site",
    max_calls=max(1, settings.SITE_CHECKOUT_QUOTE_SITE_PER_MINUTE),
    window_seconds=60,
)
site_checkout_return_ip_limiter = RedisRateLimiter(
    key_prefix="http_site_checkout_return_ip",
    max_calls=max(1, settings.SITE_CHECKOUT_RETURN_IP_PER_MINUTE),
    window_seconds=60,
)
site_checkout_webhook_ip_limiter = RedisRateLimiter(
    key_prefix="http_site_checkout_webhook_ip",
    max_calls=max(1, settings.SITE_CHECKOUT_WEBHOOK_IP_PER_MINUTE),
    window_seconds=60,
)
# Buyer sign-in, per visitor and site: the cheap gate in front of the limits counted in the database.
site_sign_in_ip_limiter = RedisRateLimiter(
    key_prefix="http_site_sign_in_ip", max_calls=20, window_seconds=60
)
site_account_ip_limiter = RedisRateLimiter(
    key_prefix="http_site_account_ip", max_calls=60, window_seconds=60
)

# One visitor's share of one form's daily allowance (a bounded fraction, so no single visitor key can
# use the whole day up for the business's real customers).
site_form_visitor_collection_day_limiter = RedisRateLimiter(
    key_prefix="http_site_form_visitor_coll_day",
    max_calls=max(
        1,
        max(1, settings.SITE_FORM_COLLECTION_PER_DAY)
        * min(100, max(1, settings.SITE_FORM_VISITOR_SHARE_PERCENT))
        // 100,
    ),
    window_seconds=86400,
)

# One "this form hit its daily limit" notice per form per day (so the owner's log is not flooded).
site_form_capped_notice_limiter = RedisRateLimiter(
    key_prefix="http_site_form_capped_notice",
    max_calls=1,
    window_seconds=86400,
)

# Site Builder preview tokens: a token is a credential to read a draft, so minting is capped per user.
site_preview_rate_limiter = RedisRateLimiter(
    key_prefix="http_site_preview",
    max_calls=300 if _is_relaxed else 30,
    window_seconds=60,
)


def _rate_limit_exceeded(limiter: RedisRateLimiter) -> HTTPException:
    """The 429 every identifier limiter returns (one builder so the shape cannot drift)."""
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail={
            "error": "Rate limit exceeded",
            "limit": limiter.max_calls,
            "window_seconds": limiter.window_seconds,
            "retry_after_seconds": limiter.window_seconds,
        },
        headers={"Retry-After": str(limiter.window_seconds)},
    )


def _limiter_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Rate limiting temporarily unavailable",
    )


async def enforce_identifier_limit(limiter: RedisRateLimiter, identifier: str) -> None:
    """Rate limit on an arbitrary key (tenant id, phone hash, ...) instead of the caller IP.

    Same contract as `check_rate_limit`: 429 when exceeded, fail-open on Redis errors unless
    RATE_LIMIT_FAIL_OPEN is off.
    """
    try:
        usage = await limiter.get_current_usage(identifier)
        if usage["calls"] >= limiter.max_calls:
            raise _rate_limit_exceeded(limiter)
        await limiter.acquire(identifier)
    except HTTPException:
        raise
    except Exception:
        if settings.RATE_LIMIT_FAIL_OPEN:
            return
        raise _limiter_unavailable() from None


async def enforce_identifier_limit_nonblocking(limiter: RedisRateLimiter, identifier: str) -> None:
    """Like `enforce_identifier_limit`, but atomic and never sleeping.

    `enforce_identifier_limit` checks usage and then calls the blocking `acquire`, so concurrent
    requests past the limit all pass the check and then sleep inside `acquire` (holding their DB
    connection) instead of getting a 429. This takes a slot with one atomic `try_acquire` and
    raises the same 429 the moment the window is full. Same fail-open rule on Redis errors.
    """
    try:
        if not await limiter.try_acquire(identifier):
            raise _rate_limit_exceeded(limiter)
    except HTTPException:
        raise
    except Exception:
        if settings.RATE_LIMIT_FAIL_OPEN:
            return
        raise _limiter_unavailable() from None


async def enforce_kb_writer_rate_limit(tenant_id: object) -> None:
    """Take one Knowledge Writer slot for this tenant.

    Raises the flat 429 `kb_writer_rate_limited` when the window is full and, when the limiter is
    fail-closed (RATE_LIMIT_FAIL_OPEN off) and Redis is down, the flat 502 `kb_writer_unavailable`.
    """
    try:
        await enforce_identifier_limit_nonblocking(kb_writer_rate_limiter, f"tenant:{tenant_id}")
    except HTTPException as exc:
        if exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
            raise KbWriterError(RATE_LIMITED, headers=exc.headers) from exc
        if exc.status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
            # Redis down with RATE_LIMIT_FAIL_OPEN off: keep the body flat `{code, message}`
            # instead of the generic `{detail}` 503, so the dashboard has one error shape to read.
            raise KbWriterError(UNAVAILABLE) from exc
        raise
