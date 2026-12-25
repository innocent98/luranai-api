"""The chat-first project API: projects, threads, messages, jobs, events, history, credits.

Every response body is also checked against the contract models in `app/schemas/site_chat.py`, so the
router and the contract (and so the FE guide) cannot drift apart.
"""

import json
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.api.v1.endpoints import site_chat as router_module
from app.db.models.site import (
    Site,
    SiteGenerationJob,
    SiteJobKind,
    SiteJobStatus,
    VersionAuthor,
    VersionSource,
)
from app.db.models.site_chat import ChatRole, SiteMessage, SiteThread
from app.db.models.tenant import TenantCapabilities
from app.db.models.user import UserRole
from app.services.plan_catalog import build_plan_rows
from app.schemas.site_chat import (
    CONTRACT_MODELS,
    CreditsExhaustedBody,
    ErrorBody,
    JobInProgressBody,
    SiteChangedBody,
)
from app.site_builder import ledger
from app.site_builder.chat import events
from app.site_builder.chat.events import MemoryEventStore
from app.site_builder.chat.runner import ChatJob, UnavailableRunner, set_runner
from app.site_builder.chat.sink import sink_for
from app.site_builder.service import SiteService
from tests.site_builder.bundle_helpers import bundle
from tests.site_builder.conftest import new_tenant

# The `owner` fixture is a Professional tenant: its allowances are read from the plan catalog, never
# written out, so a change of the plan numbers cannot break these tests.
_PRO = next(row for row in build_plan_rows() if row["tier"] == "professional")
ALLOWANCE = _PRO["max_site_credits_per_month"]
PICTURES = _PRO["max_site_ai_images_per_month"]

KEY = "chat-key-0001"
P = "/api/v1/projects"


class HoldingRunner:
    """Accepts every job and leaves it queued, like an engine that is still working."""

    is_stub = False

    def __init__(self) -> None:
        self.submitted: list[ChatJob] = []

    def submit(self, job, sink) -> None:
        self.submitted.append(job)


class ExplodingRunner:
    is_stub = False

    def submit(self, job, sink) -> None:
        raise RuntimeError("queue is down")


@pytest.fixture(autouse=True)
def isolated_engine(monkeypatch, db_session):
    store = MemoryEventStore()
    events.set_store(store)
    # The default runner is the real engine, which queues onto Redis; these tests that nothing runs get
    # the stand-in that ends every job as `engine_unavailable` (`holding` replaces it where needed).
    set_runner(UnavailableRunner())

    @contextmanager
    def shared_session():
        yield db_session

    monkeypatch.setattr(router_module, "_open_session", shared_session)
    # A stream that would wait forever ends in 3 s instead of hanging the test run.
    monkeypatch.setattr(router_module, "MAX_STREAM_S", 3)
    monkeypatch.setattr(router_module, "READ_BLOCK_MS", 100)
    yield store
    events.set_store(None)
    set_runner(None)


@pytest.fixture
def holding():
    runner = HoldingRunner()
    set_runner(runner)
    return runner


def check(body: dict, model: str):
    CONTRACT_MODELS[model].model_validate(body)  # type: ignore[attr-defined]
    return body


def post_project(pg_client, headers, prompt="A bakery in Lagos that sells puff puff.", key=KEY):
    return pg_client.post(P, json={"prompt": prompt}, headers={**headers, "Idempotency-Key": key})


def make_project(pg_client, headers, key=KEY):
    r = post_project(pg_client, headers, key=key)
    assert r.status_code == 202, r.text
    return r.json()["data"]


def give_head(db, tenant, site_id, **kw):
    return SiteService(db).save_bundle_version(
        tenant.id,
        UUID(str(site_id)),
        bundle(),
        author_type=kw.pop("author_type", VersionAuthor.AI),
        source=kw.pop("source", VersionSource.GENERATE),
        base_version_id=kw.pop("base", None),
        **kw,
    )


# --- create project ---------------------------------------------------------------------------


def test_create_project_saves_the_first_message_and_a_queued_job(
    pg_client, db_session, owner, holding
):
    tenant, user, headers = owner
    r = post_project(pg_client, headers)
    assert r.status_code == 202, r.text
    data = check(r.json(), "Envelope[ProjectCreated]")["data"]
    site = db_session.get(Site, UUID(data["site_id"]))
    # the title is the business name (the tenant's), not the request text
    assert site.tenant_id == tenant.id and site.name == tenant.display_name
    job = db_session.get(SiteGenerationJob, UUID(data["job_id"]))
    assert job.kind == SiteJobKind.GENERATE and job.status == SiteJobStatus.QUEUED
    assert job.requested_by_user_id == user.id
    message = db_session.get(SiteMessage, UUID(data["message_id"]))
    assert message.role == ChatRole.USER and message.job_id == job.id
    assert message.text.startswith("A bakery") and str(message.thread_id) == data["thread_id"]
    thread = db_session.get(SiteThread, message.thread_id)
    assert thread.site_id == site.id and thread.title.startswith("A bakery")
    assert [j.job_id for j in holding.submitted] == [job.id]
    assert holding.submitted[0].kind == "generate"


def _created_site(
    pg_client, db_session, headers, key, prompt="A bakery in Lagos that sells puff puff."
):
    r = post_project(pg_client, headers, prompt=prompt, key=key)
    assert r.status_code == 202, r.text
    return db_session.get(Site, UUID(r.json()["data"]["site_id"]))


def test_title_and_address_come_from_the_business_name_not_the_prompt(
    pg_client, db_session, owner, holding
):
    tenant, _, headers = owner
    tenant.display_name = "Mama Nkechi's Kitchen"
    db_session.flush()
    site = _created_site(pg_client, db_session, headers, "naming-key-0001")
    assert site.name == "Mama Nkechi's Kitchen"
    assert site.slug == "mama-nkechis-kitchen"
    assert "bakery" not in site.slug
    # the engine's brief states the business name, never the request text
    from app.site_builder.engine.brief import build_brief

    assert build_brief(db_session, site, "x").business["name"] == "Mama Nkechi's Kitchen"


def test_a_second_site_for_the_same_business_gets_a_numbered_address(
    pg_client, db_session, owner, holding
):
    tenant, _, headers = owner
    tenant.display_name = "Glow Salon"
    db_session.flush()
    first = _created_site(pg_client, db_session, headers, "naming-key-0002")
    second = _created_site(pg_client, db_session, headers, "naming-key-0003", prompt="Another one")
    assert (first.slug, second.slug) == ("glow-salon", "glow-salon-2")
    assert first.name == second.name == "Glow Salon"


@pytest.mark.parametrize("display_name", ["", "   ", "🍕🍕🍕", "!!!"])
def test_with_no_usable_business_name_the_request_text_is_the_fallback(
    pg_client, db_session, owner, holding, display_name
):
    tenant, _, headers = owner
    tenant.display_name = display_name
    db_session.flush()
    site = _created_site(pg_client, db_session, headers, "naming-key-0004")
    assert site.name.startswith("A bakery in Lagos")
    assert site.slug.startswith("a-bakery-in-lagos")


def test_the_address_does_not_follow_a_later_change_of_the_business_name(
    pg_client, db_session, owner, holding
):
    tenant, _, headers = owner
    tenant.display_name = "Glow Salon"
    db_session.flush()
    site = _created_site(pg_client, db_session, headers, "naming-key-0005")
    tenant.display_name = "Something Else Entirely"
    db_session.flush()
    db_session.refresh(site)
    assert (site.name, site.slug) == ("Glow Salon", "glow-salon")


