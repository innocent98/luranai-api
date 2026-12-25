"""Writes the real response bodies the FE integration guide quotes for "edits paint pictures, free stock
photos, visible failures" (not collected by CI: the name does not start with `test_`). Run it explicitly against
a scratch Postgres:

    poetry run pytest tests/site_builder/capture_site_pictures_edit_stock.py --no-cov -q

It drives the real FastAPI app (routing, auth, the Postgres schema, the real job sink, the real engine runner
and the credits ledger) end to end. Only these are stand-ins, and each capture says so: the language model (a
scripted answer), the picture provider and Cloudinary (fakes), and the stock client (a fake that returns a
fixed Unsplash-style photo). The real OpenAI, Unsplash and Pixabay calls were NOT exercised. Every id is replaced by a label.
Captures land in `docs/fe-integration-captures/site-chat-pictures-edit-stock/`.
"""

import re
from pathlib import Path

import pytest

from app.core.config import settings
from app.site_builder import public, stock
from app.site_builder.chat import images
from app.db.models.site import Site
from tests.site_builder.capture_site_pictures import Capture, Fake
from tests.site_builder.engine_helpers import answer, corpus, edit_answer, run_with
from tests.site_builder.test_chat_api import parse, sse
from tests.site_builder.test_edit_pictures_stock import FakeUnsplash
from tests.site_builder.test_engine_e2e import (  # noqa: F401  (autouse fixture + helpers)
    DIRECTION,
    api_and_engine,
    work,
)
from app.utils.cloudinary_client import cloudinary_manager

import tests.site_builder.capture_site_pictures as base

base.OUT = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "fe-integration-captures"
    / "site-chat-pictures-edit-stock"
)
P = "/api/v1/projects"
STAND_IN = (
    "STAND-IN: the language model is a scripted answer; the picture provider, the stock photo service and "
    "Cloudinary are fakes (the real OpenAI, Unsplash and Pixabay calls were not exercised). Everything else is the real app."
)


@pytest.fixture
def providers(monkeypatch):
    monkeypatch.setattr(settings, "SITE_AI_IMAGES_ENABLED", True)
    monkeypatch.setattr(settings, "SITE_STOCK_PHOTOS_ENABLED", True)
    uploads: list[int] = []

    def upload(data, tenant_id, site_id, *, generated=False, kind=None):
        uploads.append(1)
        label = kind or ("generated" if generated else "uploads")
        return {
            "url": f"https://res.cloudinary.com/example/image/upload/v1/luran/sites/{label}-{len(uploads)}.jpg",
            "public_id": f"luran/sites/{label}-{len(uploads)}",
            "width": 1536,
            "height": 1024,
            "bytes": 120000,
        }, None

    monkeypatch.setattr(cloudinary_manager, "upload_site_image", upload)
    images.set_image_client(Fake(fail=True))  # the first build leaves its slots empty
    stock.set_stock_client(FakeUnsplash())
    yield
    images.set_image_client(None)
    stock.set_stock_client(None)


def edit(pg_client, db_session, queue, headers, thread_id, key, text, blocks, reply):
    r = pg_client.post(
        f"/api/v1/threads/{thread_id}/messages",
        json={"text": text},
        headers={**headers, "Idempotency-Key": key},
    )
    assert r.status_code == 202, r.text
    run, _fake, _sink = run_with(edit_answer(*blocks, reply=reply), "BUSINESS: a developer")
    assert work(db_session, queue.jobs[-1], run) == "succeeded"
    return r.json()["data"]["job_id"]


def record(cap, pg_client, headers, job_id, site_id, label, note):
    events = parse(sse(pg_client, f"/api/v1/jobs/{job_id}/events", headers))
    cap.save(
        f"{label}-events",
        "GET",
        f"/api/v1/jobs/{job_id}/events",
        200,
        [{"event": e, "data": d} for _i, e, d in events],
        note=STAND_IN + " " + note,
    )
    status = pg_client.get(f"/api/v1/jobs/{job_id}/status", headers=headers)
    cap.save(
        f"{label}-job-status",
        "GET",
        f"/api/v1/jobs/{job_id}/status",
        status.status_code,
        status.json(),
    )
    slots = pg_client.get(f"{P}/{site_id}/slots", headers=headers)
    cap.save(f"{label}-slots", "GET", f"{P}/{site_id}/slots", slots.status_code, slots.json())


