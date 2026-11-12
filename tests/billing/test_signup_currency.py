"""Initial billing currency from the signup country (spec §16: location only)."""

from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.db.models.tenant import Tenant
from app.main import app
from app.services.billing.currency import currency_for_country, normalize_country
from app.utils.http_rate_limiter import registration_rate_limit

URL = "/api/v1/auth/register-company"
_EMAIL_PATCH = "app.services.company_registration_service.email_service.send_verification_email"
_TOKEN_PATCH = (
    "app.services.company_registration_service.token_service.create_email_verification_token"
)


@pytest.fixture(autouse=True)
def _no_rate_limit_and_mail(client):
    app.dependency_overrides[registration_rate_limit] = lambda: None
    with patch(_EMAIL_PATCH, return_value=True), patch(_TOKEN_PATCH, return_value="tok"):
        yield
    app.dependency_overrides.pop(registration_rate_limit, None)


def _payload(**extra) -> dict:
    tag = uuid4().hex[:8]
    return {
        "company_name": f"Acme {tag}",
        "admin_full_name": "Alice Admin",
        "admin_email": f"alice_{tag}@signup-co.example",
        **extra,
    }


@pytest.mark.parametrize(
    ("country", "expected"), [(None, "USD"), ("NG", "NGN"), ("GB", "USD"), ("", "USD")]
)
def test_currency_for_country(country, expected):
    assert currency_for_country(country) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (" ng ", "NG"),
        ("Nigeria", None),
        (5, None),
        (None, None),
        ("N1", None),
        ("é", None),
        ("ß", None),
    ],
)
def test_normalize_country(value, expected):
    assert normalize_country(value) == expected


def _tenant(db, tenant_id: str) -> Tenant:
    db.expire_all()
    return db.execute(select(Tenant).where(Tenant.id == UUID(tenant_id))).scalar_one()


def test_register_with_ng_sets_ngn(client, db):
    body = _payload(signup_country="ng")
    resp = client.post(URL, json=body)
    assert resp.status_code == 201
    tenant = _tenant(db, resp.json()["tenant_id"])
    assert tenant.billing_currency == "NGN"
    assert tenant.billing_currency_locked_at is None


def test_register_with_unusable_country_is_usd_and_succeeds(client, db):
    resp = client.post(URL, json=_payload(signup_country="Nigeria"))
    assert resp.status_code == 201
    assert _tenant(db, resp.json()["tenant_id"]).billing_currency == "USD"


def test_register_without_country_is_usd(client, db):
    resp = client.post(URL, json=_payload())
    assert resp.status_code == 201
    assert _tenant(db, resp.json()["tenant_id"]).billing_currency == "USD"


def test_pricing_currency_field_is_rejected(client):
    resp = client.post(URL, json=_payload(pricing_currency="NGN"))
    assert resp.status_code == 422