def test_the_stub_engine_ends_the_job_as_engine_unavailable(pg_client, db_session, owner):
    """With no real engine wired, every job fails cleanly, free of charge, with a message."""
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    job = db_session.get(SiteGenerationJob, UUID(data["job_id"]))
    db_session.refresh(job)
    assert job.status == SiteJobStatus.FAILED and job.error_code == "engine_unavailable"
    reply = db_session.query(SiteMessage).filter_by(job_id=job.id, role=ChatRole.ASSISTANT).one()
    assert reply.error_code == "engine_unavailable" and reply.text
    last = events.get_store().last(job.id)
    assert last["type"] == "error" and last["code"] == "engine_unavailable"
    body = pg_client.get(f"/api/v1/jobs/{job.id}/status", headers=headers).json()
    out = check(body, "Envelope[JobOut]")["data"]
    assert out["status"] == "failed" and out["error"]["code"] == "engine_unavailable"
    assert out["poll_after_ms"] is None


def test_a_runner_that_raises_still_ends_the_job(pg_client, db_session, owner):
    set_runner(ExplodingRunner())
    _, _, headers = owner
    data = make_project(pg_client, headers)
    job = db_session.get(SiteGenerationJob, UUID(data["job_id"]))
    db_session.refresh(job)
    assert job.status == SiteJobStatus.FAILED and job.error_code == "engine_unavailable"


def test_create_project_replay_returns_the_same_ids_and_spends_nothing(
    pg_client, db_session, owner, holding
):
    _, _, headers = owner
    first = make_project(pg_client, headers)
    again = post_project(pg_client, headers)
    assert again.status_code == 200
    assert check(again.json(), "Envelope[ProjectCreated]")["data"] == first
    assert db_session.query(SiteGenerationJob).count() == 1
    assert len(holding.submitted) == 1


def test_a_key_reused_for_another_prompt_is_refused(pg_client, owner, holding):
    _, _, headers = owner
    make_project(pg_client, headers)
    r = post_project(pg_client, headers, prompt="Something else entirely")
    assert r.status_code == 409 and r.json()["code"] == "idempotency_key_reused"


@pytest.mark.parametrize("key", [None, "short", "has space in it"])
def test_idempotency_key_is_required(pg_client, owner, key):
    _, _, headers = owner
    h = dict(headers)
    if key:
        h["Idempotency-Key"] = key
    r = pg_client.post(P, json={"prompt": "A site"}, headers=h)
    assert r.status_code == 422 and r.json()["code"] == "idempotency_key_required"


def test_blank_prompt_is_a_validation_error(pg_client, owner):
    _, _, headers = owner
    r = pg_client.post(P, json={"prompt": ""}, headers={**headers, "Idempotency-Key": KEY})
    assert r.status_code == 422 and isinstance(r.json()["detail"], list)
    r = pg_client.post(P, json={"prompt": "   "}, headers={**headers, "Idempotency-Key": KEY})
    assert r.status_code == 422 and r.json()["code"] == "prompt_empty"


def test_the_plan_project_count_is_enforced_and_leaves_no_orphan(pg_client, db_session, holding):
    tenant, _, headers = new_tenant(db_session, "free")
    make_project(pg_client, headers, key="chat-key-0001")
    r = post_project(pg_client, headers, key="chat-key-0002")
    assert r.status_code == 403
    assert check(r.json(), "SiteLimitReachedBody")["code"] == "site_limit_reached"
    assert db_session.query(Site).filter_by(tenant_id=tenant.id).count() == 1
    assert db_session.query(SiteGenerationJob).filter_by(tenant_id=tenant.id).count() == 1


def test_a_plan_without_the_builder_is_refused(pg_client, db_session, owner):
    tenant, _, headers = owner
    caps = db_session.query(TenantCapabilities).filter_by(tenant_id=tenant.id).one()
    caps.max_sites = 0
    caps.override_flags = {"max_sites": True}
    db_session.commit()
    r = post_project(pg_client, headers)
    assert r.status_code == 403
    assert check(r.json(), "FeatureNotInPlanBody")["code"] == "feature_not_in_plan"
    assert db_session.query(Site).filter_by(tenant_id=tenant.id).count() == 0


def test_exhausted_credits_answer_402_and_create_nothing(pg_client, db_session, owner, monkeypatch):
    tenant, _, headers = owner
    monkeypatch.setattr("app.site_builder.usage.credits_spent", lambda *a, **k: ALLOWANCE)
    r = post_project(pg_client, headers)
    assert r.status_code == 402
    body = check(r.json(), "CreditsExhaustedBody")
    assert (
        body["remaining"] == 0
        and body["allowance"] == ALLOWANCE
        and body["upgrade_tier"] == "growth"
    )
    assert db_session.query(Site).filter_by(tenant_id=tenant.id).count() == 0


# --- reading projects, cross-tenant -----------------------------------------------------------


def test_list_and_get_project_carry_the_chat_fields(pg_client, owner, holding):
    _, _, headers = owner
    data = make_project(pg_client, headers)
    listing = check(pg_client.get(P, headers=headers).json(), "ListEnvelope[ProjectOut]")["data"]
    assert [p["id"] for p in listing] == [data["site_id"]]
    one = check(
        pg_client.get(f"{P}/{data['site_id']}", headers=headers).json(), "Envelope[ProjectOut]"
    )
    assert one["data"]["thread_count"] == 1
    assert one["data"]["active_job_id"] == data["job_id"]
    assert one["data"]["last_message_at"] is not None
    assert "blueprint" not in one["data"]


def test_projects_list_the_pages_of_their_head(pg_client, owner, holding, db_session):
    """`pages` feeds the preview's page picker: empty before the first version, then the head's pages."""
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    before = pg_client.get(f"{P}/{data['site_id']}", headers=headers).json()["data"]
    assert before["pages"] == []
    ledger.record_failure(
        db_session, db_session.get(SiteGenerationJob, UUID(data["job_id"])), code="x", message="y"
    )
    doc = slotted_bundle()
    doc["pages"].append(
        {
            "path": "/about",
            "title": "About us",
            "description": "Who we are.",
            "sections": [{"id": "story", "html": "<h2>Our story</h2>"}],
        }
    )
    SiteService(db_session).save_bundle_version(
        tenant.id,
        UUID(data["site_id"]),
        doc,
        author_type=VersionAuthor.AI,
        source=VersionSource.GENERATE,
        base_version_id=None,
    )
    db_session.commit()
    expected = [{"path": p["path"], "title": p["title"]} for p in doc["pages"]]
    one = pg_client.get(f"{P}/{data['site_id']}", headers=headers).json()["data"]
    listed = pg_client.get(P, headers=headers).json()["data"][0]
    assert one["pages"] == expected and listed["pages"] == expected
    assert [p["path"] for p in expected] == ["/", "/about"]


