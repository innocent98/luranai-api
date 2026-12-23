"""Writes the real response bodies the FE integration guide quotes for forms on a chat-built site (not
collected by CI: the name does not start with `test_`). Run it explicitly against a scratch Postgres:

    poetry run pytest tests/site_builder/capture_bundle_form_intake.py --no-cov -q

It drives the real FastAPI app (routing, auth, validation, encryption, the Postgres schema) end to end:
publish a bundle, submit the way the renderer does, read the owner's inbox. Nothing is mocked. Every
value is a throwaway local placeholder; the site address is replaced by `mama-tolu.sites.test` and the
renderer key by a label. Captures land in `docs/fe-integration-captures/site-bundle-forms/`.
"""

import json
import re
from pathlib import Path

from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    KEY,
    host_of,
    public_api_settings,
)
from tests.site_builder.test_bundle_form_intake import (
    ENQUIRY,
    doc_with,
    live,
    publish,
    save,
    site_with_bundle,
)
from tests.site_builder.conftest import URL

OUT = Path(__file__).resolve().parents[2] / "docs" / "fe-integration-captures" / "site-bundle-forms"
PLACEHOLDER_HOST = "mama-tolu.sites.test"


class Capture:
    def __init__(self, client, site_host_ref: dict) -> None:
        self.client = client
        self.n = 0
        self.ref = site_host_ref  # {"host": ..., "id": ..., "slug": ...}

    def _scrub(self, value):
        text = json.dumps(value, indent=2, ensure_ascii=False)
        for real, shown in (
            (self.ref.get("host", ""), PLACEHOLDER_HOST),
            (self.ref.get("slug", ""), "mama-tolu"),
            (KEY, "<renderer key>"),
        ):
            if real:
                text = text.replace(real, shown)
        return json.loads(text)

    def save(self, name: str, method: str, path: str, response, request_body=None, headers=None):
        self.n += 1
        body = response.json() if response.content else None
        doc = {
            "request": {
                "method": method,
                "path": re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}", "<site id>", path),
                **({"headers": headers} if headers else {}),
                **({"body": request_body} if request_body is not None else {}),
            },
            "response": {"status": response.status_code, "body": body},
        }
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{self.n:02d}-{name}.json").write_text(
            json.dumps(self._scrub(doc), indent=2, ensure_ascii=False) + "\n"
        )


def test_capture_bundle_form_intake(pg_client, db_session):
    for old in OUT.glob("*.json"):
        old.unlink()
    tenant, headers, site = live(pg_client, db_session, doc_with(ENQUIRY))
    cap = Capture(pg_client, {"host": host_of(site), "id": site["id"], "slug": site["slug"]})
    base = f"{URL}/{site['id']}"
    cap.ref["host"] = host_of(site)

    cap.save(
        "publish-again-same-version",
        "POST",
        f"{base}/publish",
        publish(pg_client, headers, site["id"]),
    )
    cap.save(
        "owner-forms-list",
        "GET",
        f"{base}/collections",
        pg_client.get(f"{base}/collections", headers=headers),
    )

    public = f"/api/v1/public/sites/{site['id']}/collections/enquiry/entries"
    sent_headers = {
        "X-Renderer-Key": "<renderer key>",
        "X-Luran-Client-Ip": "203.0.113.7",
        "X-Luran-Host": PLACEHOLDER_HOST,
    }
    real_headers = {
        "X-Renderer-Key": KEY,
        "X-Luran-Client-Ip": "203.0.113.7",
        "X-Luran-Host": host_of(site),
    }

    def post(fields, key="enquiry", ip="203.0.113.7"):
        path = f"/api/v1/public/sites/{site['id']}/collections/{key}/entries"
        body = {"fields": fields, "hp": "", "startedAt": "2026-01-01T00:00:00Z", "page": "/enquiry"}
        return (
            path,
            body,
            pg_client.post(path, json=body, headers={**real_headers, "X-Luran-Client-Ip": ip}),
        )

    sent = {
        "name": "Ada Placeholder",
        "phone": "+2348000000000",
        "email": "ada@example.com",
        "date": "2027-01-15",
        "choice": "Cake",
        "message": "A two tier cake please.",
    }
    path, body, r = post(sent)
    cap.save("public-submit-accepted", "POST", path, r, body, sent_headers)
    path, body, r = post(
        {**sent, "email": "not-an-email", "colour": "red", "choice": "Pizza"}, ip="203.0.113.8"
    )
    cap.save("public-submit-validation-failed", "POST", path, r, body, sent_headers)
    path, body, r = post(sent, key="nosuchform", ip="203.0.113.9")
    cap.save("public-submit-unknown-form", "POST", path, r, body, sent_headers)

    cap.save(
        "owner-inbox", "GET", f"{base}/entries", pg_client.get(f"{base}/entries", headers=headers)
    )
    cap.save(
        "owner-export-csv-first-lines",
        "GET",
        f"{base}/collections/enquiry/export",
        _csv_as_json(pg_client.get(f"{base}/collections/enquiry/export", headers=headers)),
    )

    a = '<luran-form name="enquiry" fields="name,message"></luran-form>'
    b = '<luran-form name="enquiry" fields="name,email"></luran-form>'
    tenant2, headers2, site2 = site_with_bundle(pg_client, db_session, doc_with(a, b))
    r = publish(pg_client, headers2, site2)
    cap.save("publish-refused-same-name-different-fields", "POST", f"{URL}/{site2}/publish", r)

    many = [f'<luran-form name="form{chr(97 + i)}" fields="name"></luran-form>' for i in range(11)]
    _t3, headers3, site3 = site_with_bundle(pg_client, db_session, doc_with(*many))
    cap.save(
        "publish-refused-too-many-forms",
        "POST",
        f"{URL}/{site3}/publish",
        publish(pg_client, headers3, site3),
    )

    assert len(list(OUT.glob("*.json"))) == cap.n


class _Text:
    """A text response shown as JSON: the status and the first lines of the file."""

    def __init__(self, r) -> None:
        self.status_code = r.status_code
        self.content = b"x"
        self._body = {
            "content_type": r.headers.get("content-type"),
            "first_lines": r.text.splitlines()[:3],
        }

    def json(self):
        return self._body


def _csv_as_json(r):
    return _Text(r)
