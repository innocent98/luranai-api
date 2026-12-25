"""Capture REAL responses of the chat-first Site Builder API (stream S4) from a running app.

Writes docs/fe-integration-captures/site-chat/. Every body quoted in docs/fe-integration-guide-site-chat.md
is copied from these files; re-run to re-derive them.

Local, throwaway infrastructure only (never staging or production): a Postgres with the schema and the
seeded plans (what the test suite uses) and a spare Redis. The API runs in THIS process on a loopback
port (uvicorn in a thread) and is driven over real HTTP.

    source <env with DATABASE_URL, REDIS_URL, ENCRYPTION_KEY, SECRET_KEY ...>
    python scripts/capture_site_chat.py

WHAT IS REAL AND WHAT IS NOT (every capture says which in its `note`):
* routing, auth, the database, the ledger, Redis streams and the SSE endpoint are the real code;
* the generation ENGINE (stream S3, now the shipped default) needs a model and a queue worker, and this run has
  neither. Stand-ins are installed through the `JobRunner` seam: `HoldingRunner` (accepts a job and never
  finishes it, to capture "in progress") and `ScriptedRunner` (plays the contract's events and saves a real
  bundle version through the real storage; its text and sections are scripted, not model output). The
  test-only `UnavailableRunner` is installed for the `engine_unavailable` captures (the outcome of a job
  whose engine could not be started). Several `note` strings below still say "stream S3 is not built yet":
  they predate its merge and are kept so the committed captures stay exactly what this script writes.
* the run is isolated from whatever environment was sourced (`scripts/_capture_local.py`): it forces
  `ENVIRONMENT=test`, a placeholder `SITE_PARTS_HASH`, and no renderer URL, so it behaves the same from a
  staging env file and can never call a real renderer.
* Cloudinary and the image model are stubbed (`stub: true` in the notes): no network call is made.
* the plan numbers and credit prices are the ones in `plan_catalog.py` (the owner's, 2026-12-23).
"""

# ruff: noqa: N806
from __future__ import annotations

import io
import json
import os
import re
import socket
import sys
import threading
import time
import uuid
from decimal import Decimal
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts._capture_local import isolate  # noqa: E402

