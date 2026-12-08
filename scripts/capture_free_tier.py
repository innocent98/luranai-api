"""Capture REAL responses for docs/fe-integration-guide-free-tier.md from a running local app.

Everything in the guide is copied from the files this writes to
docs/fe-integration-captures/free-tier/. Re-run it to re-derive any claim.

Prerequisites (local, throwaway infrastructure only; never point this at staging/prod):
  * Postgres migrated to head (fr10_free_tier inserts the Free plan row) and plans seeded
    (scripts/seed_data.py)
  * API on --base (default http://127.0.0.1:8597), env pointing at the same database and Redis

    poetry run python scripts/capture_free_tier.py --base http://127.0.0.1:8597

It registers throwaway tenants with @example.com addresses and activates them directly in the local
database. Trial end dates, statuses and paid tiers are set there too (no Paystack/Flutterwave call is
ever made). The trial -> Free move itself is NOT done by this script: it is done by the running app
on the first request after the trial end date that settles it (entitlements, my-subscription, any
subscription-checked staff request, a conversation), exactly as in production.

Written files replace: the Authorization header with `Bearer <jwt-placeholder>`, every tenant id
with `<tenant-X-id>`, and every registered email with `<admin-X>@example.com`.
"""

import argparse
import json
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "fe-integration-captures" / "free-tier"

PASSWORD = "Throwaway-Passw0rd!-local"  # local DB only; never written to a capture
OFFERING = {
    "kind": "product",
    "name": "Sourdough loaf",
    "price_mode": "fixed",
    "price": 3500,
    "availability": "in_stock",
}
_counter = {"n": 0}
_scrub: dict[str, str] = {}


def scrub(value):
    text = json.dumps(value, ensure_ascii=False)
    for secret, placeholder in _scrub.items():
        text = text.replace(secret, placeholder)
    return json.loads(text)


class Capturer:
    def __init__(self, api: str):
        self.api = api
        self.http = httpx.Client(timeout=60)

    def call(
        self,
        scenario: str,
        note: str,
        method: str,
        path: str,
        *,
        token: str | None = None,
        json_body=None,
        capture: bool = True,
    ) -> httpx.Response:
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        r = self.http.request(method, self.api + path, headers=headers, json=json_body)
        if capture:
            _counter["n"] += 1
            try:
                body = r.json()
            except ValueError:
                body = r.text
            record = scrub(
                {
                    "scenario": scenario,
                    "note": note,
                    "request": {
                        "method": method,
                        "path": path,
                        "headers": ({"Authorization": "Bearer <jwt-placeholder>"} if token else {}),
                        "body": json_body,
                    },
                    "response": {
                        "status": r.status_code,
                        "content_type": r.headers.get("content-type"),
                        "body": body,
                    },
                }
            )
            OUT.mkdir(parents=True, exist_ok=True)
            name = f"{_counter['n']:02d}-{scenario}.json"
            (OUT / name).write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
            print(f"  {name}: {method} {path.split('?')[0]} -> {r.status_code}")
        return r


def _session():
    from app.db.session import SessionLocal

    return SessionLocal()


def _tenant(db, tenant_id: str):
    from sqlalchemy import select

    from app.db.models.tenant import Tenant

    return db.execute(select(Tenant).where(Tenant.id == uuid.UUID(tenant_id))).scalar_one()


def db_activate(email: str) -> uuid.UUID:
    from sqlalchemy import select

    from app.core.security import get_password_hash
    from app.db.models.user import User

    db = _session()
    try:
        user = next(u for u in db.execute(select(User)).scalars() if u.email == email)
        user.is_active = True
        if hasattr(user, "is_verified"):
            user.is_verified = True
        user.hashed_password = get_password_hash(PASSWORD)
        db.commit()
        return user.tenant_id
    finally:
        db.close()


def db_end_trial(tenant_id: str, *, status: str = "trialing") -> None:
    """Put the trial end date in the past. `status` stays `trialing` (the normal case: nothing has
    touched the tenant since its trial ended) or is set to the legacy stored `trial_expired`."""
    db = _session()
    try:
        tenant = _tenant(db, tenant_id)
        tenant.trial_ends_at = datetime.now(UTC) - timedelta(days=1)
        tenant.subscription_status = status
        db.commit()
    finally:
        db.close()


def db_set_tier(tenant_id: str, tier: str, status: str = "active") -> None:
    """Move a tenant to a paid tier the way a confirmed payment does (same sync code path)."""
    from app.services.subscription_service import SubscriptionService

    db = _session()
    try:
        tenant = _tenant(db, tenant_id)
        SubscriptionService(db)._update_capabilities_for_tier(tenant.id, tier)
        tenant.subscription_tier = tier
        tenant.subscription_status = status
        tenant.billing_cycle = "monthly"
        db.commit()
    finally:
        db.close()