def test_capture_pictures_edit_stock(pg_client, db_session, owner, api_and_engine, providers):
    queue = api_and_engine
    tenant, _user, headers = owner
    cap = Capture({str(tenant.id): "<tenant id>"})

    run, _f, _s = run_with(
        DIRECTION, answer(corpus("portfolio-developer")), "BUSINESS: a developer"
    )
    created = pg_client.post(
        P,
        json={"prompt": "A portfolio site for a freelance photographer in Lagos."},
        headers={**headers, "Idempotency-Key": "q8-key-0001"},
    )
    data = created.json()["data"]
    assert work(db_session, queue.jobs[-1], run) == "succeeded"
    cap.refs.update({data["site_id"]: "<site id>", data["thread_id"]: "<thread id>"})
    slots = pg_client.get(f"{P}/{data['site_id']}/slots", headers=headers)
    cap.save(
        "slots-after-a-build-whose-pictures-failed",
        "GET",
        f"{P}/{data['site_id']}/slots",
        slots.status_code,
        slots.json(),
        note=STAND_IN
        + " The picture provider was down during the build: every slot is `none`, `origin` and `credit` null.",
    )

    # 1. A refused provider on an edit: named cause, the edit still stands.
    images.set_image_client(Fake(fail=True))
    from tests.site_builder.test_edit_pictures_stock import FakeImages

    images.set_image_client(
        FakeImages("image_org_unverified", "PermissionDeniedError http=403 code=-")
    )
    job = edit(
        pg_client, db_session, queue, headers, data["thread_id"], "q8-key-0002",
        "make the hero more artistic, also relating images where necessary",
        ['@@slot id=work-one alt="Tilted prints on a wooden desk"'], "I redesigned the hero.",
    )  # fmt: skip
    cap.refs[job] = "<job id 1>"
    record(cap, pg_client, headers, job, data["site_id"], "edit-provider-refused",
           "The provider refused (an unverified account): the edit saved, no picture was made, and the reply and `pictures.failed` say why.")  # fmt: skip

    # 2. The provider works: an edit paints the empty slots it describes.
    images.set_image_client(Fake())
    job = edit(
        pg_client, db_session, queue, headers, data["thread_id"], "q8-key-0003",
        "add related images to the work section",
        ['@@slot id=work-one alt="Tilted prints on a wooden desk"'], "I described the pictures.",
    )  # fmt: skip
    cap.refs[job] = "<job id 2>"
    record(cap, pg_client, headers, job, data["site_id"], "edit-paints-pictures",
           "The empty slots were painted (`generated`), the reply says so, and the stand-in note is said once.")  # fmt: skip

    # 3. Free stock photos.
    job = edit(
        pg_client, db_session, queue, headers, data["thread_id"], "q8-key-0004",
        "use free stock photos for the first work image",
        ['@@slot id=work-one alt="A studio desk" stock="photographer studio desk"'], "Swapped in a stock photo.",
    )  # fmt: skip
    cap.refs[job] = "<job id 3>"
    record(cap, pg_client, headers, job, data["site_id"], "edit-stock-photo",
           "A free stock photo (Unsplash, hotlinked) replaced the AI picture in `work-one`: `kind` stays `upload` in the bundle, `origin` is `stock` and `credit` names the photographer with the links Unsplash requires. No credits, no picture allowance.")  # fmt: skip
    site = db_session.get(Site, data["site_id"])
    from app.db.models.site import SiteVersion

    shown = db_session.get(SiteVersion, site.draft_version_id)
    out = public.build(db_session, site, "preview.example.test", version=shown)
    cap.save(
        "public-bundle-slot-addresses",
        "GET",
        "/api/v1/public/sites/by-host (the body the renderer reads; the function was called directly)",
        200,
        {"bundle": {"assets": out["bundle"]["assets"]}, "photoCredits": out.get("photoCredits")},
        note="The renderer receives picture ADDRESSES in `source.ref` (an Unsplash photo is the hotlinked images.unsplash.com address) and, when the page shows a stock photo, `photoCredits` to print as a credit line; the stored bundle (and `GET .../slots`) keep the asset id.",
    )

    # 4. No stock key.
    stock.set_stock_client(None)
    monkey = pytest.MonkeyPatch()
    monkey.setattr(settings, "UNSPLASH_ACCESS_KEY", None)
    monkey.setattr(settings, "PIXABAY_API_KEY", None)
    try:
        job = edit(
            pg_client, db_session, queue, headers, data["thread_id"], "q8-key-0005",
            "add free unsplash images",
            ['@@slot id=work-two alt="A camera on a table"'], "I cannot use Unsplash.",
        )  # fmt: skip
    finally:
        monkey.undo()
    cap.refs[job] = "<job id 4>"
    record(cap, pg_client, headers, job, data["site_id"], "edit-stock-not-set-up",
           "No Unsplash or Pixabay key is configured: the reply says so honestly, says how many AI pictures the plan can still make, and no AI picture was spent on the request.")  # fmt: skip
    assert not re.search(
        r"sk-|client-id",
        (base.OUT / "01-slots-after-a-build-whose-pictures-failed.json").read_text(),
    )
