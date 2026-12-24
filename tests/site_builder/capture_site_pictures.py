"""Writes the real response bodies the FE integration guide quotes for "a build paints its pictures" (not
collected by CI: the name does not start with `test_`). Run it explicitly against a scratch Postgres:

    poetry run pytest tests/site_builder/capture_site_pictures.py --no-cov -q

It drives the real FastAPI app (routing, auth, validation, the Postgres schema, the real job sink, the
real engine runner and the credits ledger) end to end: read `GET /credits`, create a project, let the
worker build it, read the job's event stream, the slots and `GET /credits` again. Only two things are
stand-ins, and every capture says so in its `note`: the language model (a scripted answer) and the
picture provider plus Cloudinary (a fake that returns a tiny image and a fixed address). The real
OpenAI call has NOT been exercised by this script. Every id is replaced by a label.
Captures land in `docs/fe-integration-captures/site-chat-pictures-on/`.
"""

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.config import settings
from app.site_builder.chat import images
from app.site_builder.chat.images import GeneratedImage, ImageError
from app.utils.cloudinary_client import cloudinary_manager
from tests.site_builder.conftest import new_tenant
from tests.site_builder.engine_helpers import answer, corpus, run_with
from tests.site_builder.test_chat_api import parse, sse
from tests.site_builder.test_engine_e2e import (  # noqa: F401  (autouse fixture + helpers)
    DIRECTION,
    api_and_engine,
    work,
)

OUT = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "fe-integration-captures"
    / "site-chat-pictures-on"
)
P = "/api/v1/projects"
STAND_IN = (
    "STAND-IN: the language model is a scripted answer, and the picture provider and Cloudinary are fakes "
    "(the real OpenAI image call was not exercised). Everything else is the real app."
)


class Fake:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    def generate(self, prompt: str) -> GeneratedImage:
        if self.fail:
            raise ImageError("image_failed")
        return GeneratedImage(b"jpeg", Decimal("0.04"), "openai", "gpt-image-2.6-flare")


class Capture:
    def __init__(self, refs: dict[str, str]) -> None:
        self.n = 0
        self.refs = refs

    def _scrub(self, value):
        text = json.dumps(value, indent=2, ensure_ascii=False)
        for real, shown in self.refs.items():
            if real:
                text = text.replace(real, shown)
        text = re.sub(
            r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", "<uuid>", text
        )
        return json.loads(text)

    def save(self, name, method, path, status, body, note=None, request_body=None):
        self.n += 1
        doc = {
            "request": {
                "method": method,
                "path": re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}", "<id>", path),
                **({"body": request_body} if request_body is not None else {}),
            },
            "response": {"status": status, "body": body},
            **({"note": note} if note else {}),
        }
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{self.n:02d}-{name}.json").write_text(
            json.dumps(self._scrub(doc), indent=2, ensure_ascii=False) + "\n"
        )


@pytest.fixture
def pictures(monkeypatch):
    monkeypatch.setattr(settings, "SITE_AI_IMAGES_ENABLED", True)
    uploads: list[int] = []

    def upload(data, tenant_id, site_id, *, generated=False):
        uploads.append(1)
        return {
            "url": f"https://res.cloudinary.com/example/image/upload/v1/luran/sites/generated-{len(uploads)}.jpg",
            "public_id": f"luran/sites/generated-{len(uploads)}",
            "width": 1536,
            "height": 1024,
            "bytes": 120000,
        }, None

    monkeypatch.setattr(cloudinary_manager, "upload_site_image", upload)
    images.set_image_client(Fake())
    yield
    images.set_image_client(None)


def build(pg_client, db_session, queue, headers, key, run):
    r = pg_client.post(
        P,
        json={"prompt": "A portfolio site for a freelance developer in Lagos."},
        headers={**headers, "Idempotency-Key": key},
    )
    assert r.status_code == 202, r.text
    data = r.json()["data"]
    assert work(db_session, queue.jobs[-1], run) == "succeeded"
    return r, data