def db_set_status(tenant_id: str, status: str) -> None:
    db = _session()
    try:
        _tenant(db, tenant_id).subscription_status = status
        db.commit()
    finally:
        db.close()


def db_override_cap(tenant_id: str, cap: int) -> None:
    """What a platform admin capability edit does: set the value and record the override."""
    from sqlalchemy import select

    from app.db.models.tenant import TenantCapabilities

    db = _session()
    try:
        caps = db.execute(
            select(TenantCapabilities).where(TenantCapabilities.tenant_id == uuid.UUID(tenant_id))
        ).scalar_one()
        caps.max_conversations_per_month = cap
        caps.override_flags = {**(caps.override_flags or {}), "max_conversations_per_month": True}
        db.commit()
    finally:
        db.close()


def db_seed_conversations(tenant_id: str, n: int) -> None:
    """`n` counted conversations this month: one ConversationSession row each, which is exactly
    what the counter counts (same as tests/api/test_free_tier_behaviour.py)."""
    from app.db.models.conversation import ConversationSession

    db = _session()
    try:
        db.add_all(
            ConversationSession(
                tenant_id=uuid.UUID(tenant_id), user_identifier=f"seed-{uuid.uuid4().hex[:10]}"
            )
            for _ in range(n)
        )
        db.commit()
    finally:
        db.close()


def db_state(tenant_id: str) -> dict:
    """Stored tier/status/caps, written next to the HTTP captures as evidence of the DB move."""
    from sqlalchemy import select

    from app.db.models.subscription import SubscriptionHistory
    from app.db.models.tenant import TenantCapabilities

    db = _session()
    try:
        tenant = _tenant(db, tenant_id)
        caps = db.execute(
            select(TenantCapabilities).where(TenantCapabilities.tenant_id == tenant.id)
        ).scalar_one()
        history = (
            db.execute(
                select(SubscriptionHistory.action).where(SubscriptionHistory.tenant_id == tenant.id)
            )
            .scalars()
            .all()
        )
        return {
            "subscription_tier": tenant.subscription_tier,
            "subscription_status": tenant.subscription_status,
            "trial_ends_at_is_set": tenant.trial_ends_at is not None,
            "subscription_ends_at": tenant.subscription_ends_at,
            "max_conversations_per_month": caps.max_conversations_per_month,
            "can_use_ai_chat_automation": caps.can_use_ai_chat_automation,
            "can_use_sales_close": caps.can_use_sales_close,
            "can_use_whatsapp": caps.can_use_whatsapp,
            "max_kb_writer_turns_per_month": caps.max_kb_writer_turns_per_month,
            "subscription_history_actions": list(history),
        }
    finally:
        db.close()


def write_db_state(scenario: str, note: str, tenant_id: str) -> None:
    _counter["n"] += 1
    name = f"{_counter['n']:02d}-{scenario}.json"
    record = scrub({"scenario": scenario, "note": note, "db_state": db_state(tenant_id)})
    (OUT / name).write_text(json.dumps(record, indent=2, ensure_ascii=False, default=str) + "\n")
    print(f"  {name}: (database state)")


def clear_local_rate_limits() -> None:
    """Local throwaway Redis only: registration is capped at 3/hour per IP."""
    import redis

    from app.core.config import settings

    client = redis.Redis.from_url(settings.REDIS_URL)
    for key in client.scan_iter(match="http_*", count=500):
        client.delete(key)
    client.close()


def register(cap: Capturer, label: str):
    clear_local_rate_limits()
    email = f"free-{label.lower()}-{uuid.uuid4().hex[:6]}@example.com"
    r = cap.call(
        "register",
        "setup",
        "POST",
        "/auth/register-company",
        json_body={
            "company_name": f"Demo Bakery {label} {uuid.uuid4().hex[:6]}",
            "admin_full_name": "Demo Owner",
            "admin_email": email,
        },
        capture=False,
    )
    assert r.status_code == 201, r.text
    tenant_id = str(db_activate(email))
    _scrub[tenant_id] = f"<tenant-{label}-id>"
    _scrub[email] = f"<admin-{label}>@example.com"
    return tenant_id, email


