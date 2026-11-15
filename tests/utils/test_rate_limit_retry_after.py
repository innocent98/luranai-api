"""A 429 must carry `Retry-After`, and CORS must expose it so the browser can read it."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from app.main import app as real_app
from app.utils.http_rate_limiter import (
    _rate_limit_exceeded,
    check_rate_limit,
    create_rate_limit_dependency,
)

ORIGIN = "https://dashboard.example.com"


def _limiter(max_calls: int = 10, window_seconds: int = 3600, calls: int = 10):
    return SimpleNamespace(
        max_calls=max_calls,
        window_seconds=window_seconds,
        get_current_usage=AsyncMock(return_value={"calls": calls}),
        acquire=AsyncMock(),
    )


def _request():
    return SimpleNamespace(client=SimpleNamespace(host="203.0.113.7"), state=SimpleNamespace())


@pytest.mark.asyncio
async def test_ip_limiter_429_has_retry_after_header_and_body_seconds():
    with pytest.raises(HTTPException) as exc:
        await check_rate_limit(_request(), _limiter(window_seconds=3600))
    assert exc.value.status_code == 429
    assert exc.value.headers == {"Retry-After": "3600"}
    assert exc.value.detail["retry_after_seconds"] == 3600


def test_identifier_limiter_429_has_retry_after_header():
    exc = _rate_limit_exceeded(_limiter(window_seconds=60))
    assert exc.status_code == 429
    assert exc.headers == {"Retry-After": "60"}


def test_cors_exposes_retry_after_to_the_browser():
    entry = next(m for m in real_app.user_middleware if m.cls is CORSMiddleware)
    kwargs = {**entry.kwargs, "allow_origins": [ORIGIN]}
    assert "Retry-After" in kwargs["expose_headers"]

    limiter = _limiter(window_seconds=1800)
    dependency = create_rate_limit_dependency(limiter, "ip")
    probe = FastAPI()

    @probe.post("/limited")
    async def limited(_: None = __import__("fastapi").Depends(dependency)):
        return {"ok": True}

    wrapped = CORSMiddleware(probe, **kwargs)
    with TestClient(wrapped) as client:
        resp = client.post("/limited", headers={"Origin": ORIGIN})
    assert resp.status_code == 429
    assert resp.headers["retry-after"] == "1800"
    assert resp.headers["access-control-allow-origin"] == ORIGIN
    exposed = [h.strip().lower() for h in resp.headers["access-control-expose-headers"].split(",")]
    assert "retry-after" in exposed
