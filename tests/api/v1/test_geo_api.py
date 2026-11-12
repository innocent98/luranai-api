"""Public geo taxonomy endpoints (contract C1) and the credentialed-CORS acceptance checks."""

import unicodedata

import pytest
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from app.main import app

CACHE_CONTROL = "public, max-age=86400"
ETAG = '"geo-v1"'

DASHBOARD_ORIGIN = "https://dashboard.example.com"
PREVIEW_ORIGIN = "https://luran-dashboard-git-branch-team.vercel.app"


def _folded(name):
    decomposed = unicodedata.normalize("NFKD", name)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.casefold(), name


def _assert_cache_headers(resp):
    assert resp.headers["cache-control"] == CACHE_CONTROL
    assert resp.headers["etag"] == ETAG


# --- countries ---------------------------------------------------------------


def test_countries_shape_order_and_headers(client):
    resp = client.get("/api/v1/geo/countries")
    assert resp.status_code == 200
    _assert_cache_headers(resp)
    body = resp.json()
    assert set(body) == {"version", "countries"}
    assert body["version"] == 1
    countries = body["countries"]
    assert len(countries) == 249
    assert countries[0] == {"code": "NG", "name": "Nigeria", "has_regions": True}
    assert all(set(c) == {"code", "name", "has_regions"} for c in countries)
    assert [c["code"] for c in countries if c["has_regions"]] == ["NG"]
    rest = [c["name"] for c in countries[1:]]
    assert rest == sorted(rest, key=_folded)


def test_countries_if_none_match_returns_304_with_headers_and_empty_body(client):
    resp = client.get("/api/v1/geo/countries", headers={"If-None-Match": ETAG})
    assert resp.status_code == 304
    assert resp.content == b""
    _assert_cache_headers(resp)


def test_countries_stale_etag_returns_full_body(client):
    resp = client.get("/api/v1/geo/countries", headers={"If-None-Match": '"geo-v0"'})
    assert resp.status_code == 200
    _assert_cache_headers(resp)


# --- places ------------------------------------------------------------------


def test_places_regions_for_nigeria(client):
    resp = client.get("/api/v1/geo/places", params={"country": "NG"})
    assert resp.status_code == 200
    _assert_cache_headers(resp)
    body = resp.json()
    assert set(body) == {"version", "country", "regions"}
    assert body["version"] == 1
    assert body["country"] == "NG"
    assert len(body["regions"]) == 37
    assert all(set(r) == {"slug", "name"} for r in body["regions"])
    names = [r["name"] for r in body["regions"]]
    assert names == sorted(names, key=_folded)
    assert {"slug": "lagos", "name": "Lagos"} in body["regions"]


def test_places_country_is_case_insensitive_and_echoes_upper_case(client):
    resp = client.get("/api/v1/geo/places", params={"country": "ng"})
    assert resp.status_code == 200
    assert resp.json()["country"] == "NG"
    assert len(resp.json()["regions"]) == 37


def test_places_country_without_regions_is_empty_list(client):
    resp = client.get("/api/v1/geo/places", params={"country": "GB"})
    assert resp.status_code == 200
    _assert_cache_headers(resp)
    assert resp.json() == {"version": 1, "country": "GB", "regions": []}


def test_places_cities_for_region(client):
    resp = client.get("/api/v1/geo/places", params={"country": "NG", "region": "lagos"})
    assert resp.status_code == 200
    _assert_cache_headers(resp)
    body = resp.json()
    assert set(body) == {"version", "country", "region", "cities"}
    assert body["country"] == "NG"
    assert body["region"] == "lagos"
    assert all(set(c) == {"slug", "name"} for c in body["cities"])
    assert "lagos-island" in {c["slug"] for c in body["cities"]}
    names = [c["name"] for c in body["cities"]]
    assert names == sorted(names, key=_folded)