def test_another_tenants_ids_answer_404_on_every_endpoint(pg_client, db_session, owner, holding):
    """Cross-tenant: 404 with the same body as a missing id, never 403, on every route."""
    _, _, mine = owner
    data = make_project(pg_client, mine)
    give_head(db_session, owner[0], data["site_id"])
    _, _, theirs = new_tenant(db_session, "professional")
    site, thread, job = data["site_id"], data["thread_id"], data["job_id"]
    ghost = str(uuid4())
    calls = [
        ("get", f"{P}/{site}", None, "site_not_found"),
        ("get", f"{P}/{site}/threads", None, "site_not_found"),
        ("post", f"{P}/{site}/threads", {}, "site_not_found"),
        ("get", f"/api/v1/threads/{thread}/messages", None, "thread_not_found"),
        ("post", f"/api/v1/threads/{thread}/messages", {"text": "hi"}, "thread_not_found"),
        ("get", f"/api/v1/jobs/{job}/status", None, "job_not_found"),
        ("get", f"/api/v1/jobs/{job}/events", None, "job_not_found"),
        ("get", f"{P}/{site}/versions", None, "site_not_found"),
        ("post", f"{P}/{site}/versions/{ghost}/restore", None, "site_not_found"),
    ]
    for method, path, body, code in calls:
        headers = {**theirs, "Idempotency-Key": KEY}
        r = getattr(pg_client, method)(
            path, headers=headers, **({"json": body} if body is not None else {})
        )
        assert r.status_code == 404, (method, path, r.text)
        assert r.json()["code"] == code, (method, path)
        missing = path.replace(site, ghost).replace(thread, ghost).replace(job, ghost)
        r2 = getattr(pg_client, method)(
            missing, headers=headers, **({"json": body} if body is not None else {})
        )
        assert r2.status_code == 404 and r2.json()["code"] == code, (method, missing)
        assert r.json() == r2.json()
    assert pg_client.get(P, headers=theirs).json() == {"data": []}


# --- threads and messages ---------------------------------------------------------------------


def test_create_and_list_threads(pg_client, owner, holding):
    _, _, headers = owner
    data = make_project(pg_client, headers)
    r = pg_client.post(f"{P}/{data['site_id']}/threads", json={}, headers=headers)
    assert r.status_code == 201
    created = check(r.json(), "Envelope[ThreadOut]")["data"]
    assert created["title"] == "New chat" and created["message_count"] == 0
    named = pg_client.post(
        f"{P}/{data['site_id']}/threads", json={"title": "Footer ideas"}, headers=headers
    )
    assert named.json()["data"]["title"] == "Footer ideas"
    listing = check(
        pg_client.get(f"{P}/{data['site_id']}/threads", headers=headers).json(),
        "ListEnvelope[ThreadOut]",
    )["data"]
    assert len(listing) == 3
    # Newest activity first: the two new empty threads (by creation time), then the first chat.
    assert listing[-1]["id"] == data["thread_id"] and listing[-1]["message_count"] == 1
    assert [t["title"] for t in listing[:2]] == ["Footer ideas", "New chat"]


def send(pg_client, headers, thread_id, text="Make the hero blue", key="msg-key-0001", **extra):
    return pg_client.post(
        f"/api/v1/threads/{thread_id}/messages",
        json={"text": text, **extra},
        headers={**headers, "Idempotency-Key": key},
    )


def finish_first_job(db, data, tenant):
    """Close the build job and give the project a head version, as the engine would."""
    job = db.get(SiteGenerationJob, UUID(data["job_id"]))
    ledger.record_failure(db, job, code="x", message="y")
    db.commit()
    return give_head(db, tenant, data["site_id"])


def test_a_message_while_a_job_runs_is_refused_with_the_job_id(pg_client, owner, holding):
    _, _, headers = owner
    data = make_project(pg_client, headers)
    r = send(pg_client, headers, data["thread_id"])
    assert r.status_code == 409
    body = check(r.json(), "JobInProgressBody")
    assert body["code"] == "job_in_progress" and body["job_id"] == data["job_id"]
    assert JobInProgressBody.model_validate(body)


def test_send_message_starts_an_edit_job(pg_client, db_session, owner, holding):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    head = finish_first_job(db_session, data, tenant)
    r = send(pg_client, headers, data["thread_id"], selected={"page": "/", "id": "hero"})
    assert r.status_code == 202, r.text
    out = check(r.json(), "Envelope[MessageAccepted]")["data"]
    job = db_session.get(SiteGenerationJob, UUID(out["job_id"]))
    assert job.kind == SiteJobKind.EDIT and job.status == SiteJobStatus.QUEUED
    message = db_session.get(SiteMessage, UUID(out["message_id"]))
    assert message.selected == {"page": "/", "id": "hero"} and message.version_id == head.id
    submitted = holding.submitted[-1]
    assert submitted.kind == "edit" and submitted.base_version_id == head.id
    assert submitted.selected == {"page": "/", "id": "hero"}


def test_send_message_replay_does_not_start_a_second_job(pg_client, db_session, owner, holding):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    finish_first_job(db_session, data, tenant)
    first = send(pg_client, headers, data["thread_id"])
    again = send(pg_client, headers, data["thread_id"])
    assert first.status_code == 202 and again.status_code == 200
    assert again.json() == first.json()
    other = send(pg_client, headers, data["thread_id"], text="Different")
    assert other.status_code == 409 and other.json()["code"] == "idempotency_key_reused"
    assert db_session.query(SiteGenerationJob).filter_by(kind=SiteJobKind.EDIT).count() == 1


def test_a_stale_base_version_is_refused_and_nothing_is_spent(
    pg_client, db_session, owner, holding
):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    head = finish_first_job(db_session, data, tenant)
    r = send(pg_client, headers, data["thread_id"], base_version_id=str(uuid4()))
    assert r.status_code == 409
    body = check(r.json(), "SiteChangedBody")
    assert SiteChangedBody.model_validate(body)
    assert body["head_version_id"] == str(head.id) and body["head_version_no"] == 1
    assert db_session.query(SiteGenerationJob).filter_by(kind=SiteJobKind.EDIT).count() == 0
    ok = send(
        pg_client, headers, data["thread_id"], base_version_id=str(head.id), key="msg-key-0002"
    )
    assert ok.status_code == 202


def test_message_validation(pg_client, owner):
    _, _, headers = owner
    r = pg_client.post(
        f"/api/v1/threads/{uuid4()}/messages",
        json={"text": ""},
        headers={**headers, "Idempotency-Key": KEY},
    )
    assert r.status_code == 422 and isinstance(r.json()["detail"], list)


def test_message_credits_exhausted(pg_client, db_session, owner, holding, monkeypatch):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    finish_first_job(db_session, data, tenant)
    monkeypatch.setattr("app.site_builder.usage.credits_spent", lambda *a, **k: 5000)
    r = send(pg_client, headers, data["thread_id"])
    assert r.status_code == 402 and check(r.json(), "CreditsExhaustedBody")
    assert CreditsExhaustedBody.model_validate(r.json())


def test_first_message_after_a_failed_build_builds_again(pg_client, db_session, owner, holding):
    """A project that never got a version retries as a generate, not an edit."""
    _, _, headers = owner
    data = make_project(pg_client, headers)
    ledger.record_failure(
        db_session, db_session.get(SiteGenerationJob, UUID(data["job_id"])), code="x", message="y"
    )
    db_session.commit()
    out = send(pg_client, headers, data["thread_id"]).json()["data"]
    assert db_session.get(SiteGenerationJob, UUID(out["job_id"])).kind == SiteJobKind.GENERATE


