"""Billing e-mail amounts are formatted from the payment's own currency and minor units.

The confirmation and payment-failed e-mails used to print `payment.amount` (kobo) as if it were
naira, with a separate currency prefix. Plan prices shown in the trial and renewal e-mails follow
the tenant's billing currency (legacy NULL means naira, exactly as before).
"""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from app.db.models.payment import PaymentTransaction
from app.db.models.tenant import Tenant, TenantCapabilities
from app.db.models.user import User, UserRole
from app.services.email_notification_service import EmailNotificationService

NOW = datetime.now(UTC).replace(microsecond=0)


def _capture_text(name: str, text: str) -> None:
    out = os.environ.get("CAPTURE_DIR")
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        (Path(out) / f"{name}.json").write_text(json.dumps({"rendered_amount_text": text}))


@pytest.fixture
def sent(monkeypatch):
    """Capture every rendered e-mail instead of sending it."""
    outbox: list[dict] = []

    def fake_send(self, to_email, subject, html_content, **kw):
        outbox.append({"to": to_email, "subject": subject, "html": html_content})
        return True

    monkeypatch.setattr("app.services.email_service.EmailService._send_email", fake_send)
    return outbox


def _tenant_with_admin(db, *, currency, tier="professional", cycle="monthly", **kw):
    tenant = Tenant(
        name=f"t-{uuid4().hex[:8]}",
        display_name="Email Amount Co",
        api_key_hash="dummy",
        subscription_tier=tier,
        subscription_status=kw.pop("subscription_status", "active"),
        billing_cycle=cycle,
        billing_currency=currency,
        subscription_starts_at=NOW - timedelta(days=10),
        subscription_ends_at=NOW + timedelta(days=20),
        **kw,
    )
    db.add(tenant)
    db.flush()
    db.add(TenantCapabilities(tenant_id=tenant.id))
    db.add(
        User(
            tenant_id=tenant.id,
            email=f"admin-{uuid4().hex[:6]}@example.com",
            full_name="Placeholder Admin",
            role=UserRole.TENANT_ADMIN,
            is_active=True,
            hashed_password="x",
        )
    )
    db.commit()
    return tenant


def _payment(db, tenant, *, currency, amount, status="success", tier="professional"):
    tx = PaymentTransaction(
        tenant_id=tenant.id,
        reference=f"ref_{uuid4().hex[:12]}",
        amount=amount,
        currency=currency,
        tier=tier,
        billing_cycle="monthly",
        status=status,
        provider="paystack" if currency == "NGN" else "flutterwave",
    )
    db.add(tx)
    db.commit()
    return tx


def _amount_line(html: str) -> str:
    """The credential-value div that holds the amount, as rendered."""
    marker = 'class="credential-value">'
    out = []
    for chunk in html.split(marker)[1:]:
        out.append(chunk.split("</div>")[0].strip())
    return " | ".join(out)


# ---- subscription confirmation ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_confirmation_usd_payment_renders_dollars_not_naira(db_session, sent):
    tenant = _tenant_with_admin(db_session, currency="USD")
    payment = _payment(db_session, tenant, currency="USD", amount=1500)
    ok = await EmailNotificationService(db_session).send_subscription_confirmation(
        tenant.id, payment.id
    )
    assert ok is True
    html = sent[0]["html"]
    assert "$15" in html
    assert "$15.00" not in html
    assert "₦" not in html
    assert "USD $15" not in html
    _capture_text("confirmation_usd_amount", _amount_line(html))


@pytest.mark.asyncio
async def test_confirmation_ngn_kobo_renders_naira_not_kobo(db_session, sent):
    tenant = _tenant_with_admin(db_session, currency="NGN")
    payment = _payment(db_session, tenant, currency="NGN", amount=1_500_000)
    await EmailNotificationService(db_session).send_subscription_confirmation(tenant.id, payment.id)
    html = sent[0]["html"]
    assert "₦15,000" in html
    assert "1,500,000" not in html
    assert "NGN NGN" not in html
    assert "NGN ₦" not in html


@pytest.mark.asyncio
async def test_confirmation_fractional_usd_keeps_cents(db_session, sent):
    tenant = _tenant_with_admin(db_session, currency="USD")
    payment = _payment(db_session, tenant, currency="USD", amount=7550)
    await EmailNotificationService(db_session).send_subscription_confirmation(tenant.id, payment.id)
    assert "$75.50" in sent[0]["html"]


# ---- payment failed --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_payment_failed_usd_renders_dollars_not_naira(db_session, sent):
    tenant = _tenant_with_admin(db_session, currency="USD")
    payment = _payment(db_session, tenant, currency="USD", amount=4000, status="failed")
    ok = await EmailNotificationService(db_session).send_payment_failure_notification(
        tenant.id, payment.id
    )
    assert ok is True
    html = sent[0]["html"]
    assert "$40" in html
    assert "₦" not in html
    assert "USD $40" not in html
    _capture_text("payment_failed_usd_amount", _amount_line(html))


