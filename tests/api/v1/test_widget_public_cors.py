"""The embedded widget must work on ANY customer website.

The loader runs on the business's own site and calls GET /api/v1/widget/public/config/{tenant_id}
with an X-API-Key header. That header makes the browser send a CORS preflight first. Before this
fix the API answered that preflight only for origins in BACKEND_CORS_ORIGINS (a fixed server list),
so the widget could not start on a new customer's site until we edited server config by hand.

Public widget routes are protected by the public API key, not by cookies, so they answer every
origin with `Access-Control-Allow-Origin: *` and never allow credentials. Every other route keeps
the strict credentialed allowlist.
"""

from types import SimpleNamespace
from unittest.mock import patch

from tests.api.v1 import test_chat_image_send as img

CUSTOMER_SITE = "https://shop.example-customer.com"
PUBLIC_CONFIG = "/api/v1/widget/public/config/{tid}"


def _preflight(client, path, origin=CUSTOMER_SITE, headers="x-api-key,content-type"):
    return client.options(
        path,
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": headers,
        },
    )


def test_preflight_from_any_customer_site_is_allowed(client, db):
    _, tid = img._session(db)
    r = _preflight(client, PUBLIC_CONFIG.format(tid=tid))
    assert r.status_code == 200, r.text
    assert r.headers["access-control-allow-origin"] == "*"
    allowed = r.headers["access-control-allow-headers"].lower()
    assert "x-api-key" in allowed and "content-type" in allowed and "x-visitor-id" in allowed
    assert "GET" in r.headers["access-control-allow-methods"]
    # Public routes never allow credentials (cookies), so "*" is safe.
    assert "access-control-allow-credentials" not in r.headers


def test_config_response_is_readable_from_any_customer_site(client, db):
    _, tid = img._session(db)
    key = SimpleNamespace(tenant_id=tid)
    with patch("app.api.v1.endpoints.widget.APIKeyService.verify_api_key", return_value=key):
        r = client.get(
            PUBLIC_CONFIG.format(tid=tid),
            headers={"Origin": CUSTOMER_SITE, "X-API-Key": "pk_live_test"},
        )
    assert r.status_code == 200, r.text
    assert r.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in r.headers


def test_an_allowlisted_origin_also_gets_the_public_headers(client, db):
    """Our own sites (in BACKEND_CORS_ORIGINS) get the same uncredentialed answer on public routes."""
    _, tid = img._session(db)
    with patch("app.core.config.settings.BACKEND_CORS_ORIGINS", ["https://www.luranai.com"]):
        r = _preflight(client, PUBLIC_CONFIG.format(tid=tid), origin="https://www.luranai.com")
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in r.headers


def test_the_key_still_protects_the_route(client, db):
    """Opening CORS does not open the data: a bad key is still refused, and the browser can read why."""
    _, tid = img._session(db)
    with patch("app.api.v1.endpoints.widget.APIKeyService.verify_api_key", return_value=None):
        r = client.get(
            PUBLIC_CONFIG.format(tid=tid),
            headers={"Origin": CUSTOMER_SITE, "X-API-Key": "pk_live_wrong"},
        )
    assert r.status_code == 401
    assert r.headers["access-control-allow-origin"] == "*"


def test_private_routes_keep_the_strict_allowlist(client):
    """A dashboard route called from a random site is still refused at preflight."""
    r = _preflight(client, "/api/v1/widget/config", headers="content-type,authorization")
    assert r.status_code == 400
    assert "access-control-allow-origin" not in r.headers


def test_a_lookalike_path_is_not_treated_as_public(client):
    r = _preflight(client, "/api/v1/widget/publicity/config")
    assert r.headers.get("access-control-allow-origin") != "*"
