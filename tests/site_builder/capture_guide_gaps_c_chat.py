"""Captures for the gaps of `docs/fe-integration-guide-site-chat.md` (not collected by CI).

    poetry run pytest tests/site_builder/capture_guide_gaps_c_chat.py --no-cov -q -s

The real FastAPI app on Postgres, the real job sink and engine runner, a real Redis event stream where it
matters. Stand-ins, named in each note: the language model (scripted), Cloudinary (fake), the arq queue (a
list) and, for the timeout, a local socket that accepts and never answers in place of the QA worker.
"""

import io
import socket
import threading
import time
from uuid import UUID

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PIL import Image

from app.api.v1.endpoints import site_chat as router_module
from app.core.config import settings
from app.db.models.offering import Offering, OfferingImage
from app.db.models.site import Site, VersionAuthor, VersionSource
from app.site_builder.chat import events
from app.site_builder.chat.events import RedisEventStore
from app.site_builder.chat.runner import set_runner
from app.site_builder.engine.calls import Run
from app.site_builder.engine.events import CollectingEmitter
from app.site_builder.llm import ModelCallError, ProviderUnavailable
from app.site_builder.service import SiteService
from app.utils.cloudinary_client import cloudinary_manager
from tests.site_builder.bundle_helpers import bundle, page, section
from tests.site_builder.capture_guide_gaps_c_common import Recorder
from tests.site_builder.conftest import URL, new_tenant
from tests.site_builder.engine_helpers import answer, corpus, edit_answer, response, run_with
from tests.site_builder.fake_llm import FakeLLM
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    by_host,
    host_of,
    public_api_settings,
)
from tests.site_builder.test_chat_api import HoldingRunner, make_project, parse, sse
from tests.site_builder.test_engine_e2e import (  # noqa: F401  (autouse fixture + helpers)
    DIRECTION,
    api_and_engine,
    work,
)

P = "/api/v1/projects"
MODEL = "Scripted model (no real model call). "
MEMORY = "BUSINESS: a photographer"


def fake_upload(monkeypatch):
    count: list[int] = []

    def upload(data, tenant_id, site_id, *, generated=False, kind=None):
        count.append(1)
        return {
            "url": f"https://res.cloudinary.com/example/image/upload/v1/luran/sites/{len(count)}.jpg",
            "public_id": f"luran/sites/{len(count)}",
            "width": 40,
            "height": 30,
            "bytes": 1234,
        }, None

    monkeypatch.setattr(cloudinary_manager, "upload_site_image", upload)


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (640, 360), "tan").save(out, "PNG")
    return out.getvalue()


def create(client, headers, queue, key):
    r = client.post(
        P,
        json={"prompt": "A portfolio site for a freelance photographer in Lagos."},
        headers={**headers, "Idempotency-Key": key},
    )
    assert r.status_code == 202, r.text
    return r.json()["data"]


def built(client, db, headers, queue, key):
    data = create(client, headers, queue, key)
    run, _f, _s = run_with(DIRECTION, answer(corpus("portfolio-developer")), MEMORY)
    assert work(db, queue.jobs[-1], run) == "succeeded"
    return data


def job_views(client, headers, job_id):
    status = client.get(f"/api/v1/jobs/{job_id}/status", headers=headers)
    frames = parse(sse(client, f"/api/v1/jobs/{job_id}/events", headers))
    return status, [
        {"id": "<stream id>" if i else None, "event": e, "data": d} for i, e, d in frames
    ]


def scripted(*script) -> Run:
    return run_with(*script)[0]


