"""Integration tests for GET/PUT /api/v1/customer/explore/preferences."""

import asyncio
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.api.deps import get_current_customer
from app.api.v1.endpoints import customer_explore
from app.core.security import create_access_token
from app.db.models.customer_user import CustomerUser
from app.main import app
from app.utils.rate_limiter import RedisRateLimiter

URL = "/api/v1/customer/explore/preferences"
UNAUTHORIZED = {"detail": "Could not validate customer credentials"}
DEFAULT = {"location": None, "location_choice": "unset", "personalisation_enabled": True}


def _create_customer(db) -> CustomerUser:
    customer = CustomerUser(
        full_name="Test Customer",
        email=f"test+{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="x",
        is_active=True,
        email_verified_at=datetime.now(UTC),
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer


def _customer_headers(customer: CustomerUser) -> dict[str, str]:
    token = create_access_token(
        subject=str(customer.id),
        additional_claims={"auth_type": "customer"},
    )
    return {"Authorization": f"Bearer {token}"}


def _row(db, customer: CustomerUser | uuid.UUID) -> CustomerUser:
    """Re-read the row: the client's get_db override closes the shared session after each request."""
    db.expire_all()
    row = db.get(CustomerUser, customer if isinstance(customer, uuid.UUID) else customer.id)
    assert row is not None
    return row


def _place(country: str, region: str | None = None, city: str | None = None, **extra) -> dict:
    return {
        "location": {"country_code": country, "region_slug": region, "city_slug": city, **extra}
    }


def _lagos(source: str = "user") -> dict:
    return {
        "location": {
            "country_code": "NG",
            "country_name": "Nigeria",
            "region_slug": "lagos",
            "region_name": "Lagos",
            "city_slug": None,
            "city_name": None,
            "source": source,
        },
        "location_choice": "place",
        "personalisation_enabled": True,
    }


@pytest.fixture
def signed_in(db):
    customer = _create_customer(db)
    return customer, _customer_headers(customer)


# --- auth -------------------------------------------------------------------------------


def test_get_and_put_without_token_are_401(client):
    for resp in (client.get(URL), client.put(URL, json={})):
        assert resp.status_code == 401
        assert resp.json() == UNAUTHORIZED


def test_tenant_admin_token_is_rejected(client):
    token = create_access_token(subject=str(uuid.uuid4()), additional_claims={"auth_type": "user"})
    headers = {"Authorization": f"Bearer {token}"}
    for resp in (client.get(URL, headers=headers), client.put(URL, json={}, headers=headers)):
        assert resp.status_code == 401
        assert resp.json() == UNAUTHORIZED


# --- read -------------------------------------------------------------------------------


def test_default_preferences(client, signed_in):
    _, headers = signed_in
    resp = client.get(URL, headers=headers)
    assert resp.status_code == 200
    assert resp.json() == DEFAULT
    assert list(resp.json()) == ["location", "location_choice", "personalisation_enabled"]
    assert resp.headers["cache-control"] == "no-store"


def test_stale_stored_slug_renders_null_name(db, client, signed_in):
    customer, headers = signed_in
    customer.location_country_code = "NG"
    customer.location_region_slug = "gone-state"
    customer.location_source = "user"
    customer.explore_location_choice = "place"
    db.commit()

    resp = client.get(URL, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["location"] == {
        "country_code": "NG",
        "country_name": "Nigeria",
        "region_slug": "gone-state",
        "region_name": None,
        "city_slug": None,
        "city_name": None,
        "source": "user",
    }


# --- write ------------------------------------------------------------------------------


def test_put_location_round_trip(db, client, signed_in):
    customer, headers = signed_in
    resp = client.put(URL, json=_place("NG", "lagos"), headers=headers)
    assert resp.status_code == 200
    assert resp.json() == _lagos()
    assert resp.headers["cache-control"] == "no-store"
    assert client.get(URL, headers=headers).json() == _lagos()

    row = _row(db, customer)
    assert row.location_source == "user"
    assert row.explore_location_choice == "place"
    assert row.location_updated_at is not None


def test_country_only_hint(db, client, signed_in):
    customer, headers = signed_in
    resp = client.put(URL, json=_place("gb", source="hint"), headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["location"]["country_code"] == "GB"
    assert body["location"]["country_name"]
    assert body["location"]["region_name"] is None
    assert body["location"]["city_name"] is None
    assert body["location"]["source"] == "hint"
    assert body["location_choice"] == "place"
    assert _row(db, customer).location_source == "hint"


def test_full_place_has_all_three_names(client, signed_in):
    _, headers = signed_in
    resp = client.put(URL, json=_place("NG", "lagos", "ikeja"), headers=headers)
    assert resp.status_code == 200
    loc = resp.json()["location"]
    assert (loc["country_name"], loc["region_name"], loc["city_name"]) == (
        "Nigeria",
        "Lagos",
        "Ikeja",
    )


def test_location_object_replaces_wholesale(db, client, signed_in):
    customer, headers = signed_in
    client.put(URL, json=_place("NG", "lagos", "ikeja"), headers=headers)
    resp = client.put(URL, json={"location": {"country_code": "NG"}}, headers=headers)
    assert resp.status_code == 200
    loc = resp.json()["location"]
    assert loc["region_slug"] is None and loc["city_slug"] is None
    row = _row(db, customer)
    assert row.location_region_slug is None and row.location_city_slug is None


def test_location_null_is_anywhere_and_clears_the_place(db, client, signed_in):
    customer, headers = signed_in
    client.put(URL, json=_place("NG", "lagos", "ikeja"), headers=headers)
    before = _row(db, customer).location_updated_at

    resp = client.put(URL, json={"location": None}, headers=headers)
    assert resp.status_code == 200
    expected = {"location": None, "location_choice": "anywhere", "personalisation_enabled": True}
    assert resp.json() == expected
    assert client.get(URL, headers=headers).json() == expected

    row = _row(db, customer)
    assert row.location_country_code is None
    assert row.location_region_slug is None
    assert row.location_city_slug is None
    assert row.location_source is None
    assert row.explore_location_choice == "anywhere"
    assert row.location_updated_at is not None
    assert row.location_updated_at >= before


def test_unset_vs_anywhere_vs_place(client, signed_in):
    _, headers = signed_in
    seen = [client.get(URL, headers=headers).json()]
    seen.append(client.put(URL, json={"location": None}, headers=headers).json())
    seen.append(client.put(URL, json=_place("NG", "lagos"), headers=headers).json())
    seen.append(client.put(URL, json={"location": None}, headers=headers).json())
    assert [b["location_choice"] for b in seen] == ["unset", "anywhere", "place", "anywhere"]


@pytest.mark.parametrize("start_with_place", [False, True])
def test_personalisation_only_never_changes_the_choice(client, signed_in, start_with_place):
    _, headers = signed_in
    if start_with_place:
        client.put(URL, json=_place("NG", "lagos"), headers=headers)
    before = client.get(URL, headers=headers).json()
    resp = client.put(URL, json={"personalisation_enabled": False}, headers=headers)
    assert resp.status_code == 200
    assert resp.json() == {**before, "personalisation_enabled": False}


def test_personalisation_only_keeps_location(client, signed_in):
    _, headers = signed_in
    client.put(URL, json=_place("NG", "lagos"), headers=headers)
    resp = client.put(URL, json={"personalisation_enabled": False}, headers=headers)
    assert resp.json() == {**_lagos(), "personalisation_enabled": False}


def test_location_only_write_keeps_personalisation_off(client, signed_in):
    """An absent personalisation_enabled must not re-apply the schema default of True."""
    _, headers = signed_in
    client.put(URL, json={"personalisation_enabled": False}, headers=headers)
    resp = client.put(URL, json={"location": None}, headers=headers)
    assert resp.json()["personalisation_enabled"] is False
    resp = client.put(URL, json=_place("NG", "lagos"), headers=headers)
    assert resp.json()["personalisation_enabled"] is False


def test_empty_body_is_a_noop_200(db, client, signed_in):
    customer, headers = signed_in
    client.put(URL, json={"personalisation_enabled": False}, headers=headers)
    before = client.get(URL, headers=headers).json()
    resp = client.put(URL, json={}, headers=headers)
    assert resp.status_code == 200
    assert resp.json() == before
    row = _row(db, customer)
    assert row.location_updated_at is None
    assert row.explore_location_choice is None


def test_personalisation_null_is_422(client, signed_in):
    _, headers = signed_in
    resp = client.put(URL, json={"personalisation_enabled": None}, headers=headers)
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["loc"] == ["body", "personalisation_enabled"]
    assert client.get(URL, headers=headers).json() == DEFAULT


@pytest.mark.parametrize("loose", ["false", "true", "yes", 0, 1])
def test_personalisation_loose_values_are_422_and_change_nothing(client, signed_in, loose):
    _, headers = signed_in
    before = client.get(URL, headers=headers).json()
    resp = client.put(URL, json={"personalisation_enabled": loose}, headers=headers)
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["loc"] == ["body", "personalisation_enabled"]
    assert client.get(URL, headers=headers).json() == before


def test_personalisation_json_booleans_still_work(client, signed_in):
    _, headers = signed_in
    off = client.put(URL, json={"personalisation_enabled": False}, headers=headers)
    assert off.status_code == 200 and off.json()["personalisation_enabled"] is False
    on = client.put(URL, json={"personalisation_enabled": True}, headers=headers)
    assert on.status_code == 200 and on.json()["personalisation_enabled"] is True


def test_unknown_top_level_and_location_keys_are_422(client, signed_in):
    _, headers = signed_in
    resp = client.put(URL, json={"nope": 1}, headers=headers)
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["type"] == "extra_forbidden"
    assert resp.json()["detail"][0]["loc"] == ["body", "nope"]

    resp = client.put(URL, json={"location": {"country_code": "NG", "zip": "1"}}, headers=headers)
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["type"] == "extra_forbidden"
    assert resp.json()["detail"][0]["loc"] == ["body", "location", "zip"]


@pytest.mark.parametrize("name_field", ["country_name", "region_name", "city_name"])
def test_request_with_display_names_is_422(client, signed_in, name_field):
    _, headers = signed_in
    body = {"location": {"country_code": "NG", name_field: "Whatever"}}
    resp = client.put(URL, json=body, headers=headers)
    assert resp.status_code == 422
    err = resp.json()["detail"][0]
    assert err["type"] == "extra_forbidden"
    assert err["loc"] == ["body", "location", name_field]


# --- validation -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("location", "field", "msg"),
    [
        ({"country_code": "ZZ"}, "country_code", "Unknown country code"),
        (
            {"country_code": "AW", "region_slug": "lagos"},
            "region_slug",
            "This country has no regions",
        ),
        (
            {"country_code": "NG", "region_slug": "nowhere"},
            "region_slug",
            "Unknown region for this country",
        ),
        (
            {"country_code": "NG", "region_slug": "lagos", "city_slug": "nowhere"},
            "city_slug",
            "Unknown city for this region",
        ),
        (
            {"country_code": "NG", "city_slug": "ikeja"},
            "city_slug",
            "city_slug requires region_slug",
        ),
    ],
)
def test_taxonomy_validation_errors(client, signed_in, location, field, msg):
    _, headers = signed_in
    resp = client.put(URL, json={"location": location}, headers=headers)
    assert resp.status_code == 422
    assert resp.json()["detail"] == [
        {"type": "value_error", "loc": ["body", "location", field], "msg": msg}
    ]
    assert client.get(URL, headers=headers).json() == DEFAULT


def test_bad_source_is_422(client, signed_in):
    _, headers = signed_in
    resp = client.put(URL, json=_place("NG", source="gps"), headers=headers)
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["loc"] == ["body", "location", "source"]


def test_missing_country_code_is_422(client, signed_in):
    _, headers = signed_in
    resp = client.put(URL, json={"location": {"region_slug": "lagos"}}, headers=headers)
    assert resp.status_code == 422
    err = resp.json()["detail"][0]
    assert err["type"] == "missing"
    assert err["loc"] == ["body", "location", "country_code"]


# --- abuse limit ------------------------------------------------------------------------


class _CountingLimiter:
    """In-memory stand-in for RedisRateLimiter: models the non-blocking `try_acquire` only.

    It deliberately has no `acquire`/`get_current_usage`: the endpoint must not use the
    blocking path, so touching either would fail the test with an AttributeError.
    """

    max_calls = 10
    window_seconds = 60

    def __init__(self) -> None:
        self.calls: dict[str, int] = {}

    async def try_acquire(self, identifier: str) -> bool:
        if self.calls.get(identifier, 0) >= self.max_calls:
            return False
        self.calls[identifier] = self.calls.get(identifier, 0) + 1
        return True


@pytest.fixture(autouse=True)
def real_limiter(monkeypatch, client):
    """A fresh real limiter per test, so no connection cached by another test's event loop
    (which would silently fail open) is reused, and the one it opens is closed on teardown."""
    limiter = RedisRateLimiter(key_prefix="http_explore_location", max_calls=10, window_seconds=60)
    monkeypatch.setattr(customer_explore, "explore_location_rate_limiter", limiter)
    yield limiter
    if limiter._redis is not None:
        client.portal.call(limiter._redis.aclose)
        limiter._redis = None


@pytest.fixture
def stub_limiter(monkeypatch):
    limiter = _CountingLimiter()
    monkeypatch.setattr(customer_explore, "explore_location_rate_limiter", limiter)
    return limiter


def test_eleventh_write_is_429(client, signed_in, stub_limiter):
    customer, headers = signed_in
    for _ in range(10):
        assert client.put(URL, json={}, headers=headers).status_code == 200
    resp = client.put(URL, json={}, headers=headers)
    assert resp.status_code == 429
    assert resp.json()["detail"] == {
        "error": "Rate limit exceeded",
        "limit": 10,
        "window_seconds": 60,
        "retry_after_seconds": 60,
    }
    assert resp.headers["retry-after"] == "60"
    assert list(stub_limiter.calls) == [str(customer.id)]


def test_limit_is_per_customer(db, client, signed_in, stub_limiter):
    _, headers_a = signed_in
    for _ in range(11):
        client.put(URL, json={}, headers=headers_a)
    assert client.put(URL, json={}, headers=headers_a).status_code == 429

    headers_b = _customer_headers(_create_customer(db))
    assert client.put(URL, json={}, headers=headers_b).status_code == 200


def test_get_is_not_rate_limited(client, signed_in, stub_limiter):
    _, headers = signed_in
    for _ in range(15):
        assert client.get(URL, headers=headers).status_code == 200
    assert stub_limiter.calls == {}


def test_invalid_write_still_counts(client, signed_in, stub_limiter):
    _, headers = signed_in
    for _ in range(10):
        assert (
            client.put(URL, json={"personalisation_enabled": None}, headers=headers).status_code
            == 422
        )
    assert (
        client.put(URL, json={"personalisation_enabled": None}, headers=headers).status_code == 429
    )


def test_unauthenticated_write_never_spends_budget(client, stub_limiter):
    for _ in range(12):
        assert client.put(URL, json={}).status_code == 401
    assert stub_limiter.calls == {}


def test_real_redis_limiter_is_wired_at_ten_per_minute(client, signed_in):
    _, headers = signed_in
    for _ in range(10):
        assert client.put(URL, json={}, headers=headers).status_code == 200
    assert client.put(URL, json={}, headers=headers).status_code == 429


def test_concurrent_writes_get_429_not_a_hang(client, real_limiter):
    """25 concurrent writes from one customer: exactly 10 pass, 15 get 429, and nothing sleeps.

    The auth dependency is faked (no DB use) and the bodies are invalid, so the 10 admitted
    requests end as 422 without touching the shared test DB session from several threads; the
    limiter runs before body validation, so they still count.
    """
    fake = SimpleNamespace(id=uuid.uuid4())
    app.dependency_overrides[get_current_customer] = lambda: fake
    bad = {"personalisation_enabled": None}

    def put(_: int):
        return client.put(URL, json=bad)

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=25) as pool:
        responses = list(pool.map(put, range(25)))
    elapsed = time.monotonic() - started

    codes = sorted(r.status_code for r in responses)
    assert codes == [422] * 10 + [429] * 15
    assert elapsed < 10, f"concurrent writes took {elapsed:.1f}s: the limiter is sleeping"
    limited = next(r for r in responses if r.status_code == 429)
    assert limited.headers["retry-after"] == "60"
    assert limited.json()["detail"] == {
        "error": "Rate limit exceeded",
        "limit": 10,
        "window_seconds": 60,
        "retry_after_seconds": 60,
    }


# --- isolation and scope ----------------------------------------------------------------


def test_put_cannot_touch_another_customer(db, client, signed_in):
    _, headers_a = signed_in
    customer_b = _create_customer(db)
    customer_b_id = customer_b.id
    headers_b = _customer_headers(customer_b)

    assert client.put(URL, json=_place("NG", "lagos"), headers=headers_a).status_code == 200
    assert (
        client.put(URL, json={"personalisation_enabled": False}, headers=headers_a).status_code
        == 200
    )

    assert client.get(URL, headers=headers_b).json() == DEFAULT
    row_b = _row(db, customer_b_id)
    assert row_b.location_country_code is None
    assert row_b.explore_location_choice is None
    assert row_b.explore_personalisation_enabled is True


def test_customer_auth_me_has_no_location_keys(client, signed_in):
    _, headers = signed_in
    resp = client.get("/api/v1/customer/auth/me", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    for key in ("location", "location_choice", "personalisation_enabled"):
        assert key not in body
    assert not [k for k in body if k.startswith(("location", "explore"))]


# --- RedisRateLimiter.try_acquire -------------------------------------------------------


async def test_try_acquire_is_non_blocking_and_caps_at_max_calls():
    limiter = RedisRateLimiter(
        key_prefix=f"http_test_try_acquire_{uuid.uuid4().hex}", max_calls=3, window_seconds=60
    )
    try:
        started = time.monotonic()
        results = [await limiter.try_acquire("k") for _ in range(5)]
        assert results == [True, True, True, False, False]
        assert time.monotonic() - started < 2
        assert (await limiter.get_current_usage("k"))["calls"] == 3
        assert await limiter.try_acquire("other") is True  # identifiers are independent
    finally:
        await limiter.reset("k")
        await limiter.reset("other")
        await limiter._redis.aclose()


async def test_try_acquire_frees_a_slot_when_the_window_slides():
    limiter = RedisRateLimiter(
        key_prefix=f"http_test_try_acquire_{uuid.uuid4().hex}", max_calls=2, window_seconds=1
    )
    try:
        assert [await limiter.try_acquire("k") for _ in range(3)] == [True, True, False]
        await asyncio.sleep(1.2)
        assert await limiter.try_acquire("k") is True
    finally:
        await limiter.reset("k")
        await limiter._redis.aclose()