def test_messages_page_newest_first_and_report_the_active_job(
    pg_client, db_session, owner, holding
):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    finish_first_job(db_session, data, tenant)
    thread = UUID(data["thread_id"])
    base = datetime(2099, 1, 1, tzinfo=UTC)
    for n in range(5):
        db_session.add(
            SiteMessage(
                thread_id=thread,
                tenant_id=tenant.id,
                role=ChatRole.ASSISTANT if n % 2 else ChatRole.USER,
                text=f"m{n}",
                created_at=base.replace(minute=n),
            )
        )
    db_session.commit()
    first = check(
        pg_client.get(f"/api/v1/threads/{thread}/messages?limit=3", headers=headers).json(),
        "MessagePage",
    )
    texts = [m["text"] for m in first["data"]]
    assert texts == sorted(texts)  # oldest first within the page
    assert first["meta"]["next_before"] is not None
    older = pg_client.get(
        f"/api/v1/threads/{thread}/messages?limit=100&before={first['meta']['next_before']}",
        headers=headers,
    ).json()
    check(older, "MessagePage")
    assert older["meta"]["next_before"] is None
    seen = {m["id"] for m in first["data"]} | {m["id"] for m in older["data"]}
    assert len(seen) == 6  # 5 added + the original prompt, no overlap and nothing missing
    assert first["meta"]["active_job_id"] is None
    send(pg_client, headers, data["thread_id"])
    busy = pg_client.get(f"/api/v1/threads/{thread}/messages", headers=headers).json()
    assert busy["meta"]["active_job_id"] is not None


# --- jobs and events --------------------------------------------------------------------------


def sse(pg_client, path, headers, **kw):
    with pg_client.stream("GET", path, headers=headers, **kw) as r:
        assert r.status_code == 200, r.read()
        assert r.headers["content-type"].startswith("text/event-stream")
        return r.read().decode()


def parse(body: str):
    out = []
    for block in body.split("\n\n"):
        fields = dict(
            line.split(": ", 1)
            for line in block.splitlines()
            if ": " in line and not line.startswith(":")
        )
        if "event" in fields:
            out.append((fields.get("id"), fields["event"], json.loads(fields["data"])))
    return out


def test_events_stream_in_order_and_end_on_done(pg_client, owner, holding):
    _, _, headers = owner
    data = make_project(pg_client, headers)
    job = UUID(data["job_id"])
    events.emit(job, {"type": "message_delta", "text": "Hello"})
    events.emit(job, {"type": "section_ready", "page": "/", "id": "hero"})
    events.emit(job, {"type": "done"})
    body = sse(pg_client, f"/api/v1/jobs/{job}/events", headers)
    got = parse(body)
    assert [e[1] for e in got] == ["message_delta", "section_ready", "done"]
    assert body.startswith("retry: 3000")
    assert all(e[0] for e in got)


def test_events_reconnect_with_last_event_id_replays_nothing_twice(
    pg_client, db_session, owner, holding
):
    _, _, headers = owner
    data = make_project(pg_client, headers)
    job = UUID(data["job_id"])
    ids = [
        events.emit(job, {"type": "message_delta", "text": "a"}),
        events.emit(job, {"type": "message_delta", "text": "b"}),
        events.emit(job, {"type": "done"}),
    ]
    got = parse(sse(pg_client, f"/api/v1/jobs/{job}/events", {**headers, "Last-Event-ID": ids[0]}))
    assert [e[2].get("text", e[2]["type"]) for e in got] == ["b", "done"]
    ledger.record_failure(db_session, db_session.get(SiteGenerationJob, job), code="x", message="y")
    db_session.commit()
    # Reconnecting after the last event of a closed job: nothing is replayed, the stream just ends.
    late = parse(sse(pg_client, f"/api/v1/jobs/{job}/events", {**headers, "Last-Event-ID": ids[2]}))
    assert [e[1] for e in late] == [
        "error"
    ]  # synthesised from the row, no id: the stream had ended


def test_events_for_a_closed_job_whose_stream_expired_still_end(pg_client, db_session, owner):
    """The stub already failed the job; wipe the stream and the endpoint rebuilds the error."""
    _, _, headers = owner
    data = make_project(pg_client, headers)
    events.set_store(MemoryEventStore())  # the stream is gone
    got = parse(sse(pg_client, f"/api/v1/jobs/{data['job_id']}/events", headers))
    assert [e[1] for e in got] == ["error"]
    assert got[0][2]["code"] == "engine_unavailable" and got[0][0] is None


def test_events_for_a_succeeded_job_close_with_version_and_done(
    pg_client, db_session, owner, holding
):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    version = give_head(db_session, tenant, data["site_id"])
    job = db_session.get(SiteGenerationJob, UUID(data["job_id"]))
    ledger.record_success(
        db_session,
        job,
        provider=None,
        model=None,
        input_tokens=0,
        output_tokens=0,
        reasoning_tokens=0,
        cost_usd=0,
        latency_ms=5,
        result_version_id=version.id,
    )
    db_session.commit()
    got = parse(sse(pg_client, f"/api/v1/jobs/{job.id}/events", headers))
    assert [e[1] for e in got] == ["version_saved", "done"]
    assert got[0][2]["number"] == 1


def test_a_finished_ok_job_writes_the_assistant_message_and_done(
    pg_client, db_session, owner, holding
):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    version = give_head(db_session, tenant, data["site_id"])
    job_row = db_session.get(SiteGenerationJob, UUID(data["job_id"]))
    chat_job = holding.submitted[0]
    ledger.record_success(
        db_session,
        job_row,
        provider=None,
        model=None,
        input_tokens=1,
        output_tokens=1,
        reasoning_tokens=0,
        cost_usd=0.01,
        latency_ms=3,
        result_version_id=version.id,
    )
    sink = sink_for(chat_job, db=db_session)
    sink.finish_ok(text="Your site is ready.", version_id=version.id)
    sink.finish_ok(text="Your site is ready.", version_id=version.id)  # a redelivery
    replies = (
        db_session.query(SiteMessage).filter_by(job_id=job_row.id, role=ChatRole.ASSISTANT).all()
    )
    assert (
        len(replies) == 1 and replies[0].version_id == version.id and replies[0].error_code is None
    )
    assert events.get_store().last(job_row.id) == {"type": "done"}
    listing = pg_client.get(f"/api/v1/threads/{data['thread_id']}/messages", headers=headers).json()
    check(listing, "MessagePage")
    assert listing["data"][-1]["version_no"] == 1


def test_a_runner_cannot_end_a_job_through_emit(pg_client, owner, holding):
    _, _, headers = owner
    make_project(pg_client, headers)
    sink = sink_for(holding.submitted[0])
    with pytest.raises(ValueError):
        sink.emit({"type": "done"})


def test_qa_jobs_are_not_visible_as_jobs(pg_client, db_session, owner, holding):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    qa = SiteGenerationJob(
        tenant_id=tenant.id,
        site_id=UUID(data["site_id"]),
        kind=SiteJobKind.QA,
        status=SiteJobStatus.SUCCEEDED,
    )
    db_session.add(qa)
    db_session.commit()
    assert pg_client.get(f"/api/v1/jobs/{qa.id}/status", headers=headers).status_code == 404


# --- history ----------------------------------------------------------------------------------


