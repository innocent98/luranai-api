"""Shared recorder for the `capture_guide_gaps_b_*` scripts (not collected by CI).

A capture file holds one real exchange with the app (routing, auth, Postgres), in the same shape the
other capture folders use. Everything key-shaped is replaced by a placeholder before writing.
"""

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs" / "fe-integration-captures"

_KEEP = ("etag", "cache-control", "vary", "retry-after", "content-type")
_SHOW = {
    "authorization": ("Authorization", "<jwt-placeholder>"),
    "x-renderer-key": ("X-Renderer-Key", "<renderer-key-placeholder>"),
    "x-api-key": ("X-API-Key", "pk_live_<throwaway-local-key>"),
    "x-luran-client-ip": ("X-Luran-Client-Ip", None),
    "x-luran-host": ("X-Luran-Host", None),
    "idempotency-key": ("Idempotency-Key", None),
}


def ago(**kw) -> datetime:
    return datetime.now(UTC) - timedelta(**kw)


def redact(text: str) -> str:
    text = re.sub(r"pk_live_(?!<)[A-Za-z0-9_-]+", "pk_live_<throwaway-local-key>", text)
    return re.sub(r"eyJ[A-Za-z0-9_.-]{20,}", "<jwt-placeholder>", text)


def _shorten(value):
    if isinstance(value, dict):
        return {k: _shorten(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_shorten(v) for v in value]
    if isinstance(value, str) and len(value) > 600:
        return f"<{len(value)} characters>"
    return value


class Recorder:
    def __init__(self, folder: str) -> None:
        self.out = DOCS / folder

    def data(self, name: str, note: str, payload) -> None:
        """A non-HTTP observation (rows read from the database, what the renderer stub received)."""
        doc = {"scenario": name, "note": note, "data": payload}
        (self.out / f"{name}.json").write_text(
            redact(json.dumps(doc, indent=2, ensure_ascii=False, default=str)) + "\n"
        )

    def __call__(self, name: str, response, note: str = "", *, edge_key: bool = False):
        request = response.request
        headers = {}
        for raw, (label, shown) in _SHOW.items():
            if raw in request.headers:
                headers[label] = shown or request.headers[raw]
        if edge_key and "Authorization" in headers:
            headers["Authorization"] = "Bearer <edge-key-placeholder>"
        path = request.url.path
        if request.url.query:
            path += "?" + request.url.query.decode()
        sent = {"method": request.method, "path": path, "headers": headers}
        if request.content:
            sent["body"] = _shorten(json.loads(request.content))
        try:
            body = response.json() if response.content else None
        except ValueError:
            body = response.text
        doc = {
            "scenario": name,
            "note": note,
            "request": sent,
            "response": {
                "status": response.status_code,
                "headers": {k: v for k, v in response.headers.items() if k in _KEEP},
                "body": _shorten(body),
            },
        }
        (self.out / f"{name}.json").write_text(
            redact(json.dumps(doc, indent=2, ensure_ascii=False)) + "\n"
        )
        return response
