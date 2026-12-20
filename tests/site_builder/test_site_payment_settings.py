"""T1: a tenant's own Paystack keys (`/api/v1/site-payments`).

The money rule under test: the secret key is stored encrypted, checked against Paystack when saved,
and never appears in a response or a log line.
"""

import json
import logging

import pytest
from sqlalchemy import text

from app.core.config import settings
from app.db.models.site_commerce import PaymentMode, SitePaymentSettings
from app.db.models.user import UserRole
from tests.site_builder.commerce_helpers import (
    LIVE_PUBLIC,
    LIVE_SECRET,
    PAY_URL,
    PUBLIC,
    SECRET,
    paystack,  # noqa: F401  (fixture)
)
from tests.site_builder.conftest import new_tenant
from tests.site_builder.public_helpers import public_api_settings  # noqa: F401


@pytest.fixture
def owner(db_session):
    tenant, user, headers = new_tenant(db_session, "professional")
    return tenant, headers


def put(client, headers, public=PUBLIC, secret=SECRET):
    return client.put(PAY_URL, json={"public_key": public, "secret_key": secret}, headers=headers)


def test_saving_a_test_pair_validates_it_with_paystack_and_reports_test_mode(
    pg_client, db_session, owner, paystack
):
    tenant, headers = owner
    r = put(pg_client, headers)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["configured"] is True
    assert data["provider"] == "paystack"
    assert data["mode"] == "test"
    assert data["secret_key_last4"] == SECRET[-4:]
    assert data["public_key_last4"] == PUBLIC[-4:]
    assert data["verified_at"] is not None
    # one read-only call, with the tenant's own key, and nothing that moves money
    assert [(c["method"], c["path"]) for c in paystack.calls] == [("GET", "/balance")]
    assert paystack.calls[0]["secret"] == SECRET


def test_live_prefixes_mean_live_mode(pg_client, owner, paystack):
    _, headers = owner
    r = put(pg_client, headers, LIVE_PUBLIC, LIVE_SECRET)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["mode"] == "live"


def test_get_returns_only_masked_values_and_the_mode(pg_client, owner, paystack):
    _, headers = owner
    put(pg_client, headers)
    r = pg_client.get(PAY_URL, headers=headers)
    assert r.status_code == 200
    data = r.json()["data"]
    assert set(data) >= {"configured", "provider", "mode", "public_key_last4", "secret_key_last4"}
    assert SECRET not in r.text and PUBLIC not in r.text
    assert "secret_key" not in data and "public_key" not in data
    assert data["webhook_url"].endswith("/api/v1/public/site-checkout/webhook")


def test_get_before_anything_is_saved(pg_client, owner):
    _, headers = owner
    r = pg_client.get(PAY_URL, headers=headers)
    assert r.status_code == 200
    assert r.json()["data"]["configured"] is False
    assert r.json()["data"]["mode"] is None


def test_a_mismatched_pair_is_refused_and_nothing_is_stored(pg_client, db_session, owner, paystack):
    tenant, headers = owner
    r = put(pg_client, headers, public=LIVE_PUBLIC, secret=SECRET)
    assert r.status_code == 422
    assert r.json()["code"] == "key_mode_mismatch"
    assert paystack.calls == []  # refused before any call to Paystack
    assert db_session.get(SitePaymentSettings, tenant.id) is None


@pytest.mark.parametrize(
    "public,secret",
    [
        ("pk" + "_test_ok123456", "not-a-key"),
        ("", SECRET),
        (PUBLIC, "sk_test_has space"),
        (PUBLIC, "sk_test_" + "x" * 300),
        ("pk_test_x/y", SECRET),
    ],
)
def test_malformed_keys_are_refused(pg_client, owner, paystack, public, secret):
    _, headers = owner
    r = put(pg_client, headers, public, secret)
    assert r.status_code == 422
    assert r.json()["code"] == "invalid_key_format"
    assert paystack.calls == []


