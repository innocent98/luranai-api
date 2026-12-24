"""Writes the real response bodies the FE integration guide quotes for the live data of a chat-built
site's parts (not collected by CI: the name does not start with `test_`). Run it explicitly against a
scratch Postgres:

    poetry run pytest tests/site_builder/capture_bundle_live_data.py --no-cov -q

It drives the real FastAPI app (routing, auth, validation, the Postgres schema) end to end: publish a
bundle, read what the renderer reads, let the owner fill in the company profile, read it again. Nothing
is mocked except the WhatsApp pairing (the sidecar), which is a row written the way a completed pairing
writes it. Every value is a throwaway placeholder; the site address is replaced by `mama-tolu.sites.test`,
the renderer key by a label, the tenant id and the chat key by labels. Two things are trimmed, and the
captures say so: the `bundle` document (long, documented by the bundle guide) is replaced by a one-line
marker, and the owner's `PUT /tenant` answer is cut to the two fields it changed.
Captures land in `docs/fe-integration-captures/site-bundle-live-data/`.
"""

import json
import re
from pathlib import Path

from app.db.models.site import Site
from tests.site_builder.conftest import URL
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    KEY,
    host_of,
    public_api_settings,
    renderer,
)
from tests.site_builder.test_bundle_live_data import (
    ADDRESS,
    HOURS,
    PARTS_PAGE,
    connect,
    doc_with_parts,
    live,
)
from tests.site_builder.public_helpers import by_host
from tests.site_builder.test_bundle_form_intake import save

OUT = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "fe-integration-captures"
    / "site-bundle-live-data"
)
PLACEHOLDER_HOST = "mama-tolu.sites.test"
TRIMMED = "<the bundle document: see fe-integration-guide-site-bundles.md>"


class Capture:
    def __init__(self, refs: dict[str, str]) -> None:
        self.n = 0
        self.refs = refs  # real value -> label

    def _scrub(self, value):
        text = json.dumps(value, indent=2, ensure_ascii=False)
        for real, shown in self.refs.items():
            if real:
                text = text.replace(real, shown)
        return json.loads(re.sub(r"pk_live_[A-Za-z0-9_-]{8,}", "pk_live_<placeholder>", text))

    def save(self, name, method, path, response, request_body=None, headers=None, keep=None):
        self.n += 1
        body = response.json() if response.content else None
        if isinstance(body, dict) and isinstance(body.get("bundle"), dict):
            body = {**body, "bundle": TRIMMED}
        if keep is not None and isinstance(body, dict):
            body = {k: body[k] for k in keep}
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


def test_capture_bundle_live_data(pg_client, db_session):
    for old in OUT.glob("*.json"):
        old.unlink()
    tenant, headers, site = live(pg_client, db_session, doc_with_parts())
    row = db_session.get(Site, site["id"])
    cap = Capture(
        {
            host_of(site): PLACEHOLDER_HOST,
            site["slug"]: "mama-tolu",
            KEY: "<renderer key>",
            str(tenant.id): "<tenant id>",
            row.chat_public_key: "pk_live_<placeholder>",
        }
    )
    sent = {"X-Renderer-Key": "<renderer key>"}
    host_path = f"/api/v1/public/sites/by-host?host={PLACEHOLDER_HOST}"

    cap.save(
        "by-host-published-owner-has-given-nothing",
        "GET",
        host_path,
        by_host(pg_client, host_of(site)),
        headers=sent,
    )

    put = pg_client.put(
        "/api/v1/tenant",
        json={"business_address": ADDRESS, "support_hours": HOURS},
        headers=headers,
    )
    cap.save(
        "owner-sets-address-and-hours",
        "PUT",
        "/api/v1/tenant",
        put,
        {"business_address": ADDRESS, "support_hours": HOURS},
        keep=["business_address", "support_hours"],
    )
    connect(db_session, tenant)  # the pairing the WhatsApp sidecar completes
    cap.save(
        "by-host-published-owner-has-linked-whatsapp-and-set-profile",
        "GET",
        host_path,
        by_host(pg_client, host_of(site)),
        headers=sent,
    )

    _t2, _h2, plain = live(pg_client, db_session, doc_with_parts("<p>No parts on this site.</p>"))
    connect(db_session, tenant)
    cap2 = Capture({**cap.refs, host_of(plain): PLACEHOLDER_HOST, plain["slug"]: "mama-tolu"})
    cap2.n = cap.n
    cap2.save(
        "by-host-published-site-that-places-no-parts",
        "GET",
        host_path,
        by_host(pg_client, host_of(plain)),
        headers=sent,
    )
    cap.n = cap2.n

    save(db_session, tenant, site["id"], doc_with_parts(PARTS_PAGE))
    draft_id = db_session.get(Site, site["id"]).draft_version_id
    version_path = f"/api/v1/public/sites/{site['id']}/versions/{draft_id}"
    cap.save(
        "draft-preview-version",
        "GET",
        version_path.replace(str(draft_id), "<version id>"),
        pg_client.get(version_path, headers=renderer()),
        headers=sent,
    )
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).status_code == 200
    cap.save(
        "by-host-after-unpublish",
        "GET",
        host_path,
        by_host(pg_client, host_of(site)),
        headers=sent,
    )
    assert len(list(OUT.glob("*.json"))) == cap.n
