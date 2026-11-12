"""Integration tests for location + service_reach on PUT /api/v1/tenant."""

import uuid

import pytest

from app.core.security import create_access_token
from app.db.models.tenant import Tenant
from app.db.models.user import User, UserRole

LOCATION_KEYS = ("country_code", "region_slug", "city_slug", "service_reach")
ALL_NULL = dict.fromkeys(LOCATION_KEYS)


def _create_tenant(db) -> Tenant:
    t = Tenant(
        name=f"loc_test_{uuid.uuid4().hex[:8]}",
        display_name="Location Test Tenant",
        api_key_hash=f"hash_{uuid.uuid4().hex}",
        public_slug=f"loc-test-{uuid.uuid4().hex[:8]}",
        is_publicly_listed=False,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _create_user(db, tenant_id, role: UserRole = UserRole.TENANT_ADMIN) -> User:
    user = User(
        tenant_id=tenant_id,
        email=f"user+{uuid.uuid4().hex[:8]}@example.com",
        full_name="Test User",
        role=role,
        hashed_password="hashed",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _create_tenant_admin(db, tenant_id) -> User:
    return _create_user(db, tenant_id, UserRole.TENANT_ADMIN)


def _create_support_agent(db, tenant_id) -> User:
    return _create_user(db, tenant_id, UserRole.SUPPORT_AGENT)


def _tenant_headers(user: User) -> dict[str, str]:
    token = create_access_token(
        subject=str(user.id),
        additional_claims={
            "email": user.email,
            "role": user.role.value,
            "tenant_id": str(user.tenant_id),
        },
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def authed_tenant_operator(db):
    tenant = _create_tenant(db)
    operator = _create_tenant_admin(db, tenant.id)
    return operator, _tenant_headers(operator)


def _put(client, headers, body):
    return client.put("/api/v1/tenant", json=body, headers=headers)


def _geo_detail(field: str, msg: str) -> list[dict]:
    return [{"type": "value_error", "loc": ["body", field], "msg": msg}]


def _located(client, headers, **body):
    resp = _put(client, headers, body)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _subset(payload: dict) -> dict:
    return {k: payload[k] for k in LOCATION_KEYS}


def test_get_tenant_has_four_location_keys_null_by_default(authed_tenant_operator, client):
    _, headers = authed_tenant_operator
    resp = client.get("/api/v1/tenant", headers=headers)
    assert resp.status_code == 200
    assert _subset(resp.json()) == ALL_NULL


def test_put_sets_full_location_and_get_returns_it(authed_tenant_operator, client):
    _, headers = authed_tenant_operator
    body = {
        "country_code": "NG",
        "region_slug": "lagos",
        "city_slug": "lagos-island",
        "service_reach": "local",
    }
    resp = _put(client, headers, body)
    assert resp.status_code == 200
    assert _subset(resp.json()) == body
    got = client.get("/api/v1/tenant", headers=headers)
    assert _subset(got.json()) == body


def test_service_reach_only_leaves_place_untouched(authed_tenant_operator, client):
    _, headers = authed_tenant_operator
    _located(client, headers, country_code="NG", region_slug="lagos", city_slug="ikeja")
    out = _located(client, headers, service_reach="nationwide")
    assert _subset(out) == {
        "country_code": "NG",
        "region_slug": "lagos",
        "city_slug": "ikeja",
        "service_reach": "nationwide",
    }


def test_changing_country_clears_region_and_city(authed_tenant_operator, client):
    _, headers = authed_tenant_operator
    _located(client, headers, country_code="NG", region_slug="lagos", city_slug="ikeja")
    out = _located(client, headers, country_code="GH")
    assert _subset(out) == {
        "country_code": "GH",
        "region_slug": None,
        "city_slug": None,
        "service_reach": None,
    }


def test_clearing_country_clears_region_and_city_but_keeps_reach(authed_tenant_operator, client):
    _, headers = authed_tenant_operator
    _located(
        client,
        headers,
        country_code="NG",
        region_slug="lagos",
        city_slug="ikeja",
        service_reach="local",
    )
    out = _located(client, headers, country_code=None)
    assert _subset(out) == {
        "country_code": None,
        "region_slug": None,
        "city_slug": None,
        "service_reach": "local",
    }


def test_changing_region_clears_city(authed_tenant_operator, client):
    _, headers = authed_tenant_operator
    _located(client, headers, country_code="NG", region_slug="lagos", city_slug="ikeja")
    out = _located(client, headers, region_slug="ogun")
    assert _subset(out) == {
        "country_code": "NG",
        "region_slug": "ogun",
        "city_slug": None,
        "service_reach": None,
    }


def test_explicit_region_without_country_is_422(db, authed_tenant_operator, client):
    _, headers = authed_tenant_operator
    _located(client, headers, country_code="NG", region_slug="lagos")
    resp = _put(client, headers, {"country_code": None, "region_slug": "lagos"})
    assert resp.status_code == 422
    assert resp.json()["detail"] == _geo_detail("region_slug", "region_slug requires country_code")

    fresh_tenant = _create_tenant(db)
    fresh_headers = _tenant_headers(_create_tenant_admin(db, fresh_tenant.id))
    resp = _put(client, fresh_headers, {"region_slug": "lagos"})
    assert resp.status_code == 422
    assert resp.json()["detail"] == _geo_detail("region_slug", "region_slug requires country_code")


@pytest.mark.parametrize(
    ("body", "field", "msg"),
    [
        ({"country_code": "XX"}, "country_code", "Unknown country code"),
        (
            {"country_code": "AW", "region_slug": "lagos"},
            "region_slug",
            "This country has no regions",
        ),
        (
            {"country_code": "NG", "region_slug": "atlantis"},
            "region_slug",
            "Unknown region for this country",
        ),
        ({"city_slug": "ikeja"}, "city_slug", "city_slug requires region_slug"),
        (
            {"country_code": "NG", "region_slug": "ogun", "city_slug": "lagos-island"},
            "city_slug",
            "Unknown city for this region",
        ),
    ],
)
def test_invalid_location_is_422_not_404(authed_tenant_operator, client, body, field, msg):
    _, headers = authed_tenant_operator
    resp = _put(client, headers, body)
    assert resp.status_code == 422
    assert resp.json()["detail"] == _geo_detail(field, msg)


def test_unrelated_save_with_stale_stored_location_is_200(db, authed_tenant_operator, client):
    operator, headers = authed_tenant_operator
    tenant_id = operator.tenant_id  # read before requests detach `operator`
    tenant = db.get(Tenant, tenant_id)
    tenant.country_code = "NG"
    tenant.region_slug = "gone-state"
    tenant.city_slug = "gone-city"
    db.commit()

    body = {
        "country_code": "NG",
        "region_slug": "gone-state",
        "city_slug": "gone-city",
        "service_reach": "local",
        "display_name": "Renamed Tenant",
    }
    resp = _put(client, headers, body)
    assert resp.status_code == 200, resp.text
    assert resp.json()["display_name"] == "Renamed Tenant"
    assert resp.json()["region_slug"] == "gone-state"
    assert resp.json()["city_slug"] == "gone-city"
    # The request closed the shared session, detaching `tenant`: re-read the row.
    stored = db.get(Tenant, tenant_id)
    assert (stored.region_slug, stored.city_slug) == ("gone-state", "gone-city")


def test_changed_value_is_still_validated_when_siblings_are_stale(
    db, authed_tenant_operator, client
):
    operator, headers = authed_tenant_operator
    tenant = db.get(Tenant, operator.tenant_id)
    tenant.country_code = "NG"
    tenant.region_slug = "gone-state"
    tenant.city_slug = "gone-city"
    db.commit()

    resp = _put(client, headers, {"city_slug": "ikeja"})
    assert resp.status_code == 422
    assert resp.json()["detail"] == _geo_detail("city_slug", "Unknown city for this region")


def test_service_reach_null_clears_it(authed_tenant_operator, client):
    _, headers = authed_tenant_operator
    _located(client, headers, country_code="NG", region_slug="lagos", service_reach="local")
    out = _located(client, headers, service_reach=None)
    assert _subset(out) == {
        "country_code": "NG",
        "region_slug": "lagos",
        "city_slug": None,
        "service_reach": None,
    }


def test_dashboard_clear_country_body(authed_tenant_operator, client):
    _, headers = authed_tenant_operator
    _located(
        client,
        headers,
        country_code="NG",
        region_slug="lagos",
        city_slug="ikeja",
        service_reach="worldwide",
    )
    out = _located(client, headers, **ALL_NULL)
    assert _subset(out) == ALL_NULL


def test_bad_service_reach_is_422(authed_tenant_operator, client):
    _, headers = authed_tenant_operator
    resp = _put(client, headers, {"service_reach": "galaxy"})
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["loc"] == ["body", "service_reach"]


@pytest.mark.parametrize("value", ["", "NGA", "N", "N1"])
def test_empty_string_and_three_letter_country_are_422(authed_tenant_operator, client, value):
    _, headers = authed_tenant_operator
    resp = _put(client, headers, {"country_code": value})
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["loc"] == ["body", "country_code"]


def test_lowercase_country_is_stored_upper_case(authed_tenant_operator, client):
    _, headers = authed_tenant_operator
    out = _located(client, headers, country_code=" ng ")
    assert out["country_code"] == "NG"


def test_unknown_key_is_still_forbidden(authed_tenant_operator, client):
    _, headers = authed_tenant_operator
    resp = _put(client, headers, {"lat": 1})
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail[0]["type"] == "extra_forbidden"
    assert detail[0]["loc"] == ["body", "lat"]


def test_support_agent_cannot_set_location(db, client):
    tenant = _create_tenant(db)
    agent = _create_support_agent(db, tenant.id)
    resp = _put(client, _tenant_headers(agent), {"country_code": "NG"})
    assert resp.status_code == 403
    assert resp.json() == {"detail": "Not enough permissions. Tenant admin access required."}


def test_missing_token_matches_existing_behaviour(client):
    location = client.put("/api/v1/tenant", json={"country_code": "NG"})
    existing = client.put("/api/v1/tenant", json={"category": "retail_ecommerce"})
    assert location.status_code == existing.status_code
    assert location.status_code in (401, 403)


def test_location_write_does_not_touch_another_tenant(db, authed_tenant_operator, client):
    operator, headers = authed_tenant_operator
    other_id = _create_tenant(db).id
    _located(client, headers, country_code="NG", region_slug="lagos", service_reach="local")
    other = db.get(Tenant, other_id)
    assert (other.country_code, other.region_slug, other.city_slug, other.service_reach) == (
        None,
        None,
        None,
        None,
    )
