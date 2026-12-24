"""Capture REAL responses of `POST /api/v1/sites/{id}/publish` on a BUNDLE site with the QA gate on.

Writes `docs/fe-integration-captures/site-chat/55-*.json` to `61-*.json`. Every body quoted in
`docs/fe-integration-guide-site-chat.md` section 4b is copied from these files; re-run to re-derive them.
It touches only its own files (the other captures come from `scripts/capture_site_chat.py`).

Local, throwaway infrastructure only (never staging or production): a Postgres with the schema and the
seeded plans (what the test suite uses) and a spare Redis on localhost. The API runs in THIS process on a
loopback port (uvicorn in a thread) and is driven over real HTTP, with the dashboard's cookie.

    source <env with DATABASE_URL, REDIS_URL, ENCRYPTION_KEY, SECRET_KEY ...>
    python scripts/capture_site_qa_gate.py

WHAT IS REAL AND WHAT IS NOT (every capture says which in its `note`):
* routing, auth, the database, the bundle storage, the publish endpoint, the preview-link signing, the
  real `HttpQaGate` client (over a real HTTP socket to the stub, with its `Authorization` header, request
  body, retry and fail-closed rules) and `qa.require_pass` are the shipped code;
* the QA WORKER is a **local stub**: a tiny HTTP server that answers `POST /qa` the way luran-sites
  `docs/qa/service.md` says (Bearer auth, 200 with a `QaReport`). The reports it serves are the worker's
  OWN reports, copied unchanged from luran-sites `docs/evidence/bundle-qa/` (`seeded-csp`,
  `seeded-overflow`, `seeded-unfilled-slot`: bundle sites with a deliberate defect, judged by the real
  worker in headless Chromium). The stub does NOT render anything: no Chromium, no renderer, no draft
  preview token redemption. Whether the real worker accepts our preview link is the luran-sites
  `qa-draft-live` check, not this script;
* "the worker is down" is a real refused connection (a port nothing listens on);
* the plan numbers are the provisional ones from `plan_catalog.py`;
* the run is isolated from whatever environment was sourced (`scripts/_capture_local.py`): `ENVIRONMENT=test`,
  a placeholder `SITE_PARTS_HASH`, no renderer URL. Without that, a staging env made the first publish (55)
  answer 503 `parts_runtime_unavailable` and the run stopped there.
"""

# ruff: noqa: N806
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts._capture_local import PLACEHOLDER_PARTS_HASH, isolate  # noqa: E402