@pytest.mark.asyncio
async def test_payment_failed_ngn_kobo_renders_naira(db_session, sent):
    tenant = _tenant_with_admin(db_session, currency="NGN")
    payment = _payment(db_session, tenant, currency="NGN", amount=4_000_000, status="failed")
    await EmailNotificationService(db_session).send_payment_failure_notification(
        tenant.id, payment.id
    )
    html = sent[0]["html"]
    assert "₦40,000" in html
    assert "4,000,000" not in html
    assert "NGN NGN" not in html


def test_no_billing_template_prints_a_separate_currency_prefix():
    templates = Path("app/templates/emails")
    for name in ("subscription_confirmed.html", "payment_failed.html"):
        text = (templates / name).read_text()
        assert "{{ currency }}" not in text, name
        assert "{{ amount }}" in text, name


# ---- plan price displays take the tenant -----------------------------------------------------


@pytest.mark.asyncio
async def test_plan_price_display_legacy_null_currency_is_naira(db_session):
    tenant = _tenant_with_admin(db_session, currency=None)
    svc = EmailNotificationService(db_session)
    assert await svc._get_plan_price_display(tenant, "lite") == "₦15,000"
    assert await svc._get_plan_price_display(tenant, "professional") == "₦40,000"


@pytest.mark.asyncio
async def test_plan_price_display_usd_tenant_gets_dollars(db_session):
    tenant = _tenant_with_admin(db_session, currency="USD")
    svc = EmailNotificationService(db_session)
    assert await svc._get_plan_price_display(tenant, "lite") == "$15"
    assert await svc._get_plan_price_display(tenant, "professional") == "$40"


@pytest.mark.asyncio
async def test_plan_price_display_unknown_plan_is_na(db_session):
    tenant = _tenant_with_admin(db_session, currency="USD")
    assert await EmailNotificationService(db_session)._get_plan_price_display(tenant, "nope") == (
        "N/A"
    )


@pytest.mark.asyncio
async def test_renewal_amount_display_follows_tenant_currency_and_cycle(db_session):
    svc = EmailNotificationService(db_session)
    legacy = _tenant_with_admin(db_session, currency=None)
    usd = _tenant_with_admin(db_session, currency="USD")
    assert await svc._get_plan_renewal_amount_display(legacy, "professional", "monthly") == (
        "₦40,000"
    )
    assert await svc._get_plan_renewal_amount_display(legacy, "professional", "annual") == (
        "₦400,000"
    )
    assert await svc._get_plan_renewal_amount_display(usd, "professional", "monthly") == "$40"
    assert await svc._get_plan_renewal_amount_display(usd, "professional", "annual") == "$400"
    assert await svc._get_plan_renewal_amount_display(usd, "professional", None) == "$40"


@pytest.mark.asyncio
async def test_renewal_amount_display_free_tier_is_contact_sales(db_session):
    usd = _tenant_with_admin(db_session, currency="USD", tier="enterprise")
    assert await EmailNotificationService(db_session)._get_plan_renewal_amount_display(
        usd, "enterprise", "monthly"
    ) == ("Contact Sales")


@pytest.mark.asyncio
async def test_trial_reminder_prices_follow_the_tenant_currency(db_session, sent):
    usd = _tenant_with_admin(
        db_session,
        currency="USD",
        tier="trial",
        subscription_status="trialing",
        trial_ends_at=NOW + timedelta(days=2),
    )
    legacy = _tenant_with_admin(
        db_session,
        currency=None,
        tier="trial",
        subscription_status="trialing",
        trial_ends_at=NOW + timedelta(days=2),
    )
    svc = EmailNotificationService(db_session)
    assert await svc.send_trial_expiration_reminder(usd.id, 2) is True
    assert await svc.send_trial_expiration_reminder(legacy.id, 2) is True
    usd_html, legacy_html = sent[0]["html"], sent[1]["html"]
    assert "$15/month" in usd_html and "$40/month" in usd_html and "₦" not in usd_html
    assert "₦15,000/month" in legacy_html and "₦40,000/month" in legacy_html


@pytest.mark.asyncio
async def test_renewal_reminder_for_a_usd_tenant_shows_dollars(db_session, sent):
    usd = _tenant_with_admin(db_session, currency="USD")
    ok = await EmailNotificationService(db_session).send_subscription_renewal_reminder(
        usd.id, 3, next_renewal_at=NOW + timedelta(days=3)
    )
    assert ok is True
    assert "$40" in sent[0]["html"]
    assert "₦" not in sent[0]["html"]