def test_job_failure_codes(pg_client, db_session, api_and_engine, monkeypatch):  # noqa: F811
    queue = api_and_engine
    monkeypatch.setattr(settings, "SITE_ENGINE_IMPROVE_PASS", False)
    cap = Recorder("site-chat/gaps")
    tenant, _u, headers = new_tenant(db_session, "enterprise")

    password = corpus("portfolio-developer").model_dump(mode="json")
    password["pages"][0]["sections"][0][
        "html"
    ] = '<h1>Sign in</h1><input type="password" name="password">'
    from app.site_builder.bundle.model import validate_bundle

    password_bundle, errors = validate_bundle(password)
    assert password_bundle is not None, errors
    good = answer(corpus("portfolio-developer"))
    cut = good[: len(good) // 2]
    unsafe = answer(corpus("restaurant", unsafe=True))
    creds = answer(password_bundle)
    builds = {
        "invalid-output": [DIRECTION, "@@section page=/nowhere id=nothing\n<p>x</p>\n@@end\n"],
        "unsafe-output": [DIRECTION, unsafe, unsafe, unsafe],
        "unsafe-output-password-box": [DIRECTION, creds, creds, creds],
        "output-truncated": [
            DIRECTION,
            response(cut, "length"),
            response(cut, "length"),
            response(cut, "length"),
        ],
        "empty-output": [DIRECTION, "", "", ""],
        "model-error": [ModelCallError("provider rejected the call", status=500)],
        "provider-unavailable": [ProviderUnavailable("no client")],
        "timed-out": [ModelCallError("too slow", timed_out=True)],
        "request-declined": [
            DIRECTION,
            "@@reply\nI cannot build a page that copies a bank's sign-in.\n@@end\n",
        ],
        "internal-error": [RuntimeError("boom")],
    }
    n = 0
    for label, script in builds.items():
        n += 1
        data = create(pg_client, headers, queue, f"gaps-build-{n:04d}")
        outcome = work(db_session, queue.jobs[-1], scripted(*script))
        status, frames = job_views(pg_client, headers, data["job_id"])
        cap.ref(data["job_id"], "<job id>")
        cap.save(f"gaps-{n:02d}-build-failed-{label}", "GET", "/api/v1/jobs/<job id>/status", status,
                 body={"status_body": status.json(), "events": frames},
                 note=MODEL + f"Both reads of one failed build (worker outcome `{outcome}`): the polled body and the event stream.")  # fmt: skip

    data = built(pg_client, db_session, headers, queue, "gaps-edit-base")
    site_id, thread_id = data["site_id"], data["thread_id"]
    site = db_session.get(Site, UUID(site_id))

    class Mover(FakeLLM):
        """Saves another version while the "model" is answering, like a second tab."""

        def stream(self, **kw):
            head = SiteService(db_session).get(tenant.id, UUID(site_id)).draft_version_id
            current = dict(
                db_session.get(
                    __import__("app.db.models.site", fromlist=["x"]).SiteVersion, head
                ).bundle
            )
            current = __import__("copy").deepcopy(current)
            current["pages"][0]["sections"][0][
                "html"
            ] = f"<h1>Edited in another tab {len(self.calls)}</h1>"
            SiteService(db_session).save_bundle_version(
                tenant.id, UUID(site_id), current, author_type=VersionAuthor.USER,
                source=VersionSource.DIRECT, base_version_id=head)  # fmt: skip
            return super().stream(**kw)

    hero = (
        site
        and db_session.get(
            __import__("app.db.models.site", fromlist=["x"]).SiteVersion, site.draft_version_id
        ).bundle
    )
    first = hero["pages"][0]["sections"][0]
    change = edit_answer(
        f"@@replace id={first['id']}", "<h1>A new heading</h1>", reply="Changed it."
    )
    bad = edit_answer("@@replace id=nothing-like-this", "<h1>x</h1>", reply="Done.")

    def mover() -> Run:
        fake = Mover(script=[change], provider="anthropic")
        return Run(emit=CollectingEmitter(), client_for=lambda _p: fake)

    edits = {
        "site-changed": mover(),
        "cannot-apply": scripted(bad, bad, bad, MEMORY),
        "question-no-change": scripted(edit_answer(reply="Which heading do you mean?"), MEMORY),
    }
    for label, run in edits.items():
        n += 1
        r = pg_client.post(f"/api/v1/threads/{thread_id}/messages", json={"text": "Change the heading."},
                           headers={**headers, "Idempotency-Key": f"gaps-edit-{n:04d}"})  # fmt: skip
        assert r.status_code == 202, r.text
        job_id = r.json()["data"]["job_id"]
        outcome = work(db_session, queue.jobs[-1], run)
        status, frames = job_views(pg_client, headers, job_id)
        cap.ref(job_id, "<job id>")
        cap.save(f"gaps-{n:02d}-edit-{label}", "GET", "/api/v1/jobs/<job id>/status", status,
                 body={"status_body": status.json(), "events": frames},
                 note=MODEL + f"An edit (worker outcome `{outcome}`): the polled body and the event stream.")  # fmt: skip


def test_stream_keepalive_and_expired_stream(
    pg_client, db_session, api_and_engine, monkeypatch  # noqa: F811
):
    queue = api_and_engine
    cap = Recorder("site-chat/gaps")
    _t, _u, headers = new_tenant(db_session, "enterprise")
    store = RedisEventStore(settings.REDIS_URL)
    events.set_store(store)

    holding = HoldingRunner()
    set_runner(holding)
    data = make_project(pg_client, headers, key="gaps-keepalive")
    monkeypatch.setattr(router_module, "MAX_STREAM_S", 14)
    started = time.monotonic()
    text = sse(pg_client, f"/api/v1/jobs/{data['job_id']}/events", headers)
    waited = round(time.monotonic() - started, 1)
    cap.save("gaps-20-stream-keepalive", "GET", "/api/v1/jobs/<job id>/events", status=200, body={"stream": text},
             note=f"Real Redis stream, a job left queued. The read took {waited}s; the server's maximum stream "
                  "length was cut to 14s so the capture ends (the 15s keep-alive wait is the real one).")  # fmt: skip
    monkeypatch.setattr(router_module, "MAX_STREAM_S", 600)

    from app.site_builder.engine.jobs import EngineJobRunner

    set_runner(EngineJobRunner(queue))
    _t2, _u2, h2 = new_tenant(db_session, "enterprise")
    ok = built(pg_client, db_session, h2, queue, "gaps-expired-ok")
    bad = create(pg_client, h2, queue, "gaps-expired-bad")
    work(db_session, queue.jobs[-1], scripted(DIRECTION, "not a website", "not a website"))
    import redis

    client = redis.Redis.from_url(settings.REDIS_URL)
    for n, (label, item) in enumerate((("succeeded", ok), ("failed", bad)), start=21):
        job_id = item["job_id"]
        assert client.delete(events.stream_key(job_id)) == 1
        text = sse(pg_client, f"/api/v1/jobs/{job_id}/events", h2)
        for frame in parse(text):
            if frame[2].get("version_id"):
                cap.ref(frame[2]["version_id"], "<version id>")
        cap.save(f"gaps-{n}-stream-expired-{label}", "GET", "/api/v1/jobs/<job id>/events", status=200, body={"stream": text},
                 note=f"The job's Redis stream was deleted (as after its 24 hours), then the stream opened: a {label} job. " + MODEL)  # fmt: skip


def test_slots_over_http(pg_client, db_session, api_and_engine, monkeypatch):  # noqa: F811
    cap = Recorder("site-chat/gaps")
    fake_upload(monkeypatch)
    holding = HoldingRunner()
    set_runner(holding)
    tenant, _u, headers = new_tenant(db_session)
    other, _u2, other_headers = new_tenant(db_session)

    def project(h, key, t):
        from app.db.models.site import SiteGenerationJob
        from app.site_builder import ledger

        data = make_project(pg_client, h, key=key)
        ledger.record_failure(
            db_session,
            db_session.get(SiteGenerationJob, UUID(data["job_id"])),
            code="x",
            message="y",
        )
        html = '<h1>Hi</h1><img data-slot="hero" alt=""><img data-slot="side" alt="">'
        SiteService(db_session).save_bundle_version(
            t.id, UUID(data["site_id"]), bundle(pages=[page("/", [section("hero", html)])]),
            author_type=VersionAuthor.AI, source=VersionSource.GENERATE, base_version_id=None)  # fmt: skip
        db_session.commit()
        return data["site_id"]

    mine = project(headers, "gaps-slot-mine", tenant)
    elsewhere = project(headers, "gaps-slot-else", tenant)
    theirs = project(other_headers, "gaps-slot-their", other)

    def offering(t, seq, name, image):
        row = Offering(tenant_id=t.id, seq=seq, kind="product", availability="in_stock", name=name,
                       price_mode="fixed", price=100)  # fmt: skip
        db_session.add(row)
        db_session.flush()
        if image:
            db_session.add(OfferingImage(offering_id=row.id, tenant_id=t.id, position=0, cloudinary_public_id="p",
                                         url="https://res.cloudinary.com/example/image/upload/v1/cake.jpg"))  # fmt: skip
        db_session.commit()
        return str(row.id)

    cake = offering(tenant, 1, "Cake", True)
    bare = offering(tenant, 2, "Bare", False)
    foreign = offering(other, 1, "Their cake", True)
    up = {
        label: pg_client.post(
            f"{P}/{sid}/uploads", files={"file": ("a.png", png(), "image/png")}, headers=h
        ).json()["data"]["id"]
        for label, sid, h in (
            ("mine", mine, headers),
            ("elsewhere", elsewhere, headers),
            ("theirs", theirs, other_headers),
        )
    }
    note = "Cloudinary is a fake; everything else is the real app."

    def put(name, slot, body, shown):
        r = pg_client.put(f"{P}/{mine}/slots/{slot}", json=body, headers=headers)
        cap.save(
            name,
            "PUT",
            f"/api/v1/projects/<site id>/slots/{slot}",
            r,
            request={**body, "ref": shown},
            note=note,
        )
        return r

    cap.ref(mine, "<site id>")
    cap.ref(cake, "<offering id>")
    put(
        "gaps-30-set-slot-offering",
        "side",
        {"kind": "offering", "ref": cake, "alt": "Our cake"},
        "<offering id>",
    )
    put(
        "gaps-31-set-slot-offering-has-no-image",
        "side",
        {"kind": "offering", "ref": bare, "alt": "x"},
        "<offering with no photo>",
    )
    put(
        "gaps-32-set-slot-other-tenants-offering",
        "side",
        {"kind": "offering", "ref": foreign, "alt": "x"},
        "<another tenant's offering>",
    )
    put(
        "gaps-33-set-slot-other-tenants-upload",
        "hero",
        {"kind": "upload", "ref": up["theirs"], "alt": "x"},
        "<another tenant's upload>",
    )
    put(
        "gaps-34-set-slot-upload-of-another-project",
        "hero",
        {"kind": "upload", "ref": up["elsewhere"], "alt": "x"},
        "<upload of another project>",
    )
    assert (
        put(
            "gaps-35-set-slot-upload",
            "hero",
            {"kind": "upload", "ref": up["mine"], "alt": "Fresh loaves"},
            "<upload id>",
        ).status_code
        == 200
    )

    published = pg_client.post(f"{URL}/{mine}/publish", headers=headers)
    assert published.status_code == 200, published.text
    r = by_host(pg_client, host_of(published.json()["data"]))
    cap.save("gaps-36-by-host-slot-addresses", "GET", "/api/v1/public/sites/by-host?host=mama-tolu.sites.test", r,
             body={"state": r.json()["state"], "bundle.assets": r.json()["bundle"]["assets"]},
             note=note + " The public answer (renderer key) cut to `bundle.assets`: a filled slot's `ref` is the picture's address.")  # fmt: skip


def test_owner_photo_placed_by_the_assistant(
    pg_client, db_session, api_and_engine, monkeypatch  # noqa: F811
):
    queue = api_and_engine
    cap = Recorder("site-chat/gaps")
    fake_upload(monkeypatch)
    _t, _u, headers = new_tenant(db_session, "enterprise")
    data = built(pg_client, db_session, headers, queue, "gaps-photo-base")
    att = pg_client.post(
        "/api/v1/chat-attachments", files={"file": ("me.png", png(), "image/png")}, headers=headers
    )
    assert att.status_code == 201, att.text
    r = pg_client.post(f"/api/v1/threads/{data['thread_id']}/messages",
                       json={"text": "Put this photo of me on the first project.", "attachment_ids": [att.json()["data"]["id"]]},
                       headers={**headers, "Idempotency-Key": "gaps-photo-0001"})  # fmt: skip
    assert r.status_code == 202, r.text
    job_id = r.json()["data"]["job_id"]
    run = scripted(
        edit_answer(
            '@@slot id=work-one alt="The photographer at the desk" use=image-1', reply="Added it."
        ),
        MEMORY,
    )
    assert work(db_session, queue.jobs[-1], run) == "succeeded"
    status, frames = job_views(pg_client, headers, job_id)
    note = (
        MODEL
        + "Cloudinary is a fake; AI pictures are switched off in this run. The model tied the attached picture to a space."
    )
    cap.ref(job_id, "<job id>")
    cap.save("gaps-40-owner-photo-job", "GET", "/api/v1/jobs/<job id>/status", status,
             body={"status_body": status.json(), "events": frames}, note=note)  # fmt: skip
    slots = pg_client.get(f"{P}/{data['site_id']}/slots", headers=headers)
    cap.save(
        "gaps-41-owner-photo-slots", "GET", "/api/v1/projects/<site id>/slots", slots, note=note
    )


def test_quality_check_that_never_answers(
    pg_client, db_session, api_and_engine, monkeypatch  # noqa: F811
):
    cap = Recorder("site-chat/gaps")
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(8)
    accepted: list = []

    def accept() -> None:
        while True:
            try:
                accepted.append(server.accept()[0])
            except OSError:
                return

    threading.Thread(target=accept, daemon=True).start()
    monkeypatch.setattr(settings, "SITE_QA_GATE", "enforce")
    monkeypatch.setattr(settings, "SITE_QA_URL", f"http://127.0.0.1:{server.getsockname()[1]}")
    monkeypatch.setattr(settings, "SITE_QA_TOKEN", "q" * 32)
    key = Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    monkeypatch.setattr(settings, "SITE_PREVIEW_PRIVATE_KEY", key.decode())  # a throwaway key
    from tests.site_builder.test_bundle_form_intake import site_with_bundle

    _t, headers, sid = site_with_bundle(pg_client, db_session, bundle())
    started = time.monotonic()
    r = pg_client.post(f"{URL}/{sid}/publish", headers=headers)
    waited = round(time.monotonic() - started)
    server.close()
    for conn in accepted:
        conn.close()
    cap.save("gaps-50-publish-qa-never-answers", "POST", "/api/v1/sites/<site id>/publish", r,
             note=f"A local socket accepted the quality-check request and never answered. The publish request "
                  f"took {waited}s before this answer ({len(accepted)} connection(s)). Default timeout settings; a throwaway preview key.")  # fmt: skip
    print("elapsed", waited, "connections", len(accepted))
