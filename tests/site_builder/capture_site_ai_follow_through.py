"""Writes the real response bodies the FE integration guide quotes for "the assistant follows through" (stream Q11:
fill every picture space, one verified reply, the sample mark; not collected by CI: the name does not start with `test_`). Run it explicitly against
a scratch Postgres:

    poetry run pytest tests/site_builder/capture_site_ai_follow_through.py --no-cov -q

It drives the real FastAPI app (routing, auth, the Postgres schema, the real job sink, the real engine runner
and the credits ledger) end to end. Only these are stand-ins, and each capture says so: the language model (a
scripted answer), the picture provider and Cloudinary (fakes), and the stock client (a fake that returns a
fixed Unsplash-style photo). The real OpenAI, Unsplash and Pixabay calls were NOT exercised. Every id is replaced by a label.
Captures land in `docs/fe-integration-captures/site-chat-ai-follow-through/`.
"""

import re
from pathlib import Path

import pytest

from app.core.config import settings
from app.site_builder import stock
from app.site_builder.chat import images
from tests.site_builder.capture_site_pictures import Capture, Fake
from tests.site_builder.engine_helpers import answer, corpus, edit_answer, run_with
from tests.site_builder.test_chat_api import parse, sse
from tests.site_builder.test_ai_follow_through import LadderStock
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
    / "site-chat-ai-follow-through"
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
    stock.set_stock_client(LadderStock(hits=("studio", "desk")))
    yield
    images.set_image_client(None)
    stock.set_stock_client(None)


def say(
    pg_client,
    db_session,
    queue,
    headers,
    thread_id,
    key,
    text,
    blocks,
    reply,
    memory="BUSINESS: a photographer",
):
    r = pg_client.post(
        f"/api/v1/threads/{thread_id}/messages",
        json={"text": text},
        headers={**headers, "Idempotency-Key": key},
    )
    assert r.status_code == 202, r.text
    run, fake, _sink = run_with(edit_answer(*blocks, reply=reply), memory)
    assert work(db_session, queue.jobs[-1], run) == "succeeded"
    return r.json()["data"]["job_id"], fake


def record(cap, pg_client, headers, job_id, site_id, label, note):
    events = parse(sse(pg_client, f"/api/v1/jobs/{job_id}/events", headers))
    cap.save(f"{label}-events", "GET", f"/api/v1/jobs/{job_id}/events", 200,
             [{"event": e, "data": d} for _i, e, d in events], note=STAND_IN + " " + note)  # fmt: skip
    status = pg_client.get(f"/api/v1/jobs/{job_id}/status", headers=headers)
    cap.save(f"{label}-job-status", "GET", f"/api/v1/jobs/{job_id}/status", status.status_code, status.json())  # fmt: skip
    slots = pg_client.get(f"{P}/{site_id}/slots", headers=headers)
    cap.save(f"{label}-slots", "GET", f"{P}/{site_id}/slots", slots.status_code, slots.json())


def test_capture_ai_follow_through(
    pg_client, db_session, owner, api_and_engine, providers  # noqa: F811
):
    queue = api_and_engine
    tenant, _user, headers = owner
    cap = Capture({str(tenant.id): "<tenant id>"})
    run, _f, _s = run_with(
        DIRECTION, answer(corpus("portfolio-developer")), "BUSINESS: a photographer"
    )
    created = pg_client.post(P, json={"prompt": "A portfolio site for a freelance photographer in Lagos."},
                             headers={**headers, "Idempotency-Key": "q11-key-0001"})  # fmt: skip
    data = created.json()["data"]
    assert work(db_session, queue.jobs[-1], run) == "succeeded"
    cap.refs.update({data["site_id"]: "<site id>", data["thread_id"]: "<thread id>"})

    # Turn 1: free photos for every space; the picture service is down, so only the stock matches are filled.
    images.set_image_client(Fake(fail=True))  # no AI picture can be made either
    job, _ = say(pg_client, db_session, queue, headers, data["thread_id"], "q11-key-0002",
        "add free images from Unsplash for all the image spaces",
        ['@@plan', 'Fill every picture space with a free stock photo.', '@@slot id=work-one alt="Photographer studio desk" stock="studio desk"',
         '@@slot id=work-two alt="Portrait of the photographer smiling"'], "Done.")  # fmt: skip
    cap.refs[job] = "<job id 1>"
    record(cap, pg_client, headers, job, data["site_id"], "turn-one-stock-all-spaces",
           "Stock was found for the one space it could match; the others (the person space included, because the owner said ALL spaces) stay empty because the picture service is down in this capture, and the reply names each one and why. The reply is composed from the site diff and the picture report, not from what the model wrote.")  # fmt: skip

    # Turn 2: the practice message. The AI makes what stock cannot; the person space is filled as a sample.
    images.set_image_client(Fake())
    job, fake = say(pg_client, db_session, queue, headers, data["thread_id"], "q11-key-0003",
        "just add image every image spaces, either the ones you sketch or from the stock. this is for practice, and not going public. I need all image spaces to be filled",
        ["@@plan", "Fill every empty picture space with a stock photo or a drawn picture."], "All filled, please replace them before you publish.")  # fmt: skip
    cap.refs[job] = "<job id 2>"
    record(cap, pg_client, headers, job, data["site_id"], "turn-two-practice-fill-all",
           "The owner said it is practice: every empty space is filled (stock first, then an AI picture), the person space is filled as a SAMPLE, and the model's own \"please replace them\" line is dropped.")  # fmt: skip
    first = fake.calls[0]["messages"][-1]["content"]
    assert "CONVERSATION" in first and "Picture spaces on this site" in first
    site_path = f"/api/v1/sites/{data['site_id']}/publish"
    publish = pg_client.post(site_path, headers={**headers, "Idempotency-Key": "q11-key-0004"})
    assert publish.status_code == 409
    draft = publish.json()["draft_version_id"]
    cap.refs[draft] = "<draft version id>"
    cap.save("publish-confirmation-required-sample-picture", "POST", site_path, publish.status_code, publish.json(),
             note="A picture filled as a sample for a person space is LISTED and must be confirmed: nothing was published. The answer names the draft the list is for; the confirmation sends it back.")  # fmt: skip
    confirm_path = f"{site_path}?confirm_samples={draft}"
    confirmed = pg_client.post(confirm_path, headers={**headers, "Idempotency-Key": "q11-key-0005"})
    assert confirmed.status_code == 200
    body = confirmed.json()
    cap.save("publish-confirmed-with-sample-picture", "POST", f"{site_path}?confirm_samples=<draft version id>", confirmed.status_code,
             {"data": {k: body["data"][k] for k in ("status", "published_version_id") if k in body["data"]}},
             note="With `confirm_samples=<draft version id>` the same publish goes through; the sample mark stays in the site's data.")  # fmt: skip
    assert not re.search(r"sk-|client-id", " ".join(p.read_text() for p in base.OUT.glob("*.json")))