def test_a_key_paystack_rejects_is_not_saved(pg_client, db_session, owner, paystack):
    tenant, headers = owner
    paystack.rejected_secrets.add(SECRET)
    r = put(pg_client, headers)
    assert r.status_code == 422
    assert r.json()["code"] == "paystack_rejected_key"
    assert db_session.get(SitePaymentSettings, tenant.id) is None


def test_paystack_being_down_is_a_502_and_nothing_is_saved(pg_client, db_session, owner, paystack):
    tenant, headers = owner
    paystack.down = True
    r = put(pg_client, headers)
    assert r.status_code == 502
    assert r.json()["code"] == "paystack_unavailable"
    assert db_session.get(SitePaymentSettings, tenant.id) is None


def test_the_secret_is_stored_encrypted(pg_client, db_session, owner, paystack):
    tenant, headers = owner
    put(pg_client, headers)
    raw = db_session.execute(
        text("SELECT secret_key FROM site_payment_settings WHERE tenant_id = :t"),
        {"t": tenant.id},
    ).scalar_one()
    assert SECRET not in raw and raw != SECRET
    assert db_session.get(SitePaymentSettings, tenant.id).secret_key == SECRET  # round-trips


def test_saving_again_replaces_the_pair(pg_client, db_session, owner, paystack):
    tenant, headers = owner
    put(pg_client, headers)
    assert put(pg_client, headers, LIVE_PUBLIC, LIVE_SECRET).status_code == 200
    row = db_session.get(SitePaymentSettings, tenant.id)
    db_session.refresh(row)
    assert row.mode == PaymentMode.LIVE and row.secret_key == LIVE_SECRET


def test_delete_removes_the_keys_and_is_idempotent(pg_client, db_session, owner, paystack):
    tenant, headers = owner
    put(pg_client, headers)
    assert pg_client.delete(PAY_URL, headers=headers).status_code == 200
    assert pg_client.get(PAY_URL, headers=headers).json()["data"]["configured"] is False
    assert db_session.get(SitePaymentSettings, tenant.id) is None
    assert pg_client.delete(PAY_URL, headers=headers).status_code == 200


def test_only_a_plan_that_can_publish_may_save_keys(pg_client, db_session, paystack):
    _, _, headers = new_tenant(db_session, "free")
    r = put(pg_client, headers)
    assert r.status_code == 403
    assert paystack.calls == []


def test_a_lapsed_plan_can_still_read_and_delete(pg_client, db_session, owner, paystack):
    """Keys must be removable whatever the plan: only saving is gated."""
    tenant, headers = owner
    put(pg_client, headers)
    tenant.subscription_tier = "free"
    tenant.capabilities.can_publish_site = False
    db_session.commit()
    assert pg_client.get(PAY_URL, headers=headers).status_code == 200
    assert pg_client.delete(PAY_URL, headers=headers).status_code == 200


def test_only_a_tenant_admin_may_touch_the_keys(pg_client, db_session, paystack):
    for role in (UserRole.SUPPORT_AGENT, UserRole.VIEWER):
        _, _, agent = new_tenant(db_session, "professional", role=role)
        assert put(pg_client, agent).status_code == 403
        assert pg_client.get(PAY_URL, headers=agent).status_code == 403
        assert pg_client.delete(PAY_URL, headers=agent).status_code == 403
    assert pg_client.get(PAY_URL).status_code in (401, 403)


def test_tenants_never_see_each_others_keys(pg_client, db_session, owner, paystack):
    _, headers = owner
    put(pg_client, headers)
    _, _, other = new_tenant(db_session, "professional")
    assert pg_client.get(PAY_URL, headers=other).json()["data"]["configured"] is False


def test_the_kill_switch_stops_saving_but_not_removing(pg_client, owner, paystack, monkeypatch):
    _, headers = owner
    put(pg_client, headers)
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    assert put(pg_client, headers).status_code == 503
    assert pg_client.get(PAY_URL, headers=headers).status_code == 200
    assert pg_client.delete(PAY_URL, headers=headers).status_code == 200