def test_versions_list_and_restore_keeps_history_linear(pg_client, db_session, owner, holding):
    tenant, user, headers = owner
    data = make_project(pg_client, headers)
    ledger.record_failure(
        db_session, db_session.get(SiteGenerationJob, UUID(data["job_id"])), code="x", message="y"
    )
    v1 = give_head(db_session, tenant, data["site_id"])
    v2 = give_head(
        db_session, tenant, data["site_id"], base=v1.id, source=VersionSource.EDIT, summary="Blue"
    )
    db_session.commit()
    listing = check(
        pg_client.get(f"{P}/{data['site_id']}/versions", headers=headers).json(), "VersionPage"
    )
    assert [v["version_no"] for v in listing["data"]] == [2, 1]
    assert listing["data"][0]["is_draft"] and listing["data"][0]["summary"] == "Blue"

    r = pg_client.post(f"{P}/{data['site_id']}/versions/{v1.id}/restore", headers=headers)
    assert r.status_code == 201, r.text
    body = check(r.json(), "Envelope[RestoreResult]")["data"]
    assert body["version"]["version_no"] == 3 and body["version"]["source"] == "restore"
    assert body["version"]["parent_version_id"] == str(v2.id)  # linear: the old head is the parent
    assert body["project"]["draft_version_id"] == body["version"]["id"]
    assert body["project"]["draft_version_no"] == 3
    after = pg_client.get(f"{P}/{data['site_id']}/versions", headers=headers).json()["data"]
    assert [v["version_no"] for v in after] == [3, 2, 1]  # nothing deleted, nothing rewritten

    again = pg_client.post(
        f"{P}/{data['site_id']}/versions/{body['version']['id']}/restore", headers=headers
    )
    assert again.status_code == 409 and again.json()["code"] == "already_current"
    ghost = pg_client.post(f"{P}/{data['site_id']}/versions/{uuid4()}/restore", headers=headers)
    assert ghost.status_code == 404 and ghost.json()["code"] == "version_not_found"


def test_restore_is_refused_while_a_job_runs(pg_client, db_session, owner, holding):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)  # the build job is still queued
    v1 = give_head(db_session, tenant, data["site_id"])
    v2 = give_head(db_session, tenant, data["site_id"], base=v1.id)
    r = pg_client.post(f"{P}/{data['site_id']}/versions/{v1.id}/restore", headers=headers)
    assert r.status_code == 409 and r.json()["code"] == "job_in_progress"
    assert r.json()["job_id"] == data["job_id"]
    assert v2.version_no == 2


def test_versions_page_by_number(pg_client, db_session, owner, holding):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    ledger.record_failure(
        db_session, db_session.get(SiteGenerationJob, UUID(data["job_id"])), code="x", message="y"
    )
    prev = None
    for _ in range(3):
        prev = give_head(db_session, tenant, data["site_id"], base=prev.id if prev else None)
    page = pg_client.get(f"{P}/{data['site_id']}/versions?limit=2", headers=headers).json()
    assert [v["version_no"] for v in page["data"]] == [3, 2] and page["meta"]["next_before"] == 2
    rest = pg_client.get(f"{P}/{data['site_id']}/versions?limit=2&before=2", headers=headers).json()
    assert [v["version_no"] for v in rest["data"]] == [1] and rest["meta"]["next_before"] is None


# --- credits ----------------------------------------------------------------------------------


def test_credits_shape_and_unlimited_plan(pg_client, db_session, owner):
    _, _, headers = owner
    body = check(pg_client.get("/api/v1/credits", headers=headers).json(), "Envelope[CreditsOut]")[
        "data"
    ]
    assert body["allowance"] == ALLOWANCE and body["spent"] == 0
    assert body["remaining"] == ALLOWANCE
    assert body["subscription_tier"] == "professional" and body["upgrade_tier"] == "growth"
    assert body["ai_images"]["enabled"] is False and body["ai_images"]["limit"] == PICTURES
    _, _, ent_headers = new_tenant(db_session, "enterprise")
    unlimited = check(
        pg_client.get("/api/v1/credits", headers=ent_headers).json(), "Envelope[CreditsOut]"
    )
    assert unlimited["data"]["allowance"] is None and unlimited["data"]["remaining"] is None
    assert unlimited["data"]["upgrade_tier"] is None


def test_credits_spent_counts_succeeded_jobs_by_cost(pg_client, db_session, owner, holding):
    tenant, _, headers = owner
    data = make_project(pg_client, headers)
    job = db_session.get(SiteGenerationJob, UUID(data["job_id"]))
    ledger.record_success(
        db_session,
        job,
        provider="p",
        model="m",
        input_tokens=1,
        output_tokens=1,
        reasoning_tokens=0,
        cost_usd=0.255,
        latency_ms=1,
        result_version_id=None,
    )
    db_session.commit()
    body = pg_client.get("/api/v1/credits", headers=headers).json()["data"]
    assert body["spent"] == 26 and body["remaining"] == ALLOWANCE - 26  # ceil(0.255 / 0.01)


# --- access -----------------------------------------------------------------------------------


def test_auth_and_roles(pg_client, db_session, owner, monkeypatch):
    assert pg_client.get(P).status_code == 401
    _, _, agent = new_tenant(db_session, "professional", role=UserRole.SUPPORT_AGENT)
    assert pg_client.get(P, headers=agent).status_code == 200  # reads: any staff role
    r = post_project(pg_client, agent)
    assert r.status_code == 403 and "detail" in r.json()
    monkeypatch.setattr("app.api.v1.endpoints.sites.settings.SITE_BUILDER_ENABLED", False)
    r = pg_client.get(P)
    assert r.status_code == 503 and r.json()["code"] == "site_builder_disabled"


def test_error_bodies_are_flat_codes(pg_client, owner):
    _, _, headers = owner
    r = pg_client.get(f"{P}/{uuid4()}", headers=headers)
    assert ErrorBody.model_validate(r.json()) and r.status_code == 404


# --- slots and uploads ------------------------------------------------------------------------

import io  # noqa: E402

from PIL import Image  # noqa: E402

from app.db.models.offering import Offering, OfferingImage  # noqa: E402
from app.db.models.site import AssetSource, SiteAsset  # noqa: E402
from app.utils.cloudinary_client import cloudinary_manager  # noqa: E402


def png(width=40, height=30) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "red").save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def fake_cloudinary(monkeypatch):
    calls = []

    def upload(data, tenant_id, site_id, *, generated=False):
        calls.append((tenant_id, site_id, len(data)))
        return {
            "url": f"https://res.cloudinary.com/example/image/upload/{len(calls)}.jpg",
            "public_id": f"luran/sites/{tenant_id}/{site_id}/uploads/{len(calls)}",
            "width": 40,
            "height": 30,
            "bytes": 1234,
        }, None

    monkeypatch.setattr(cloudinary_manager, "upload_site_image", upload)
    return calls


def slotted_bundle():
    doc = bundle()
    doc["pages"][0]["sections"][0]["html"] = '<h1>Hi</h1><img data-slot="hero" alt="">'
    return doc


@pytest.fixture
def built(pg_client, db_session, owner, holding):
    """A project whose build job is closed and whose head has a `hero` slot marker."""
    tenant, user, headers = owner
    data = make_project(pg_client, headers)
    ledger.record_failure(
        db_session, db_session.get(SiteGenerationJob, UUID(data["job_id"])), code="x", message="y"
    )
    head = SiteService(db_session).save_bundle_version(
        tenant.id,
        UUID(data["site_id"]),
        slotted_bundle(),
        author_type=VersionAuthor.AI,
        source=VersionSource.GENERATE,
        base_version_id=None,
    )
    db_session.commit()
    return data, head, headers, tenant