OUT = ROOT / "docs" / "fe-integration-captures" / "site-chat"
REPORTS = ROOT / "tests" / "site_builder" / "fixtures" / "qa_worker"
COOKIE_PLACEHOLDER = "access_token=<placeholder-jwt>"
STUB_TOKEN = "capture-stub-" + "q" * 32  # a throwaway secret for the stub on loopback


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from app.core.config import settings
    from app.db.models.site import VersionAuthor, VersionSource
    from app.db.models.user import UserRole
    from app.db.session import SessionLocal
    from app.main import app
    from app.site_builder import qa
    from app.site_builder.service import SiteService
    from tests.entitlements.helpers import make_tenant, make_user
    from tests.site_builder.bundle_helpers import bundle as make_bundle

    assert os.environ.get("REDIS_URL", "").startswith("redis://localhost"), "local Redis only"
    for change in isolate(settings):
        print("note:", change, flush=True)
    settings.SITE_BUILDER_ENABLED = True
    settings.SITES_BASE_DOMAIN = "sites.example.test"  # a fake domain: nothing is fetched
    settings.SITE_PREVIEW_PRIVATE_KEY = (
        Ed25519PrivateKey.generate()
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        .decode()
    )  # a throwaway key made for this run
    settings.SITE_QA_GATE = "enforce"
    settings.SITE_QA_TOKEN = STUB_TOKEN

    OUT.mkdir(parents=True, exist_ok=True)
    for old in list(OUT.glob("5[5-9]-publish-*.json")) + list(OUT.glob("6[0-1]-publish-*.json")):
        old.unlink()

    # --- the stub QA worker (a real HTTP server; the reports are the worker's own) -----------------

    reports = {
        name: json.loads((REPORTS / f"bundle-seeded-{name}.json").read_text())
        for name in ("csp", "overflow", "unfilled-slot")
    }
    stub_state = {"report": "unfilled-slot", "calls": []}

    class Stub(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:  # silence
            pass

        def do_POST(self) -> None:  # noqa: N802 - the http.server name
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if self.path != "/qa" or self.headers.get("Authorization") != f"Bearer {STUB_TOKEN}":
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b'{"error":"unauthorized"}')
                return
            stub_state["calls"].append(body)
            payload = json.dumps(reports[stub_state["report"]]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    stub_port = _free_port()
    stub = HTTPServer(("127.0.0.1", stub_port), Stub)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    settings.SITE_QA_URL = f"http://127.0.0.1:{stub_port}"  # `http` is allowed only in dev/test

    # --- the live API --------------------------------------------------------------------------------

    import uvicorn

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    http = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=120)
    for _ in range(100):
        try:
            http.get("/health")
            break
        except httpx.HTTPError:
            time.sleep(0.2)

    db = SessionLocal()

    def tenant_of(tier="professional"):
        tenant = make_tenant(db, tier)
        user, headers = make_user(db, tenant, UserRole.TENANT_ADMIN)
        return tenant, user, headers["Authorization"].split(" ", 1)[1]

    def bundle_site(who, name="Ada's Kitchen"):
        """A real site with a real saved bundle draft (two pages, one empty picture spot)."""
        r = http.post("/api/v1/sites", json={"name": name}, cookies={"access_token": who[2]})
        assert r.status_code == 201, r.text
        site = r.json()["data"]
        doc = make_bundle()
        doc["pages"][0]["sections"][0]["html"] = (
            "<h1>Ada's Kitchen</h1><p>Home cooking in Lagos.</p>"
            '<img data-slot="chef-portrait" alt="">'
        )
        doc["pages"].append(
            {
                "path": "/menu",
                "title": "Menu",
                "description": "What we cook.",
                "sections": [{"id": "dishes", "html": "<h2>Jollof rice and puff puff</h2>"}],
            }
        )
        SiteService(db).save_bundle_version(
            who[0].id,
            uuid.UUID(site["id"]),
            doc,
            author_type=VersionAuthor.AI,
            source=VersionSource.GENERATE,
            base_version_id=None,
        )
        db.commit()
        return site

    def cap(name, who, site_id, *, note):
        path = f"/api/v1/sites/{site_id}/publish"
        r = http.post(path, cookies={"access_token": who[2]})
        payload = {"status": r.status_code, "body": r.json()}
        extra = {k: v for k, v in r.headers.items() if k.lower() == "retry-after"}
        if extra:
            payload["headers"] = extra
        (OUT / f"{name}.json").write_text(
            json.dumps(
                {
                    "scenario": name,
                    "note": note,
                    "request": {
                        "method": "POST",
                        "path": path,
                        "headers": {"Cookie": COOKIE_PLACEHOLDER},
                    },
                    "response": payload,
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n"
        )
        print(f"{name:55s} {r.status_code}", flush=True)
        return r

    stub_note = (
        "The QA worker is a LOCAL STUB serving a report copied unchanged from luran-sites "
        "`docs/evidence/bundle-qa/{report}.json` (the real worker's own output for a bundle site with a "
        "deliberate defect). Everything else is the shipped API and the real `HttpQaGate` over a real HTTP socket."
    )

    # 55: a warning does not block --------------------------------------------------------------
    who = tenant_of()
    site = bundle_site(who)
    stub_state["report"] = "unfilled-slot"
    r = cap(
        "55-publish-with-warnings",
        who,
        site["id"],
        note=stub_note.format(report="seeded-unfilled-slot")
        + " One warning (an empty picture spot), no errors: the site goes live and the warning rides along.",
    )
    assert r.status_code == 200 and r.json()["quality_check"]["warnings"] == 1

    # 56: a CSP violation blocks ------------------------------------------------------------------
    who = tenant_of()
    site = bundle_site(who)
    stub_state["report"] = "csp"
    r = cap(
        "56-publish-qa-blocked-csp",
        who,
        site["id"],
        note=stub_note.format(report="seeded-csp")
        + " Two blocked loads (a picture and a fetch from another website) on three pages: publish refused.",
    )
    assert r.status_code == 422

    # 57: an overflow blocks and names the element -------------------------------------------------
    who = tenant_of()
    site = bundle_site(who)
    stub_state["report"] = "overflow"
    r = cap(
        "57-publish-qa-blocked-overflow",
        who,
        site["id"],
        note=stub_note.format(report="seeded-overflow")
        + " A promo banner wider than a phone: the finding names the section and the element.",
    )
    assert r.status_code == 422

    # 58: the worker is unreachable ----------------------------------------------------------------
    who = tenant_of()
    site = bundle_site(who)
    settings.SITE_QA_URL = (
        f"http://127.0.0.1:{_free_port()}"  # nothing listens here: a refused connection
    )
    r = cap(
        "58-publish-qa-unavailable",
        who,
        site["id"],
        note="The worker is not running (a real refused connection). The API retries once, then fails "
        "closed: nothing is published and the answer says it is safe to try again.",
    )
    assert r.status_code == 503
    settings.SITE_QA_URL = f"http://127.0.0.1:{stub_port}"

    # 59: gate off ------------------------------------------------------------------------------------
    who = tenant_of()
    site = bundle_site(who)
    settings.SITE_QA_GATE = "off"
    r = cap(
        "59-publish-qa-not-run",
        who,
        site["id"],
        note="`SITE_QA_GATE=off` (the default until the QA worker is deployed; staging only): no check "
        "ran, the slot says `not_run`.",
    )
    assert r.status_code == 200
    settings.SITE_QA_GATE = "enforce"

    # 60: another tenant's site ------------------------------------------------------------------------
    owner = tenant_of()
    site = bundle_site(owner)
    other = tenant_of()
    calls_before = len(stub_state["calls"])
    stub_state["report"] = "csp"
    r = cap(
        "60-publish-cross-tenant",
        other,
        site["id"],
        note="Tenant B publishes tenant A's site id: 404 exactly like a missing site, and the QA worker is "
        "never called.",
    )
    assert r.status_code == 404 and len(stub_state["calls"]) == calls_before

    # 61: a deployed environment that cannot say which parts runtime to pin ------------------------------
    who = tenant_of()
    site = bundle_site(who)
    settings.SITE_QA_GATE = (
        "off"  # `http` stubs are refused outside dev and test; this capture is not about QA
    )
    settings.ENVIRONMENT = "production"
    settings.SITE_PARTS_HASH = ""
    settings.SITE_RENDERER_REVALIDATE_URL = (
        f"http://127.0.0.1:{_free_port()}/api/revalidate"  # a renderer that is not there: refused
    )
    try:
        r = cap(
            "61-publish-parts-runtime-unavailable",
            who,
            site["id"],
            note="A deployed environment (`ENVIRONMENT=production`) with no `SITE_PARTS_HASH` whose renderer cannot "
            "be reached (a real refused connection), so the API cannot tell which parts runtime to pin on the "
            "published site. It refuses and publishes nothing, rather than pin a site to a runtime nobody "
            "confirmed. The answer carries no `retryable` flag and no `Retry-After`. Not the owner's doing: the "
            "operator fixes it.",
        )
    finally:
        settings.ENVIRONMENT = "test"
        settings.SITE_PARTS_HASH = PLACEHOLDER_PARTS_HASH
        settings.SITE_RENDERER_REVALIDATE_URL = ""
        settings.SITE_QA_GATE = "enforce"
    assert r.status_code == 503 and r.json()["code"] == "parts_runtime_unavailable"

    qa.set_gate(None)
    print(f"wrote {OUT}", flush=True)
    os._exit(0)  # the uvicorn and stub threads are daemons; do not wait on them


if __name__ == "__main__":
    main()