def test_the_secret_never_appears_in_any_response_or_log_line(
    pg_client, db_session, owner, paystack, caplog
):
    """Every path that touches the key: save, read, rejected, Paystack down, delete."""
    from loguru import logger

    tenant, headers = owner
    lines: list[str] = []
    sink = logger.add(lambda m: lines.append(str(m)), level="DEBUG")
    caplog.set_level(logging.DEBUG)
    bodies: list[str] = []
    try:
        bodies.append(put(pg_client, headers).text)
        bodies.append(pg_client.get(PAY_URL, headers=headers).text)
        paystack.rejected_secrets.add(LIVE_SECRET)
        bodies.append(put(pg_client, headers, LIVE_PUBLIC, LIVE_SECRET).text)
        paystack.down = True
        bodies.append(put(pg_client, headers).text)
        bodies.append(put(pg_client, headers, LIVE_PUBLIC, SECRET).text)  # mismatch
        bodies.append(pg_client.delete(PAY_URL, headers=headers).text)
    finally:
        logger.remove(sink)
    everything = "\n".join(bodies) + "\n" + caplog.text + "\n".join(lines)
    for secret in (SECRET, LIVE_SECRET):
        assert secret not in everything
        assert secret[8:] not in everything  # not even the part after the prefix
    assert json.loads(bodies[0])["data"]["secret_key_last4"] == SECRET[-4:]


def test_saving_is_limited_per_tenant_so_it_cannot_test_stolen_keys(
    pg_client, owner, paystack, monkeypatch
):
    from app.utils import http_rate_limiter as limiters

    _, headers = owner
    monkeypatch.setattr(limiters.site_payment_keys_limiter, "max_calls", 2)
    assert put(pg_client, headers).status_code == 200
    assert put(pg_client, headers, LIVE_PUBLIC, LIVE_SECRET).status_code == 200
    calls = len(paystack.calls)
    r = put(pg_client, headers)
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"
    assert len(paystack.calls) == calls  # the third attempt never reached Paystack
    monkeypatch.setattr(limiters.site_payment_keys_limiter, "max_calls", 50)


def test_saving_and_removing_are_audited_without_the_keys(pg_client, db_session, owner, paystack):
    from app.db.models.audit import AuditLog

    tenant, headers = owner
    put(pg_client, headers)
    pg_client.delete(PAY_URL, headers=headers)
    rows = (
        db_session.query(AuditLog)
        .filter(AuditLog.tenant_id == tenant.id, AuditLog.action.like("site_payment_keys_%"))
        .all()
    )
    assert {r.action for r in rows} == {"site_payment_keys_saved", "site_payment_keys_removed"}
    assert SECRET not in json.dumps([r.changes for r in rows])
    assert SECRET[-4:] not in json.dumps([r.changes for r in rows])


@pytest.mark.parametrize("length", [401, 500, 5000])
def test_an_oversized_secret_is_refused_without_echoing_it(pg_client, owner, paystack, length):
    """FastAPI's own 422 repeats the rejected value; here that value could be a real secret key."""
    _, headers = owner
    secret = "sk" + "_test_" + "Z" * length
    r = put(pg_client, headers, PUBLIC, secret)
    assert r.status_code == 422
    assert r.json() == {
        "code": "invalid_request",
        "message": "Send public_key and secret_key as text, exactly as Paystack shows them.",
    }
    assert "ZZZZ" not in r.text and "input" not in r.json()
    assert paystack.calls == []


@pytest.mark.parametrize(
    "body", [{"public_key": 5, "secret_key": SECRET}, {"secret_key": SECRET}, [1]]
)
def test_a_malformed_body_never_reflects_what_was_sent(pg_client, owner, body):
    _, headers = owner
    r = pg_client.put(PAY_URL, json=body, headers=headers)
    assert r.status_code == 422
    assert SECRET not in r.text and SECRET[8:] not in r.text
    assert r.json()["code"] == "invalid_request"