def upload(pg_client, headers, site_id, content=None, name="a.png", ctype="image/png"):
    return pg_client.post(
        f"{P}/{site_id}/uploads",
        files={"file": (name, content if content is not None else png(), ctype)},
        headers=headers,
    )


def test_slots_list_the_markers_of_the_head(pg_client, built):
    data, _, headers, _ = built
    body = check(
        pg_client.get(f"{P}/{data['site_id']}/slots", headers=headers).json(),
        "ListEnvelope[SlotOut]",
    )
    assert body["data"] == [
        {
            "slot": "hero",
            "alt": "",
            "source": {"kind": "none", "ref": None, "url": None, "origin": None, "credit": None},
        }
    ]


def test_slots_are_empty_before_the_first_version(pg_client, owner, holding):
    _, _, headers = owner
    data = make_project(pg_client, headers)
    assert pg_client.get(f"{P}/{data['site_id']}/slots", headers=headers).json() == {"data": []}


def test_upload_stores_an_asset_and_returns_the_ref(pg_client, db_session, built, fake_cloudinary):
    data, _, headers, tenant = built
    r = upload(pg_client, headers, data["site_id"])
    assert r.status_code == 201, r.text
    out = check(r.json(), "Envelope[UploadOut]")["data"]
    assert out["content_type"] == "image/png" and out["url"].startswith(
        "https://res.cloudinary.com/"
    )
    asset = db_session.get(SiteAsset, UUID(out["id"]))
    assert asset.tenant_id == tenant.id and asset.source == AssetSource.UPLOAD
    assert asset.cloudinary_public_id and str(tenant.id) in asset.cloudinary_public_id


def test_upload_limits(pg_client, built, fake_cloudinary, monkeypatch):
    data, _, headers, _ = built
    monkeypatch.setattr("app.site_builder.chat.slots.settings.SITE_UPLOAD_MAX_MB", 1)
    big = upload(pg_client, headers, data["site_id"], content=b"0" * (1024 * 1024 + 5))
    assert big.status_code == 413 and big.json()["code"] == "file_too_large"
    text = upload(
        pg_client,
        headers,
        data["site_id"],
        content=b"not a picture",
        name="a.txt",
        ctype="text/plain",
    )
    assert text.status_code == 415 and text.json()["code"] == "unsupported_media_type"
    gif = io.BytesIO()
    Image.new("RGB", (4, 4)).save(gif, "GIF")
    assert upload(pg_client, headers, data["site_id"], content=gif.getvalue()).status_code == 415
    assert fake_cloudinary == []  # nothing reached Cloudinary
    monkeypatch.setattr("app.site_builder.chat.slots.settings.SITE_UPLOAD_MAX_PER_PROJECT", 1)
    assert upload(pg_client, headers, data["site_id"]).status_code == 201
    again = upload(pg_client, headers, data["site_id"])
    assert again.status_code == 409 and again.json()["code"] == "upload_limit_reached"


def test_upload_when_cloudinary_fails(pg_client, built, monkeypatch):
    data, _, headers, _ = built
    monkeypatch.setattr(
        cloudinary_manager, "upload_site_image", lambda *a, **k: (None, "Failed to upload image")
    )
    r = upload(pg_client, headers, data["site_id"])
    assert r.status_code == 503 and r.json()["code"] == "uploads_unavailable"


def put_slot(pg_client, headers, site_id, slot="hero", **body):
    body.setdefault("alt", "Fresh loaves")
    return pg_client.put(f"{P}/{site_id}/slots/{slot}", json=body, headers=headers)


def test_setting_a_slot_writes_a_new_head(pg_client, db_session, built, fake_cloudinary):
    data, head, headers, _ = built
    up = upload(pg_client, headers, data["site_id"]).json()["data"]
    r = put_slot(pg_client, headers, data["site_id"], kind="upload", ref=up["id"])
    assert r.status_code == 200, r.text
    out = check(r.json(), "Envelope[SlotSet]")["data"]
    assert out["version"]["version_no"] == 2
    assert out["slot"] == {
        "slot": "hero",
        "alt": "Fresh loaves",
        "source": {
            "kind": "upload",
            "ref": up["id"],
            "url": up["url"],
            "origin": "upload",
            "credit": None,
        },
    }
    listed = pg_client.get(f"{P}/{data['site_id']}/slots", headers=headers).json()["data"]
    assert listed[0]["source"]["url"] == up["url"]
    versions = pg_client.get(f"{P}/{data['site_id']}/versions", headers=headers).json()["data"]
    assert versions[0]["source"] == "direct" and versions[0]["parent_version_id"] == str(head.id)


def test_a_stock_photo_slot_shows_its_origin_and_credit(pg_client, db_session, built):
    """A stock photo is an `upload` in the bundle; the slot list says where it really came from."""
    from app.db.models.site import AssetSource, SiteAsset

    data, _head, headers, tenant = built
    credit = {
        "provider": "pexels",
        "photographer": "Ada Lens",
        "photographer_url": "https://www.pexels.com/@ada-lens",
        "page_url": "https://www.pexels.com/photo/1/",
    }
    asset = SiteAsset(
        site_id=data["site_id"],
        tenant_id=tenant.id,
        source=AssetSource.STOCK,
        url="https://res.cloudinary.com/example/image/upload/stock.jpg",
        credit=credit,
    )
    db_session.add(asset)
    db_session.commit()
    r = put_slot(pg_client, headers, data["site_id"], kind="upload", ref=str(asset.id))
    assert r.status_code == 200, r.text
    source = check(r.json(), "Envelope[SlotSet]")["data"]["slot"]["source"]
    assert source["kind"] == "upload" and source["origin"] == "stock" and source["credit"] == credit
    listed = pg_client.get(f"{P}/{data['site_id']}/slots", headers=headers).json()["data"]
    assert listed[0]["source"]["origin"] == "stock"


def test_slot_refs_are_checked_against_the_tenant(pg_client, db_session, built, fake_cloudinary):
    """Another tenant's upload or offering id can never be written into this project's bundle."""
    data, head, headers, tenant = built
    other, _, other_headers = new_tenant(db_session, "professional")
    foreign = make_project(pg_client, other_headers, key="chat-key-other")
    ledger.record_failure(
        db_session,
        db_session.get(SiteGenerationJob, UUID(foreign["job_id"])),
        code="x",
        message="y",
    )
    db_session.commit()
    theirs = upload(pg_client, other_headers, foreign["site_id"]).json()["data"]
    r = put_slot(pg_client, headers, data["site_id"], kind="upload", ref=theirs["id"])
    assert r.status_code == 404 and r.json()["code"] == "upload_not_found"
    own_other_project = make_project(pg_client, headers, key="chat-key-second")
    mine_elsewhere = upload(pg_client, headers, own_other_project["site_id"]).json()["data"]
    r = put_slot(pg_client, headers, data["site_id"], kind="upload", ref=mine_elsewhere["id"])
    assert r.status_code == 404 and r.json()["code"] == "upload_not_found"  # another project
    offering = Offering(
        tenant_id=other.id,
        seq=1,
        kind="product",
        availability="in_stock",
        name="Cake",
        price_mode="fixed",
        price=100,
    )
    db_session.add(offering)
    db_session.flush()
    db_session.add(
        OfferingImage(
            offering_id=offering.id,
            tenant_id=other.id,
            url="https://x/y.jpg",
            cloudinary_public_id="p",
            position=0,
        )
    )
    db_session.commit()
    r = put_slot(pg_client, headers, data["site_id"], kind="offering", ref=str(offering.id))
    assert r.status_code == 404 and r.json()["code"] == "offering_not_found"
    for ref in ("not-a-uuid", str(uuid4())):
        for kind, code in (("upload", "upload_not_found"), ("offering", "offering_not_found")):
            r = put_slot(pg_client, headers, data["site_id"], kind=kind, ref=ref)
            assert r.status_code == 404 and r.json()["code"] == code
    db_session.expire_all()
    assert (
        db_session.get(Site, UUID(data["site_id"])).draft_version_id == head.id
    )  # nothing written