@pytest.mark.parametrize(
    "params",
    [{"country": "NG"}, {"country": "NG", "region": "lagos"}],
)
def test_places_if_none_match_returns_304_with_headers_and_empty_body(client, params):
    resp = client.get("/api/v1/geo/places", params=params, headers={"If-None-Match": ETAG})
    assert resp.status_code == 304
    assert resp.content == b""
    _assert_cache_headers(resp)


def test_places_invalid_request_with_matching_etag_is_still_422(client):
    resp = client.get(
        "/api/v1/geo/places", params={"country": "ZZ"}, headers={"If-None-Match": ETAG}
    )
    assert resp.status_code == 422


# --- 422 errors --------------------------------------------------------------


def test_places_missing_country_is_fastapi_native(client):
    resp = client.get("/api/v1/geo/places")
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert len(detail) == 1
    assert detail[0]["type"] == "missing"
    assert detail[0]["loc"] == ["query", "country"]
    assert detail[0]["msg"] == "Field required"


def test_places_unknown_country_422(client):
    resp = client.get("/api/v1/geo/places", params={"country": "ZZ"})
    assert resp.status_code == 422
    assert resp.json() == {
        "detail": [
            {"type": "value_error", "loc": ["query", "country"], "msg": "Unknown country code"}
        ]
    }


def test_places_unknown_region_422(client):
    resp = client.get("/api/v1/geo/places", params={"country": "NG", "region": "atlantis"})
    assert resp.status_code == 422
    assert resp.json() == {
        "detail": [
            {
                "type": "value_error",
                "loc": ["query", "region"],
                "msg": "Unknown region for this country",
            }
        ]
    }


def test_places_region_on_country_without_regions_422(client):
    resp = client.get("/api/v1/geo/places", params={"country": "GB", "region": "lagos"})
    assert resp.status_code == 422
    assert resp.json() == {
        "detail": [
            {
                "type": "value_error",
                "loc": ["query", "region"],
                "msg": "This country has no regions",
            }
        ]
    }


# --- auth --------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/geo/countries",
        "/api/v1/geo/places?country=NG",
        "/api/v1/geo/places?country=NG&region=lagos",
    ],
)
def test_geo_endpoints_need_no_authorization(client, path):
    assert "authorization" not in {k.lower() for k in client.headers}
    assert client.get(path).status_code == 200


# --- CORS acceptance (D-E, S16) ----------------------------------------------


def _cors_kwargs() -> dict:
    entry = next(m for m in app.user_middleware if m.cls is CORSMiddleware)
    return dict(entry.kwargs)


def test_cors_config_is_credentialed_with_no_wildcard():
    kwargs = _cors_kwargs()
    assert kwargs["allow_credentials"] is True
    assert "*" not in kwargs["allow_origins"]


@pytest.fixture
def cors_client():
    """The real app wrapped in CORS with a known origin list (the env list is empty in CI)."""
    wrapped = CORSMiddleware(
        app,
        **{**_cors_kwargs(), "allow_origins": [DASHBOARD_ORIGIN, PREVIEW_ORIGIN]},
    )
    with TestClient(wrapped) as test_client:
        yield test_client


@pytest.mark.parametrize("origin", [DASHBOARD_ORIGIN, PREVIEW_ORIGIN])
def test_cors_echoes_a_listed_origin_with_credentials(cors_client, origin):
    resp = cors_client.get("/api/v1/geo/countries", headers={"Origin": origin})
    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == origin
    assert resp.headers["access-control-allow-credentials"] == "true"

    preflight = cors_client.options(
        "/api/v1/geo/countries",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == origin
    assert preflight.headers["access-control-allow-credentials"] == "true"


def test_cors_ignores_an_unlisted_origin(cors_client):
    origin = "https://evil.example.org"
    resp = cors_client.get("/api/v1/geo/countries", headers={"Origin": origin})
    assert resp.status_code == 200
    assert "access-control-allow-origin" not in resp.headers

    preflight = cors_client.options(
        "/api/v1/geo/countries",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in preflight.headers