def login(cap: Capturer, email: str) -> str:
    clear_local_rate_limits()
    r = cap.call(
        "login",
        "setup",
        "POST",
        "/auth/login",
        json_body={"email": email, "password": PASSWORD},
        capture=False,
    )
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8597")
    args = ap.parse_args()
    cap = Capturer(args.base + "/api/v1")
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.json"):
        old.unlink()

    print("== public plans")
    cap.call(
        "public-plans-ngn",
        "Public pricing (no auth). Free is the first row; its feature strings are generated.",
        "GET",
        "/subscription/plans",
    )
    cap.call(
        "public-plans-usd",
        "Same endpoint with ?currency=USD.",
        "GET",
        "/subscription/plans?currency=USD",
    )

    print("== tenant A: running trial, then the trial ends, then the app moves it to Free")
    a_id, a_email = register(cap, "A")
    a = login(cap, a_email)
    cap.call(
        "entitlements-trial-running",
        "Brand-new tenant: Trial, status trialing (for comparison).",
        "GET",
        "/tenant/entitlements",
        token=a,
    )
    db_end_trial(a_id)
    write_db_state(
        "db-before-trial-ended-still-trialing",
        "Trial end date is now in the past; nothing has touched the tenant yet.",
        a_id,
    )
    cap.call(
        "entitlements-first-call-after-trial-end-free",
        "FIRST request after the trial ended (status still trialing): entitlements settles the "
        "ended trial itself, so the dashboard's first call already reads Free / active.",
        "GET",
        "/tenant/entitlements",
        token=a,
    )
    write_db_state(
        "db-after-moved-to-free",
        "AFTER that one entitlements read: tier free, status active, subscription_ends_at cleared, "
        "trial_ends_at kept, caps synced to the Free plan, one trial_to_free history row.",
        a_id,
    )
    cap.call(
        "my-subscription-free",
        "AFTER: my-subscription on Free (tenant A, already moved).",
        "GET",
        "/subscription/my-subscription",
        token=a,
    )
    cap.call(
        "subscription-history-free",
        "History shows the system move.",
        "GET",
        "/subscription/history",
        token=a,
    )
    cap.call(
        "sales-config-free-enable-booking-403",
        "Gated save on Free (sales_close): flat 403.",
        "PATCH",
        "/sales/config",
        token=a,
        json_body={"meeting_booking_enabled": True},
    )
    cap.call(
        "sales-config-free-enable-slack-403",
        "Gated save on Free (crm_notifications): flat 403.",
        "PATCH",
        "/sales/config",
        token=a,
        json_body={"slack_webhook_url": "https://hooks.slack.com/services/T000/B000/placeholder"},
    )
    cap.call(
        "sales-config-free-ungated-save-200",
        "Ungated fields still save on Free.",
        "PATCH",
        "/sales/config",
        token=a,
        json_body={"notification_email": "sales@example.com"},
    )
    cap.call(
        "cancel-free-400",
        "A Free tenant has no paid subscription to cancel.",
        "POST",
        "/subscription/cancel",
        token=a,
        json_body={"reason": "testing", "immediate": True},
    )
    cap.call(
        "cancel-free-end-of-period-400",
        "Same, end-of-period variant.",
        "POST",
        "/subscription/cancel",
        token=a,
        json_body={"immediate": False},
    )
    cap.call(
        "downgrade-from-free-402",
        "Free is the lowest plan: downgrade is refused with 402.",
        "POST",
        "/subscription/downgrade",
        token=a,
        json_body={"tier": "lite"},
    )

    # Checkout: only the branches that stop BEFORE any provider call are captured. The NGN
    # (Paystack) leg would reach the real provider, so it is never called here.
    cap.call(
        "checkout-initialize-tier-free-400",
        "Free cannot be bought: rejected by the tier check, before any provider is chosen.",
        "POST",
        "/subscription/upgrade/initialize",
        token=a,
        json_body={"tier": "free", "billing_cycle": "monthly", "checkout_country": "US"},
    )
    cap.call(
        "checkout-initialize-free-to-lite-usd-503",
        "Free -> Lite with a US buyer: Free is not soft-locked to a currency (no active paid "
        "subscription), so the country decides USD. No USD provider is configured locally, so "
        "the request stops with 503 before any provider call. Not the success path.",
        "POST",
        "/subscription/upgrade/initialize",
        token=a,
        json_body={"tier": "lite", "billing_cycle": "monthly", "checkout_country": "US"},
    )

    print("== tenant A: conversation cap at 50 on Free")
    db_seed_conversations(a_id, 50)
    cap.call(
        "chat-message-free-at-cap-402",
        "50 conversations already counted this month; a NEW visitor's first message is refused.",
        "POST",
        "/chat/message",
        json_body={
            "message": "Hello, are you open today?",
            "tenant_id": a_id,
            "user_identifier": "visitor-new-at-cap",
        },
    )
    cap.call(
        "chat-create-session-free-at-cap-402",
        "Same cap on POST /chat/sessions.",
        "POST",
        "/chat/sessions",
        json_body={"tenant_id": a_id, "user_identifier": "visitor-new-at-cap-2"},
    )

    print("== tenant F: trial ends; my-subscription is the FIRST call")
    f_id, f_email = register(cap, "F")
    f = login(cap, f_email)
    db_end_trial(f_id)
    cap.call(
        "my-subscription-first-call-after-trial-end-free",
        "FIRST request after the trial ended (status still trialing): my-subscription settles the "
        "ended trial itself and reads Free / active (no is_trial, no negative countdown).",
        "GET",
        "/subscription/my-subscription",
        token=f,
    )
    write_db_state(
        "db-after-my-subscription-moved-to-free",
        "AFTER that one my-subscription read: the same move as tenant A.",
        f_id,
    )

    print("== tenant B: stored trial_expired self-heals to Free")
    b_id, b_email = register(cap, "B")
    b = login(cap, b_email)
    db_end_trial(b_id, status="trial_expired")
    cap.call(
        "offerings-create-not-yet-moved-403",
        "FIRST request is POST /offerings, which has no subscription dependency and does not "
        "settle: a legacy stored trial_expired account is still read as lapsed and hits the "
        "offerings gate, whose min_tier is the floor (free).",
        "POST",
        "/offerings",
        token=b,
        json_body=OFFERING,
    )
    cap.call(
        "entitlements-stored-trial-expired-free",
        "Next request is entitlements: it settles the stored trial_expired and reads Free / active.",
        "GET",
        "/tenant/entitlements",
        token=b,
    )
    cap.call(
        "offerings-create-free-201",
        "AFTER: the same create succeeds on Free (limit 10).",
        "POST",
        "/offerings",
        token=b,
        json_body=OFFERING,
    )

    print("== tenant G: stored trial_expired; my-subscription is the FIRST call")
    g_id, g_email = register(cap, "G")
    g = login(cap, g_email)
    db_end_trial(g_id, status="trial_expired")
    cap.call(
        "my-subscription-first-call-stored-trial-expired-free",
        "FIRST request on a legacy stored trial_expired: my-subscription settles it to Free.",
        "GET",
        "/subscription/my-subscription",
        token=g,
    )

    print("== tenant H: trial ends; a staff endpoint is the FIRST call (path unchanged)")
    h_id, h_email = register(cap, "H")
    h = login(cap, h_email)
    db_end_trial(h_id)
    cap.call(
        "staff-endpoint-first-call-after-trial-end-200",
        "FIRST request after the trial ended goes through verify_subscription_active: 200 (was "
        "402 trial_expired before the Free tier). The tenant is moved inside this request; "
        "turns_limit is Free's.",
        "GET",
        "/knowledge/writer/usage",
        token=h,
    )

    print("== tenant C: running trial cannot downgrade (status code fix)")
    c_id, c_email = register(cap, "C")
    c = login(cap, c_email)
    cap.call(
        "downgrade-from-trial-402",
        "Trial tenant: 402 (this used to surface as 500).",
        "POST",
        "/subscription/downgrade",
        token=c,
        json_body={"tier": "lite"},
    )

    print("== tenant D: paid Lite tenant")
    d_id, d_email = register(cap, "D")
    db_set_tier(d_id, "lite")
    d = login(cap, d_email)
    cap.call(
        "my-subscription-lite",
        "Paid Lite tenant, for comparison with Free.",
        "GET",
        "/subscription/my-subscription",
        token=d,
    )
    cap.call(
        "downgrade-lite-to-free-400",
        "A paid tenant cannot self-serve onto Free.",
        "POST",
        "/subscription/downgrade",
        token=d,
        json_body={"tier": "free"},
    )
    cap.call(
        "downgrade-lite-to-trial-400",
        "Nor onto Trial.",
        "POST",
        "/subscription/downgrade",
        token=d,
        json_body={"tier": "trial"},
    )
    db_override_cap(d_id, 2)
    db_seed_conversations(d_id, 2)
    cap.call(
        "chat-message-lite-at-cap-402",
        "Lite tenant held at a cap of 2 by an admin override, 2 used: upgrade_tier professional.",
        "POST",
        "/chat/message",
        json_body={
            "message": "Hello",
            "tenant_id": d_id,
            "user_identifier": "visitor-lite-at-cap",
        },
    )
    db_set_status(d_id, "past_due")
    cap.call(
        "downgrade-past-due-lite-402",
        "Paid tier but not active: 402 (status code is part of the 3b fix).",
        "POST",
        "/subscription/downgrade",
        token=d,
        json_body={"tier": "free"},
    )

    print("== tenant E: Enterprise at its cap (upgrade_tier is null)")
    e_id, _ = register(cap, "E")
    db_set_tier(e_id, "enterprise")
    db_override_cap(e_id, 1)
    db_seed_conversations(e_id, 1)
    cap.call(
        "chat-message-enterprise-at-cap-402",
        "Top tier with an admin-set cap: upgrade_tier is present and null.",
        "POST",
        "/chat/message",
        json_body={
            "message": "Hello",
            "tenant_id": e_id,
            "user_identifier": "visitor-enterprise-at-cap",
        },
    )

    print("done:", _counter["n"], "captures in", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