def test_capture_site_pictures_on(
    pg_client, db_session, owner, api_and_engine, pictures, monkeypatch
):
    queue = api_and_engine
    tenant, _user, headers = owner
    cap = Capture({str(tenant.id): "<tenant id>"})

    credits = pg_client.get("/api/v1/credits", headers=headers)
    cap.save(
        "credits-before-the-build", "GET", "/api/v1/credits", credits.status_code, credits.json()
    )

    run, _fake, _sink = run_with(
        DIRECTION, answer(corpus("portfolio-developer")), "BUSINESS: a developer"
    )
    created, data = build(pg_client, db_session, queue, headers, "pics-key-0001", run)
    cap.refs.update(
        {data["site_id"]: "<site id>", data["job_id"]: "<job id>", data["thread_id"]: "<thread id>"}
    )
    cap.save(
        "create-project",
        "POST",
        P,
        created.status_code,
        created.json(),
        note="The build runs after this answer; the pictures are made inside it, before the first version is saved.",
        request_body={"prompt": "A portfolio site for a freelance developer in Lagos."},
    )

    events = parse(sse(pg_client, f"/api/v1/jobs/{data['job_id']}/events", headers))
    cap.save(
        "job-events-build-with-pictures",
        "GET",
        f"/api/v1/jobs/{data['job_id']}/events",
        200,
        [{"event": e, "data": d} for _i, e, d in events],
        note=STAND_IN
        + " No new event type: the pictures arrive inside the one `version_saved` of the build.",
    )
    status = pg_client.get(f"/api/v1/jobs/{data['job_id']}/status", headers=headers)
    cap.save(
        "job-status-succeeded",
        "GET",
        f"/api/v1/jobs/{data['job_id']}/status",
        status.status_code,
        status.json(),
    )
    slots = pg_client.get(f"{P}/{data['site_id']}/slots", headers=headers)
    cap.save(
        "list-slots-after-the-build",
        "GET",
        f"{P}/{data['site_id']}/slots",
        slots.status_code,
        slots.json(),
        note=STAND_IN
        + " Four slots; the allowance (Professional) takes all four, so none is `none`.",
    )
    credits = pg_client.get("/api/v1/credits", headers=headers)
    cap.save(
        "credits-after-the-build",
        "GET",
        "/api/v1/credits",
        credits.status_code,
        credits.json(),
        note=STAND_IN
        + " `spent` = the build's credits + 4 per picture; `ai_images.used` counts the pictures.",
    )

    # A provider that is down: the build still succeeds and the slots stay empty (the renderer draws fallback art).
    images.set_image_client(Fake(fail=True))
    run, _fake, _sink = run_with(
        DIRECTION, answer(corpus("portfolio-developer")), "BUSINESS: a developer"
    )
    created2, data2 = build(pg_client, db_session, queue, headers, "pics-key-0002", run)
    cap.refs.update(
        {
            data2["site_id"]: "<site id 2>",
            data2["job_id"]: "<job id 2>",
            data2["thread_id"]: "<thread id 2>",
        }
    )
    slots = pg_client.get(f"{P}/{data2['site_id']}/slots", headers=headers)
    cap.save(
        "list-slots-picture-provider-down",
        "GET",
        f"{P}/{data2['site_id']}/slots",
        slots.status_code,
        slots.json(),
        note=STAND_IN
        + " The provider failed for every picture: the build still succeeded, the slots are `none`, nothing was charged.",
    )
    credits = pg_client.get("/api/v1/credits", headers=headers)
    cap.save(
        "credits-after-the-failed-pictures",
        "GET",
        "/api/v1/credits",
        credits.status_code,
        credits.json(),
        note=STAND_IN + " Unchanged `ai_images.used`: a picture that was not made costs nothing.",
    )

    # The platform switch off.
    _, _, enterprise = new_tenant(db_session, "enterprise")
    credits = pg_client.get("/api/v1/credits", headers=enterprise)
    cap.save(
        "credits-unlimited-plan",
        "GET",
        "/api/v1/credits",
        credits.status_code,
        credits.json(),
        note="An Enterprise tenant with pictures on: `allowance`, `remaining` and `ai_images.limit`/`remaining` are null (unlimited).",
    )

    monkeypatch.setattr(settings, "SITE_AI_IMAGES_ENABLED", False)
    credits = pg_client.get("/api/v1/credits", headers=headers)
    cap.save(
        "credits-pictures-switched-off",
        "GET",
        "/api/v1/credits",
        credits.status_code,
        credits.json(),
        note="`SITE_AI_IMAGES_ENABLED=false`: `enabled` false, `credits_per_image` null; hide the make-a-picture button.",
    )