OUT = ROOT / "docs" / "fe-integration-captures" / "site-chat"
P = "/api/v1/projects"
COOKIE_PLACEHOLDER = "access_token=<placeholder-jwt>"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    from PIL import Image

    from app.core.config import settings
    from app.db.models.site import (
        SiteGenerationJob,
        VersionAuthor,
        VersionSource,
    )
    from app.db.models.tenant import TenantCapabilities
    from app.db.models.user import UserRole
    from app.db.session import SessionLocal
    from app.main import app
    from app.site_builder import ledger
    from app.site_builder.chat import events, images
    from app.site_builder.chat.images import GeneratedImage
    from app.site_builder.chat.runner import UnavailableRunner, set_runner
    from app.site_builder.chat.sink import sink_for
    from app.site_builder.service import SiteService
    from app.utils.cloudinary_client import cloudinary_manager
    from tests.entitlements.helpers import make_tenant, make_user
    from tests.site_builder.bundle_helpers import bundle as make_bundle

    assert os.environ.get("REDIS_URL", "").startswith("redis://localhost"), "local Redis only"
    for change in isolate(settings):
        print("note:", change, flush=True)
    settings.SITE_BUILDER_ENABLED = True
    settings.SITES_BASE_DOMAIN = "sites.example.test"  # a fake domain: nothing is fetched
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    settings.SITE_PREVIEW_PRIVATE_KEY = (
        Ed25519PrivateKey.generate()
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        .decode()
    )  # a throwaway key made for this run
    settings.SITE_AI_IMAGES_ENABLED = False

    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.json"):
        old.unlink()

    # --- stand-ins -----------------------------------------------------------------------------

    def fake_upload(self, data, tenant_id, site_id, *, generated=False):
        name = uuid.uuid4().hex[:12]
        kind = "generated" if generated else "uploads"
        return {
            "url": f"https://res.cloudinary.com/demo/image/upload/luran/sites/{tenant_id}/{site_id}/{kind}/{name}.jpg",
            "public_id": f"luran/sites/{tenant_id}/{site_id}/{kind}/{name}",
            "width": 1600,
            "height": 900,
            "bytes": len(data),
        }, None

    cloudinary_manager.__class__.upload_site_image = fake_upload  # type: ignore[method-assign]

    class FakeImages:
        def generate(self, prompt: str) -> GeneratedImage:
            buf = io.BytesIO()
            Image.new("RGB", (64, 36), "tan").save(buf, "PNG")
            return GeneratedImage(buf.getvalue(), Decimal("0.04"), "stub", "stub-image-1")

    images.set_image_client(FakeImages())

    def html_for(version: int) -> dict:
        doc = make_bundle()
        hero = (
            f"<h1>Ada's Kitchen</h1><p>Home cooking in Lagos (build {version}).</p>"
            '<img data-slot="hero" alt="">'
        )
        doc["pages"][0]["sections"][0]["html"] = hero
        doc["pages"].append(
            {
                "path": "/menu",
                "title": "Menu",
                "description": "What we cook.",
                "sections": [{"id": "dishes", "html": "<h2>Jollof rice and puff puff</h2>"}],
            }
        )
        return doc

    class HoldingRunner:
        is_stub = False

        def __init__(self) -> None:
            self.held: list = []

        def submit(self, job, sink) -> None:
            self.held.append(job)

    def play(job, sink=None) -> None:
        """The scripted engine for one job: contract events, a real saved version, a real ledger close."""
        sink = sink or sink_for(job)
        with sink.session() as db:
            row = db.get(SiteGenerationJob, job.job_id)
            ledger.mark_running(db, row)
            db.commit()
        if job.kind == "generate":
            sink.emit(
                {
                    "type": "design_direction",
                    "palette": ["#fff7ed", "#9a3412", "#1c1917"],
                    "fonts": ["Fraunces", "Inter"],
                    "pages": ["/"],
                    "tone": "warm and homely",
                }
            )
        sink.emit({"type": "message_delta", "text": "Working on your site. "})
        sink.emit({"type": "section_ready", "page": "/", "id": "hero"})
        with sink.session() as db:
            sites = SiteService(db)
            site = sites.get(job.tenant_id, job.site_id)
            number = (site.last_version_no or 0) + 1
            saved = sites.save_bundle_version(
                job.tenant_id,
                job.site_id,
                html_for(number),
                author_type=VersionAuthor.AI,
                source=VersionSource.GENERATE if job.kind == "generate" else VersionSource.EDIT,
                base_version_id=site.draft_version_id,
                author_user_id=job.user_id,
                summary=(
                    "Scripted capture build" if job.kind == "generate" else "Scripted capture edit"
                ),
                message_id=job.message_id,
            )
            row = db.get(SiteGenerationJob, job.job_id)
            ledger.record_success(
                db,
                row,
                provider="scripted",
                model="scripted",
                input_tokens=0,
                output_tokens=0,
                reasoning_tokens=0,
                cost_usd=Decimal("0.02"),
                latency_ms=40,
                result_version_id=saved.id,
            )
            db.commit()
            from app.site_builder import usage

            spent = usage.credits_spent(db, job.tenant_id)
            from app.services.entitlements import get_entitlements_for_tenant_id

            allowance = get_entitlements_for_tenant_id(db, job.tenant_id).limit("site_credits")
            version_id, version_no = saved.id, saved.version_no
        sink.emit({"type": "version_saved", "version_id": str(version_id), "number": version_no})
        sink.emit(
            {
                "type": "credits",
                "spent": spent,
                "remaining": None if allowance is None else max(0, allowance - spent),
            }
        )
        sink.finish_ok(text="Your website is ready. Tell me what to change.", version_id=version_id)

    class ScriptedRunner:
        is_stub = False

        def submit(self, job, sink) -> None:
            play(job, sink)

    holding = HoldingRunner()

    # --- seed tenants ----------------------------------------------------------------------------

    db = SessionLocal()

    def tenant_of(tier, role=UserRole.TENANT_ADMIN):
        tenant = make_tenant(db, tier)
        user, headers = make_user(db, tenant, role)
        token = headers["Authorization"].split(" ", 1)[1]
        return tenant, user, token

    A = tenant_of("professional")
    B = tenant_of("professional")
    agent_tenant = tenant_of("professional", UserRole.SUPPORT_AGENT)
    F = tenant_of("free")
    X = tenant_of("professional")  # allowance forced to 1 credit
    N = tenant_of("professional")  # no website builder (max_sites 0)
    E = tenant_of("enterprise")
    L = tenant_of("professional")  # 1 AI picture per month

    def override(tenant, **values):
        caps = db.query(TenantCapabilities).filter_by(tenant_id=tenant.id).one()
        for key, value in values.items():
            setattr(caps, key, value)
        caps.override_flags = {**(caps.override_flags or {}), **{k: True for k in values}}
        db.commit()

    override(X[0], max_site_credits_per_month=1)
    override(N[0], max_sites=0)
    override(L[0], max_site_ai_images_per_month=1)

    # --- the live server -------------------------------------------------------------------------

    import uvicorn

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    http = httpx.Client(base_url=base, timeout=60)
    for _ in range(100):
        try:
            http.get("/health")
            break
        except httpx.HTTPError:
            time.sleep(0.2)

    # --- capture helpers -------------------------------------------------------------------------

    def cap(
        name,
        method,
        path,
        *,
        who=None,
        json_body=None,
        headers=None,
        files=None,
        note="",
        stream=False,
    ):
        sent = dict(headers or {})
        cookies = {"access_token": who[2]} if who else {}
        shown = {**({"Cookie": COOKIE_PLACEHOLDER} if who else {}), **sent}
        if stream:
            with http.stream("GET", path, headers=sent, cookies=cookies, timeout=30) as r:
                text = r.read().decode()
                status, ctype = r.status_code, r.headers.get("content-type")
            payload = {"status": status, "content_type": ctype, "stream": text}
            request = {"method": method, "path": path, "headers": shown}
        else:
            r = http.request(
                method, path, headers=sent, cookies=cookies, json=json_body, files=files
            )
            try:
                body = r.json() if r.content else None
            except ValueError:
                body = r.text
            if isinstance(body, dict) and "pt=" in json.dumps(body):
                # a signed preview link: keep its shape, never publish a token (signed with a throwaway key)
                body = json.loads(
                    re.sub(r"pt=[A-Za-z0-9_.-]+", "pt=<redacted-token>", json.dumps(body))
                )
            payload = {"status": r.status_code, "body": body}
            extra = {k: v for k, v in r.headers.items() if k.lower() == "retry-after"}
            if extra:
                payload["headers"] = extra
            request = {"method": method, "path": path, "headers": shown}
            if json_body is not None:
                request["body"] = json_body
            if files:
                request["multipart"] = {
                    k: f"<{v[0]}, {v[2]}, {len(v[1])} bytes>" for k, v in files.items()
                }
        (OUT / f"{name}.json").write_text(
            json.dumps(
                {"scenario": name, "note": note, "request": request, "response": payload},
                indent=2,
                ensure_ascii=False,
            )
            + "\n"
        )
        print(f"{name:55s} {payload['status']}", flush=True)
        return r

    def idem(tag: str) -> dict:
        return {"Idempotency-Key": f"capture-{tag}-{uuid.uuid4().hex[:8]}"}

    def data(r):
        return r.json()["data"]

    def png(width=640, height=360) -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (width, height), "tan").save(buf, "PNG")
        return buf.getvalue()

    def jpeg(width=1440, height=900) -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (width, height), "lightsteelblue").save(buf, "JPEG", quality=88)
        return buf.getvalue()

    def finish_held() -> None:
        while holding.held:
            play(holding.held.pop(0))

    STUB_UP = (
        "Cloudinary is stubbed in this capture (no network); the `url` is shaped like a real one."
    )
    SCRIPT = "The engine is a scripted stand-in (stream S3 is not built yet); the shape is the contract's."

    # --- 1. a build that is still running (HoldingRunner) ----------------------------------------
    set_runner(holding)
    k1 = idem("create")
    prompt = {
        "prompt": "A website for my home-cooking business in Lagos. We sell jollof rice and puff puff."
    }
    r = cap(
        "01-create-project",
        "POST",
        P,
        who=A,
        json_body=prompt,
        headers=k1,
        note="HoldingRunner: the job is accepted and left queued. " + SCRIPT,
    )
    created = data(r)
    site_id, thread_id, job_id = created["site_id"], created["thread_id"], created["job_id"]
    cap(
        "02-create-project-replay",
        "POST",
        P,
        who=A,
        json_body=prompt,
        headers=k1,
        note="Same Idempotency-Key and body: HTTP 200 and the same ids; nothing is spent twice.",
    )
    cap("03-create-project-idempotency-key-required", "POST", P, who=A, json_body=prompt)
    cap(
        "08-get-project-job-running",
        "GET",
        f"{P}/{site_id}",
        who=A,
        note="`active_job_id` is the in-flight job; the project has no version yet.",
    )
    cap(
        "52-preview-token-no-version",
        "POST",
        f"/api/v1/sites/{site_id}/preview-token",
        who=A,
        json_body={},
        note="Before the first build has saved a version there is nothing to preview.",
    )
    cap(
        "18-job-running",
        "GET",
        f"/api/v1/jobs/{job_id}/status",
        who=A,
        note="Queued: `poll_after_ms` is 2000.",
    )
    cap(
        "14-send-message-job-in-progress",
        "POST",
        f"/api/v1/threads/{thread_id}/messages",
        who=A,
        json_body={"text": "Make the heading bigger."},
        headers=idem("msg"),
        note="One job per project at a time. `job_id` is the job to follow.",
    )

    # --- 2. the build finishes (scripted engine) ---------------------------------------------------
    finish_held()
    cap("19-job-succeeded", "GET", f"/api/v1/jobs/{job_id}/status", who=A, note=SCRIPT)
    cap(
        "21-job-events-build",
        "GET",
        f"/api/v1/jobs/{job_id}/events",
        who=A,
        stream=True,
        note=SCRIPT + " The stream ends after `done`.",
    )
    first_id = None
    raw = json.loads((OUT / "21-job-events-build.json").read_text())["response"]["stream"]
    ids = [line[4:] for line in raw.splitlines() if line.startswith("id: ")]
    first_id = ids[1] if len(ids) > 1 else ids[0]
    cap(
        "23-job-events-reconnect",
        "GET",
        f"/api/v1/jobs/{job_id}/events",
        who=A,
        stream=True,
        headers={"Last-Event-ID": first_id},
        note="A reconnect with the `Last-Event-ID` the browser sends: only the events after it arrive.",
    )
    cap("09-list-threads", "GET", f"{P}/{site_id}/threads", who=A)
    cap("11-list-messages", "GET", f"/api/v1/threads/{thread_id}/messages", who=A)
    cap("07-list-projects", "GET", P, who=A)

    # --- 3. an edit, a second thread ---------------------------------------------------------------
    set_runner(ScriptedRunner())
    cap("10-create-thread", "POST", f"{P}/{site_id}/threads", who=A, json_body={})
    r = cap(
        "13-send-message",
        "POST",
        f"/api/v1/threads/{thread_id}/messages",
        who=A,
        json_body={"text": "Make the heading friendlier.", "selected": {"page": "/", "id": "hero"}},
        headers=idem("edit"),
        note=SCRIPT + " The engine ran inside the request, so the job is already done.",
    )
    data(r)  # the edit ran inside the request
    messages = http.get(
        f"/api/v1/threads/{thread_id}/messages", cookies={"access_token": A[2]}
    ).json()
    oldest_of_last = messages["data"][-1]["id"]
    cap(
        "12-list-messages-older-page",
        "GET",
        f"/api/v1/threads/{thread_id}/messages?limit=2&before={oldest_of_last}",
        who=A,
        note="`before` is the oldest message the previous page showed.",
    )
    versions = http.get(f"{P}/{site_id}/versions", cookies={"access_token": A[2]}).json()["data"]
    v1, v2 = versions[-1]["id"], versions[0]["id"]
    cap(
        "15-send-message-site-changed",
        "POST",
        f"/api/v1/threads/{thread_id}/messages",
        who=A,
        json_body={"text": "Make the footer shorter.", "base_version_id": v1},
        headers=idem("stale"),
        note="`base_version_id` is the first version, but the head is version 2: nothing is spent.",
    )
    cap(
        "17-send-message-validation",
        "POST",
        f"/api/v1/threads/{thread_id}/messages",
        who=A,
        json_body={"text": ""},
        headers=idem("empty"),
    )

    # --- 4. history ---------------------------------------------------------------------------------
    cap("25-list-versions", "GET", f"{P}/{site_id}/versions", who=A)
    cap(
        "53-preview-token",
        "POST",
        f"/api/v1/sites/{site_id}/preview-token",
        who=A,
        json_body={"version_id": v2, "path": "/menu"},
        note="The existing preview route, called the way the chat builder must after each `version_saved`. "
        "The token is redacted (it was signed with a throwaway key) and the host is a fake domain.",
    )
    cap(
        "54-preview-token-default-head",
        "POST",
        f"/api/v1/sites/{site_id}/preview-token",
        who=A,
        json_body={},
        note="Without `version_id` the server previews the current draft head. The token is redacted.",
    )
    cap(
        "26-restore",
        "POST",
        f"{P}/{site_id}/versions/{v1}/restore",
        who=A,
        note="Restoring version 1 writes version 3 (a copy); nothing is deleted.",
    )
    head = http.get(f"{P}/{site_id}", cookies={"access_token": A[2]}).json()["data"][
        "draft_version_id"
    ]
    cap("27-restore-already-current", "POST", f"{P}/{site_id}/versions/{head}/restore", who=A)
    cap("48-version-not-found", "POST", f"{P}/{site_id}/versions/{uuid.uuid4()}/restore", who=A)
    set_runner(holding)
    r = http.post(
        f"/api/v1/threads/{thread_id}/messages",
        json={"text": "Add a menu section."},
        headers=idem("held"),
        cookies={"access_token": A[2]},
    )
    cap(
        "28-restore-job-in-progress",
        "POST",
        f"{P}/{site_id}/versions/{v2}/restore",
        who=A,
        note="A message job is running (held), so history cannot change under it.",
    )
    finish_held()

    # --- 5. pictures: slots and uploads -----------------------------------------------------------
    cap(
        "29-list-slots",
        "GET",
        f"{P}/{site_id}/slots",
        who=A,
        note="`hero` comes from the `data-slot` marker in the head's section; it has no picture yet.",
    )
    r = cap(
        "30-upload",
        "POST",
        f"{P}/{site_id}/uploads",
        who=A,
        files={"file": ("hero.png", png(), "image/png")},
        note=STUB_UP,
    )
    upload_id = data(r)["id"]
    settings.SITE_UPLOAD_MAX_MB = 1
    cap(
        "31-upload-too-large",
        "POST",
        f"{P}/{site_id}/uploads",
        who=A,
        files={"file": ("big.png", b"0" * (1024 * 1024 + 10), "image/png")},
        note="The limit was lowered to 1 MB for this capture (production default 10 MB); the body is not an image.",
    )
    settings.SITE_UPLOAD_MAX_MB = 10
    cap(
        "32-upload-unsupported-type",
        "POST",
        f"{P}/{site_id}/uploads",
        who=A,
        files={"file": ("notes.txt", b"not a picture", "text/plain")},
    )
    # --- 5b. pictures the owner attaches to a chat message (Q10) ------------------------------------
    CHAT_PICS = "The model is not called in this capture (the engine is the scripted stand-in); the API, storage and validation are real."
    set_runner(ScriptedRunner())
    chat_up = cap(
        "62-chat-attachment-upload",
        "POST",
        "/api/v1/chat-attachments",
        who=A,
        files={"file": ("screenshot.jpg", jpeg(), "image/jpeg")},
        note="A 1440x900 screenshot. Stored privately in the database (no Cloudinary). " + CHAT_PICS,
    )
    pic = data(chat_up)
    pic2 = data(
        http.post(
            "/api/v1/chat-attachments",
            files={"file": ("logo.png", png(), "image/png")},
            cookies={"access_token": A[2]},
        )
    )
    cap(
        "63-chat-attachment-too-large",
        "POST",
        "/api/v1/chat-attachments",
        who=A,
        files={"file": ("big.jpg", b"\xff\xd8\xff" + b"0" * (6 * 1024 * 1024), "image/jpeg")},
        note="Over the 5 MB limit (`SITE_CHAT_IMAGE_MAX_MB`); the check runs before the bytes are decoded.",
    )
    cap(
        "64-chat-attachment-unsupported-type",
        "POST",
        "/api/v1/chat-attachments",
        who=A,
        files={"file": ("drawing.svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/svg+xml")},
        note="Judged by the bytes, not the file name or the declared type: SVG, GIF, HTML and PDF are refused.",
    )
    cap(
        "65-chat-attachment-dimensions",
        "POST",
        "/api/v1/chat-attachments",
        who=A,
        files={"file": ("strip.png", png(7000, 10), "image/png")},
        note="A valid PNG that is 7000 px wide: over the 6000 px edge limit.",
    )
    fetched = http.get(pic["url"], cookies={"access_token": A[2]})
    (OUT / "66-chat-attachment-content.json").write_text(
        json.dumps(
            {
                "scenario": "66-chat-attachment-content",
                "note": "The bytes of the picture, read with the session cookie. The body is a JPEG, so it is not printed: "
                "only the status, the headers and the size are captured. " + CHAT_PICS,
                "request": {
                    "method": "GET",
                    "path": pic["url"],
                    "headers": {"Cookie": COOKIE_PLACEHOLDER},
                },
                "response": {
                    "status": fetched.status_code,
                    "body": None,
                    "content_type": fetched.headers.get("content-type"),
                    "bytes": len(fetched.content),
                    "headers": {
                        k: v
                        for k, v in fetched.headers.items()
                        if k.lower()
                        in (
                            "cache-control",
                            "x-content-type-options",
                            "content-disposition",
                            "content-security-policy",
                        )
                    },
                },
            },
            indent=2,
        )
        + "\n"
    )
    print(f"{'66-chat-attachment-content':55s} {fetched.status_code}", flush=True)
    cap(
        "67-chat-attachment-content-other-tenant",
        "GET",
        pic["url"],
        who=B,
        note="Another tenant asks for the picture: the same 404 as an id that does not exist.",
    )
    sent = cap(
        "68-send-message-with-pictures",
        "POST",
        f"/api/v1/threads/{thread_id}/messages",
        who=A,
        json_body={
            "text": "Build the hero like this screenshot, and put my logo in the header.",
            "attachment_ids": [pic["id"], pic2["id"]],
        },
        headers=idem("pics"),
        note=SCRIPT + " " + CHAT_PICS,
    )
    cap(
        "69-list-messages-with-pictures",
        "GET",
        f"/api/v1/threads/{thread_id}/messages?limit=2",
        who=A,
        note="The user's message carries `attachments` (an empty list on every message without pictures).",
    )
    cap(
        "70-chat-attachment-delete-in-use",
        "DELETE",
        f"/api/v1/chat-attachments/{pic['id']}",
        who=A,
        note="The picture was sent in a message, so it stays.",
    )
    cap(
        "71-send-message-attachment-already-used",
        "POST",
        f"/api/v1/threads/{thread_id}/messages",
        who=A,
        json_body={"text": "Again.", "attachment_ids": [pic["id"]]},
        headers=idem("reuse"),
        note="A picture belongs to one message; upload it again to use it again.",
    )
    spare = data(
        http.post(
            "/api/v1/chat-attachments",
            files={"file": ("spare.png", png(), "image/png")},
            cookies={"access_token": A[2]},
        )
    )
    cap(
        "72-chat-attachment-delete",
        "DELETE",
        f"/api/v1/chat-attachments/{spare['id']}",
        who=A,
        note="The thumbnail's remove button: 204, no body.",
    )
    cap(
        "73-chat-attachment-not-found",
        "DELETE",
        f"/api/v1/chat-attachments/{spare['id']}",
        who=A,
        note="The same id again: it is gone.",
    )
    settings.SITE_CHAT_IMAGES_MAX_PER_MESSAGE = 2
    many = [
        data(
            http.post(
                "/api/v1/chat-attachments",
                files={"file": (f"m{i}.png", png(), "image/png")},
                cookies={"access_token": A[2]},
            )
        )["id"]
        for i in range(3)
    ]
    cap(
        "74-send-message-too-many-pictures",
        "POST",
        f"/api/v1/threads/{thread_id}/messages",
        who=A,
        json_body={"text": "All of these.", "attachment_ids": many},
        headers=idem("many"),
        note="The limit was lowered to 2 for this capture (production default 4); three pictures were sent.",
    )
    settings.SITE_CHAT_IMAGES_MAX_PER_MESSAGE = 4
    settings.SITE_CHAT_IMAGES_ENABLED = False
    cap(
        "75-chat-images-disabled",
        "POST",
        "/api/v1/chat-attachments",
        who=A,
        files={"file": ("screenshot.jpg", jpeg(), "image/jpeg")},
        note="The kill switch (`SITE_CHAT_IMAGES_ENABLED`) is off; `GET /credits` then shows `chat_images.enabled: false`.",
    )
    settings.SITE_CHAT_IMAGES_ENABLED = True
    for pending in (*many,):
        http.delete(f"/api/v1/chat-attachments/{pending}", cookies={"access_token": A[2]})
    set_runner(holding)

    cap(
        "33-set-slot",
        "PUT",
        f"{P}/{site_id}/slots/hero",
        who=A,
        json_body={"kind": "upload", "ref": upload_id, "alt": "Jollof rice served on a plate"},
        note="Writes a new head version (source `direct`). " + STUB_UP,
    )
    cap(
        "34-set-slot-alt-required",
        "PUT",
        f"{P}/{site_id}/slots/hero",
        who=A,
        json_body={"kind": "upload", "ref": upload_id},
    )
    cap(
        "35-set-slot-upload-not-found",
        "PUT",
        f"{P}/{site_id}/slots/hero",
        who=A,
        json_body={"kind": "upload", "ref": str(uuid.uuid4()), "alt": "x"},
        note="A random id, another project's upload and another tenant's upload all answer this.",
    )
    cap(
        "36-set-slot-offering-not-found",
        "PUT",
        f"{P}/{site_id}/slots/hero",
        who=A,
        json_body={"kind": "offering", "ref": str(uuid.uuid4()), "alt": "x"},
    )
    cap(
        "49-slot-not-found",
        "PUT",
        f"{P}/{site_id}/slots/not-a-slot",
        who=A,
        json_body={"kind": "upload", "ref": upload_id, "alt": "x"},
    )

    # --- 6. AI pictures ------------------------------------------------------------------------------
    gen_body = {
        "prompt": "Fresh jollof rice on a plate, warm light",
        "alt": "Jollof rice on a plate",
    }
    cap(
        "38-generate-image-disabled",
        "POST",
        f"{P}/{site_id}/slots/hero/generate",
        who=A,
        json_body=gen_body,
        headers=idem("img0"),
        note="The shipped default: `SITE_AI_IMAGES_ENABLED` is off.",
    )
    settings.SITE_AI_IMAGES_ENABLED = True
    r = cap(
        "37-generate-image",
        "POST",
        f"{P}/{site_id}/slots/hero/generate",
        who=A,
        json_body=gen_body,
        headers=idem("img1"),
        note="Flag on for this capture. The picture model and Cloudinary are stubbed.",
    )
    image_job = data(r)["job_id"]
    for _ in range(100):
        state = http.get(f"/api/v1/jobs/{image_job}/status", cookies={"access_token": A[2]}).json()[
            "data"
        ]
        if state["status"] not in ("queued", "running"):
            break
        time.sleep(0.1)
    cap(
        "24-job-events-image",
        "GET",
        f"/api/v1/jobs/{image_job}/events",
        who=A,
        stream=True,
        note="A picture job: no message or section events. Picture model stubbed.",
    )
    cap(
        "41-credits",
        "GET",
        "/api/v1/credits",
        who=A,
        note="After one scripted build, one scripted edit and one stubbed picture.",
    )
    rl = L
    ldata = data(http.post(P, json=prompt, headers=idem("l1"), cookies={"access_token": rl[2]}))
    finish_held()  # the held job of the project above (HoldingRunner is still installed)
    # tenant L: one picture allowed per month
    ok = http.post(
        f"{P}/{ldata['site_id']}/slots/hero/generate",
        json=gen_body,
        headers=idem("l2"),
        cookies={"access_token": rl[2]},
    )
    for _ in range(100):
        s2 = http.get(f"/api/v1/jobs/{data(ok)['job_id']}/status", cookies={"access_token": rl[2]})
        if s2.json()["data"]["status"] not in ("queued", "running"):
            break
        time.sleep(0.1)
    cap(
        "39-generate-image-limit",
        "POST",
        f"{P}/{ldata['site_id']}/slots/hero/generate",
        who=rl,
        json_body=gen_body,
        headers=idem("l3"),
        note="This tenant's plan was set to 1 picture a month for the capture and one is already used.",
    )
    settings.SITE_AI_IMAGES_ENABLED = False

    # --- 7. credits and plans ---------------------------------------------------------------------
    set_runner(ScriptedRunner())
    cap(
        "42-credits-unlimited",
        "GET",
        "/api/v1/credits",
        who=E,
        note="An Enterprise tenant: `allowance` and `remaining` are null (unlimited).",
    )
    x = data(http.post(P, json=prompt, headers=idem("x1"), cookies={"access_token": X[2]}))
    cap(
        "05-create-project-credits-exhausted",
        "POST",
        P,
        who=X,
        json_body=prompt,
        headers=idem("x2"),
        note="This tenant's allowance was set to 1 credit for the capture; one scripted build spent 2.",
    )
    cap(
        "16-send-message-credits-exhausted",
        "POST",
        f"/api/v1/threads/{x['thread_id']}/messages",
        who=X,
        json_body={"text": "Change the colours."},
        headers=idem("x3"),
    )
    settings.SITE_AI_IMAGES_ENABLED = True
    cap(
        "40-generate-image-credits-exhausted",
        "POST",
        f"{P}/{x['site_id']}/slots/hero/generate",
        who=X,
        json_body=gen_body,
        headers=idem("x4"),
        note="Pictures need enough credits left, too.",
    )
    settings.SITE_AI_IMAGES_ENABLED = False
    data(http.post(P, json=prompt, headers=idem("f1"), cookies={"access_token": F[2]}))
    cap(
        "04-create-project-site-limit",
        "POST",
        P,
        who=F,
        json_body=prompt,
        headers=idem("f2"),
        note="A Free plan allows one website.",
    )
    cap(
        "06-create-project-feature-not-in-plan",
        "POST",
        P,
        who=N,
        json_body=prompt,
        headers=idem("n1"),
        note="This tenant's plan was set to 0 websites for the capture.",
    )

    # --- 8. an engine that is not available -------------------------------------------------------------
    # The shipped default is now the real engine (stream S3): its jobs go to the Site Builder queue, which
    # no worker serves in this run, so they would sit `queued` and the events stream below would never end.
    # The test-only `UnavailableRunner` is installed on purpose instead.
    set_runner(UnavailableRunner())
    r = cap(
        "20a-create-project-engine-unavailable",
        "POST",
        P,
        who=E,
        json_body=prompt,
        headers=idem("e1"),
        note="No engine is wired: the shipped `UnavailableRunner` ends the job at once. The next capture reads it.",
    )
    e_job = data(r)["job_id"]
    cap(
        "20-job-failed-engine-unavailable",
        "GET",
        f"/api/v1/jobs/{e_job}/status",
        who=E,
        note="HTTP 200 with `status: failed`: the failure is in the body. This is what every job returns until "
        "the engine (stream S3) replaces the stub.",
    )
    cap(
        "22-job-events-engine-unavailable",
        "GET",
        f"/api/v1/jobs/{e_job}/events",
        who=E,
        stream=True,
    )

    # --- 9. access ------------------------------------------------------------------------------------
    cap("43-unauthenticated", "GET", P)
    cap(
        "44-not-admin",
        "POST",
        P,
        who=agent_tenant,
        json_body=prompt,
        headers=idem("a1"),
        note="A support agent may read but not write.",
    )
    http.post(P, json=prompt, headers=idem("b1"), cookies={"access_token": B[2]})
    cap(
        "45-cross-tenant-project",
        "GET",
        f"{P}/{site_id}",
        who=B,
        note="Tenant B asks for tenant A's project: the same 404 as a missing id.",
    )
    cap("46-cross-tenant-thread", "GET", f"/api/v1/threads/{thread_id}/messages", who=B)
    cap("47-cross-tenant-job", "GET", f"/api/v1/jobs/{job_id}/status", who=B)
    settings.SITE_BUILDER_ENABLED = False
    cap(
        "51-builder-disabled",
        "GET",
        P,
        who=A,
        note="The kill switch answers before authentication.",
    )
    settings.SITE_BUILDER_ENABLED = True

    # --- 10. rate limit ---------------------------------------------------------------------------------
    set_runner(holding)
    last = None
    attempts = 0
    for attempts in range(1, 401):  # noqa: B007
        last = http.post(
            f"/api/v1/threads/{thread_id}/messages",
            json={"text": "x"},
            headers={"Idempotency-Key": "capture-rate-0001"},
            cookies={"access_token": A[2]},
        )
        if last.status_code == 429:
            break
    cap(
        "50-rate-limited",
        "POST",
        f"/api/v1/threads/{thread_id}/messages",
        who=A,
        json_body={"text": "x"},
        headers={"Idempotency-Key": "capture-rate-0001"},
        note=f"The same request sent {attempts} times in a minute; the replays count toward the limit.",
    )
    import redis

    client = redis.Redis.from_url(os.environ["REDIS_URL"])
    for key in client.scan_iter("http_site_edit*"):
        client.delete(key)
    finish_held()
    set_runner(None)
    events.set_store(None)
    server.should_exit = True
    print("done:", len(list(OUT.glob("*.json"))), "captures")


if __name__ == "__main__":
    main()