def test_an_offering_photo_fills_a_slot(pg_client, db_session, built):
    data, _, headers, tenant = built
    offering = Offering(
        tenant_id=tenant.id,
        seq=1,
        kind="product",
        availability="in_stock",
        name="Cake",
        price_mode="fixed",
        price=100,
    )
    bare = Offering(
        tenant_id=tenant.id,
        seq=2,
        kind="product",
        availability="in_stock",
        name="Bare",
        price_mode="fixed",
        price=100,
    )
    db_session.add_all([offering, bare])
    db_session.flush()
    db_session.add(
        OfferingImage(
            offering_id=offering.id,
            tenant_id=tenant.id,
            url="https://x/cake.jpg",
            cloudinary_public_id="p",
            position=0,
        )
    )
    db_session.commit()
    r = put_slot(pg_client, headers, data["site_id"], kind="offering", ref=str(offering.id))
    assert r.status_code == 200, r.text
    assert r.json()["data"]["slot"]["source"] == {
        "kind": "offering",
        "ref": str(offering.id),
        "url": "https://x/cake.jpg",
        "origin": "offering",
        "credit": None,
    }
    r = put_slot(pg_client, headers, data["site_id"], kind="offering", ref=str(bare.id))
    assert r.status_code == 422 and r.json()["code"] == "offering_has_no_image"


def test_slot_errors(pg_client, built, fake_cloudinary):
    data, _, headers, _ = built
    up = upload(pg_client, headers, data["site_id"]).json()["data"]
    r = put_slot(
        pg_client, headers, data["site_id"], slot="not-a-slot", kind="upload", ref=up["id"]
    )
    assert r.status_code == 404 and r.json()["code"] == "slot_not_found"
    r = pg_client.put(
        f"{P}/{data['site_id']}/slots/hero",
        json={"kind": "upload", "ref": up["id"]},
        headers=headers,
    )
    assert r.status_code == 422 and isinstance(r.json()["detail"], list)  # alt is required
    r = put_slot(pg_client, headers, data["site_id"], kind="upload", ref=up["id"], alt="")
    assert r.status_code == 422


def test_a_slot_cannot_change_while_a_job_runs(pg_client, built, fake_cloudinary):
    data, _, headers, _ = built
    up = upload(pg_client, headers, data["site_id"]).json()["data"]
    sent = send(pg_client, headers, data["thread_id"])
    assert sent.status_code == 202
    r = put_slot(pg_client, headers, data["site_id"], kind="upload", ref=up["id"])
    assert r.status_code == 409 and r.json()["code"] == "job_in_progress"


def test_slots_and_uploads_are_tenant_scoped(pg_client, db_session, built, fake_cloudinary):
    data, _, _, _ = built
    _, _, theirs = new_tenant(db_session, "professional")
    site = data["site_id"]
    assert pg_client.get(f"{P}/{site}/slots", headers=theirs).status_code == 404
    assert upload(pg_client, theirs, site).status_code == 404
    r = put_slot(pg_client, theirs, site, kind="upload", ref=str(uuid4()))
    assert r.status_code == 404 and r.json()["code"] == "site_not_found"
    assert fake_cloudinary == []


# --- AI pictures ------------------------------------------------------------------------------

from decimal import Decimal  # noqa: E402

from app.site_builder.chat import images  # noqa: E402
from app.site_builder.chat.images import GeneratedImage, ImageError  # noqa: E402


class FakeImages:
    def __init__(self, fail: str | None = None) -> None:
        self.prompts: list[str] = []
        self.fail = fail

    def generate(self, prompt: str) -> GeneratedImage:
        self.prompts.append(prompt)
        if self.fail:
            raise ImageError(self.fail)
        return GeneratedImage(png(), Decimal("0.04"), "fake", "fake-image-1")


class InlineImageRunner:
    """Runs the picture job in the request, on the test's own transaction."""

    def __init__(self, db) -> None:
        self.db = db

    def submit(self, job, sink) -> None:
        images.run_image_job(job, sink_for(job, db=self.db))


@pytest.fixture
def ai_on(monkeypatch, db_session, fake_cloudinary):
    monkeypatch.setattr(images.settings, "SITE_AI_IMAGES_ENABLED", True)
    fake = FakeImages()
    images.set_image_client(fake)
    images.set_image_runner(InlineImageRunner(db_session))
    yield fake
    images.set_image_client(None)
    images.set_image_runner(None)


def gen(pg_client, headers, site_id, slot="hero", key="img-key-0001", **body):
    body.setdefault("prompt", "Fresh bread on a wooden table")
    body.setdefault("alt", "Fresh bread")
    return pg_client.post(
        f"{P}/{site_id}/slots/{slot}/generate",
        json=body,
        headers={**headers, "Idempotency-Key": key},
    )


def test_ai_images_answer_403_when_the_platform_switch_is_off(pg_client, built):
    data, _, headers, _ = built
    r = gen(pg_client, headers, data["site_id"])
    assert r.status_code == 403 and r.json()["code"] == "ai_images_disabled"
    assert ErrorBody.model_validate(r.json())
    credits = pg_client.get("/api/v1/credits", headers=headers).json()["data"]
    assert (
        credits["ai_images"]["enabled"] is False
        and credits["ai_images"]["credits_per_image"] is None
    )


def test_a_generated_picture_fills_the_slot_and_costs_credits(pg_client, db_session, built, ai_on):
    data, head, headers, tenant = built
    r = gen(pg_client, headers, data["site_id"])
    assert r.status_code == 202, r.text
    job_id = check(r.json(), "Envelope[ImageJobAccepted]")["data"]["job_id"]
    assert ai_on.prompts == ["Fresh bread on a wooden table"]
    job = db_session.get(SiteGenerationJob, UUID(job_id))
    db_session.refresh(job)
    assert job.kind == SiteJobKind.IMAGE and job.status == SiteJobStatus.SUCCEEDED
    assert job.cost_usd == Decimal("0.04") and job.provider == "fake"
    slots = pg_client.get(f"{P}/{data['site_id']}/slots", headers=headers).json()["data"]
    assert slots[0]["source"]["kind"] == "generated" and slots[0]["alt"] == "Fresh bread"
    assert slots[0]["source"]["url"].startswith("https://res.cloudinary.com/")
    asset = db_session.get(SiteAsset, UUID(slots[0]["source"]["ref"]))
    assert asset.source == AssetSource.GENERATED and asset.tenant_id == tenant.id
    got = [(e[1], e[2]) for e in parse(sse(pg_client, f"/api/v1/jobs/{job_id}/events", headers))]
    assert [t for t, _ in got] == ["version_saved", "credits", "done"]
    assert got[1][1] == {
        "type": "credits",
        "spent": 4,
        "remaining": ALLOWANCE - 4,
    }  # ceil(0.04 / 0.01)
    credits = pg_client.get("/api/v1/credits", headers=headers).json()["data"]
    assert credits["spent"] == 4 and credits["ai_images"] == {
        "enabled": True,
        "limit": PICTURES,
        "used": 1,
        "credits_per_image": 4,
        "remaining": PICTURES - 1,
    }
    status_view = check(
        pg_client.get(f"/api/v1/jobs/{job_id}/status", headers=headers).json(), "Envelope[JobOut]"
    )["data"]
    assert status_view["kind"] == "image" and status_view["thread_id"] is None
    assert status_view["result_version_no"] == 2
    versions = pg_client.get(f"{P}/{data['site_id']}/versions", headers=headers).json()["data"]
    assert versions[0]["author_type"] == "ai" and versions[1]["id"] == str(head.id)


def test_a_failed_picture_is_free_and_can_be_retried(pg_client, db_session, built, ai_on):
    data, _, headers, _ = built
    ai_on.fail = "image_refused"
    r = gen(pg_client, headers, data["site_id"])
    assert r.status_code == 202
    job = db_session.get(SiteGenerationJob, UUID(r.json()["data"]["job_id"]))
    db_session.refresh(job)
    assert job.status == SiteJobStatus.FAILED and job.error_code == "image_refused"
    credits = pg_client.get("/api/v1/credits", headers=headers).json()["data"]
    assert credits["spent"] == 0 and credits["ai_images"]["used"] == 0  # nothing to refund
    events_seen = parse(sse(pg_client, f"/api/v1/jobs/{job.id}/events", headers))
    assert events_seen[-1][1] == "error" and events_seen[-1][2]["code"] == "image_refused"
    ai_on.fail = None
    again = gen(pg_client, headers, data["site_id"], key="img-key-0002")
    assert again.status_code == 202
    assert (
        pg_client.get("/api/v1/credits", headers=headers).json()["data"]["ai_images"]["used"] == 1
    )


def test_a_failed_upload_after_a_made_picture_keeps_the_cost_but_not_the_charge(
    pg_client, db_session, built, ai_on, monkeypatch
):
    data, _, headers, _ = built
    monkeypatch.setattr(
        cloudinary_manager, "upload_site_image", lambda *a, **k: (None, "Failed to upload image")
    )
    r = gen(pg_client, headers, data["site_id"])
    job = db_session.get(SiteGenerationJob, UUID(r.json()["data"]["job_id"]))
    db_session.refresh(job)
    assert job.status == SiteJobStatus.FAILED and job.error_code == "upload_failed"
    assert job.cost_usd == Decimal("0.04")  # what the provider charged us stays on the row
    assert pg_client.get("/api/v1/credits", headers=headers).json()["data"]["spent"] == 0


def test_the_monthly_picture_cap_is_enforced(pg_client, db_session, built, ai_on):
    data, _, headers, tenant = built
    caps = db_session.query(TenantCapabilities).filter_by(tenant_id=tenant.id).one()
    caps.max_site_ai_images_per_month = 1
    caps.override_flags = {"max_site_ai_images_per_month": True}
    db_session.commit()
    assert gen(pg_client, headers, data["site_id"]).status_code == 202
    r = gen(pg_client, headers, data["site_id"], key="img-key-0002")
    assert r.status_code == 403
    body = check(r.json(), "AiImageLimitBody")
    assert body["code"] == "ai_image_limit_reached" and body["limit"] == 1 and body["used"] == 1


def test_a_plan_without_pictures_answers_feature_not_in_plan(pg_client, db_session, ai_on):
    tenant, _, headers = new_tenant(db_session, "free")
    data = make_project(pg_client, headers)
    ledger.record_failure(
        db_session, db_session.get(SiteGenerationJob, UUID(data["job_id"])), code="x", message="y"
    )
    SiteService(db_session).save_bundle_version(
        tenant.id,
        UUID(data["site_id"]),
        slotted_bundle(),
        author_type=VersionAuthor.AI,
        source=VersionSource.GENERATE,
        base_version_id=None,
    )
    db_session.commit()
    r = gen(pg_client, headers, data["site_id"])
    assert (
        r.status_code == 403
        and check(r.json(), "FeatureNotInPlanBody")["feature"] == "site_ai_images"
    )
    assert ai_on.prompts == []


def test_pictures_need_enough_credits_left(pg_client, built, ai_on, monkeypatch):
    data, _, headers, _ = built
    monkeypatch.setattr(
        "app.site_builder.usage.credits_spent", lambda *a, **k: ALLOWANCE - 2
    )  # 2 left, needs 4
    r = gen(pg_client, headers, data["site_id"])
    assert r.status_code == 402 and r.json()["remaining"] == 2
    assert ai_on.prompts == []


def test_picture_guards_and_replay(pg_client, db_session, built, ai_on, holding):
    data, _, headers, _ = built
    r = gen(pg_client, headers, data["site_id"], slot="nope")
    assert r.status_code == 404 and r.json()["code"] == "slot_not_found"
    r = pg_client.post(
        f"{P}/{data['site_id']}/slots/hero/generate",
        json={"prompt": "x", "alt": "y"},
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["code"] == "idempotency_key_required"
    first = gen(pg_client, headers, data["site_id"])
    again = gen(pg_client, headers, data["site_id"])
    assert first.status_code == 202 and again.status_code == 200 and again.json() == first.json()
    assert len(ai_on.prompts) == 1
    other = gen(pg_client, headers, data["site_id"], prompt="Something else")
    assert other.status_code == 409 and other.json()["code"] == "idempotency_key_reused"


def test_a_picture_is_refused_while_another_job_runs(pg_client, built, ai_on, holding):
    data, _, headers, _ = built
    assert send(pg_client, headers, data["thread_id"]).status_code == 202
    r = gen(pg_client, headers, data["site_id"])
    assert r.status_code == 409 and r.json()["code"] == "job_in_progress"


def test_picture_endpoints_are_tenant_scoped(pg_client, db_session, built, ai_on):
    data, _, _, _ = built
    _, _, theirs = new_tenant(db_session, "professional")
    r = gen(pg_client, theirs, data["site_id"])
    assert r.status_code == 404 and r.json()["code"] == "site_not_found"


def test_an_oversized_upload_is_refused_before_the_body_is_read(
    pg_client, built, fake_cloudinary, monkeypatch
):
    data, _, headers, _ = built
    monkeypatch.setattr("app.api.v1.endpoints.site_chat.settings.SITE_UPLOAD_MAX_MB", 1)
    r = pg_client.post(
        f"{P}/{data['site_id']}/uploads",
        content=b"x",
        headers={
            **headers,
            "Content-Type": "multipart/form-data; boundary=x",
            "Content-Length": str(50 * 1024 * 1024),
        },
    )
    assert r.status_code == 413 and r.json()["code"] == "file_too_large"
    assert fake_cloudinary == []
