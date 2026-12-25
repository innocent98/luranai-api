"""The engine behind the chat API, end to end on a real database: the API accepts a message and hands the
engine a `ChatJob`; the worker function rebuilds it, runs it against a scripted model client with the
REAL sink (`chat.sink.sink_for`), and the customer reads the outcome from the API.

Nothing here is faked except the model and the event store (in memory instead of Redis)."""

import json
from contextlib import contextmanager
from uuid import UUID

import pytest

from app.api.v1.endpoints import site_chat as router_module
from app.db.models.site import SiteGenerationJob, SiteJobStatus
from app.db.models.site_chat import ChatRole, SiteBrief, SiteMessage
from app.services.entitlements import get_entitlements
from app.site_builder.chat import events
from app.site_builder.chat.events import MemoryEventStore
from app.site_builder.chat.runner import set_runner
from app.site_builder.chat.sink import sink_for
from app.site_builder.engine import memory
from app.site_builder.engine.jobs import EngineJobRunner, run_queued_job
from app.site_builder.service import SiteService
from tests.site_builder.engine_helpers import answer, corpus, edit_answer, run_with

DIRECTION = json.dumps(
    {
        "palette": ["#fffaf5", "#1c1917", "#b4532a", "#f3e5d8"],
        "fonts": ["Lora", "Inter"],
        "pages": [{"path": "/", "title": "Home"}],
        "tone": "warm",
        "notes": "",
    }
)
BRIEF_1 = "BUSINESS: a bakery in Lagos that sells puff puff"
BRIEF_2 = BRIEF_1 + "\nLOOK: friendlier headline"
P = "/api/v1/projects"


class Queue:
    """What the API's `submit` leaves on the queue (the arq function is replaced by a list)."""

    def __init__(self) -> None:
        self.jobs: list = []

    def __call__(self, job) -> None:
        self.jobs.append(job)


class KeepOpen:
    """The worker closes its session; the test's transaction has to stay open."""

    def __init__(self, db) -> None:
        self.db = db

    def __getattr__(self, name):
        return getattr(self.db, name)

    def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def api_and_engine(monkeypatch, db_session):
    events.set_store(MemoryEventStore())

    @contextmanager
    def shared_session():
        yield db_session

    monkeypatch.setattr(router_module, "_open_session", shared_session)
    queue = Queue()
    set_runner(EngineJobRunner(queue))  # the real runner; only the arq enqueue is a list
    yield queue
    events.set_store(None)
    set_runner(None)


def work(db_session, queued, run):
    """What the Site Builder worker does with one queued job, with the real sink."""
    return run_queued_job(
        queued.to_dict(),
        session_factory=lambda: KeepOpen(db_session),
        make_sink=lambda job: sink_for(job, factory=lambda: KeepOpen(db_session)),
        run=run,
    )


def test_a_project_is_built_and_then_edited_through_the_api_and_the_real_sink(
    pg_client, db_session, owner, api_and_engine
):
    queue = api_and_engine
    tenant, _, headers = owner

    # 1. the customer creates a project: 202, a queued ledger row, one job on the queue.
    r = pg_client.post(
        P,
        json={"prompt": "A bakery in Lagos that sells puff puff."},
        headers={**headers, "Idempotency-Key": "e2e-key-0001"},
    )
    assert r.status_code == 202, r.text
    data = r.json()["data"]
    assert len(queue.jobs) == 1 and queue.jobs[0].kind == "generate"
    job_id = UUID(data["job_id"])
    row = db_session.get(SiteGenerationJob, job_id)
    assert row.status == SiteJobStatus.QUEUED
    status = pg_client.get(f"/api/v1/jobs/{job_id}/status", headers=headers).json()["data"]
    assert status["status"] == "queued"

    # 2. the worker runs it (scripted model, real sink).
    run, fake, _ = run_with(DIRECTION, answer(corpus("portfolio-developer")), BRIEF_1)
    assert work(db_session, queue.jobs[0], run) == "succeeded"
    db_session.refresh(row)
    assert row.status == SiteJobStatus.SUCCEEDED and row.result_version_id is not None

    # 3. the ledger is closed, the assistant's reply is saved against the version, the stream ended.
    reply = db_session.query(SiteMessage).filter_by(job_id=job_id, role=ChatRole.ASSISTANT).one()
    assert reply.version_id == row.result_version_id and reply.error_code is None and reply.text
    assert events.get_store().last(job_id) == {"type": "done"}

    # 4. the customer's views agree: the polling endpoint and the message list.
    status = pg_client.get(f"/api/v1/jobs/{job_id}/status", headers=headers).json()["data"]
    assert status["status"] == "succeeded" and status["poll_after_ms"] is None
    listing = pg_client.get(f"/api/v1/threads/{data['thread_id']}/messages", headers=headers).json()
    assert listing["data"][-1]["version_no"] == 1

    # 5. the engine left the site's project brief (cheap model, one exchange in, the cap applied).
    stored = db_session.get(SiteBrief, UUID(data["site_id"]))
    assert stored is not None and stored.tenant_id == tenant.id and stored.text == BRIEF_1
    assert fake.calls[-1]["model"] == "claude-sonnet-5-6"

    # 6. an edit message: the engine reads that brief back instead of a transcript.
    head = db_session.get(SiteGenerationJob, job_id).result_version_id
    section = corpus("portfolio-developer").pages[0].sections[0].id
    r = pg_client.post(
        f"/api/v1/threads/{data['thread_id']}/messages",
        json={"text": "Make the headline friendlier", "selected": {"page": "/", "id": section}},
        headers={**headers, "Idempotency-Key": "e2e-key-0002"},
    )
    assert r.status_code == 202, r.text
    edit_id = UUID(r.json()["data"]["job_id"])
    assert len(queue.jobs) == 2 and queue.jobs[1].base_version_id == head
    run, fake, _ = run_with(
        edit_answer(f"@@replace id={section}", "<h1>Hello, I am Tobi</h1>", reply="Friendlier."),
        BRIEF_2,
    )
    assert work(db_session, queue.jobs[1], run) == "succeeded"
    assert BRIEF_1 in fake.calls[0]["messages"][1]["content"]
    # the customer's own words from the chat (not the brief) are what grounding accepts as their facts
    assert memory.load_customer_messages(db_session, tenant.id, UUID(data["site_id"])) == [
        "A bakery in Lagos that sells puff puff.",
        "Make the headline friendlier",
    ]
    assert memory.load_customer_messages(db_session, UUID(int=1), UUID(data["site_id"])) == []
    db_session.expire_all()
    assert db_session.get(SiteBrief, UUID(data["site_id"])).text == BRIEF_2
    edit_row = db_session.get(SiteGenerationJob, edit_id)
    assert edit_row.status == SiteJobStatus.SUCCEEDED
    assert events.get_store().last(edit_id) == {"type": "done"}
    out = pg_client.get(f"/api/v1/jobs/{edit_id}/status", headers=headers).json()["data"]
    assert out["status"] == "succeeded"


def test_a_failed_job_ends_through_the_real_sink_and_leaves_the_brief_alone(
    pg_client, db_session, owner, api_and_engine
):
    queue = api_and_engine
    tenant, _, headers = owner
    r = pg_client.post(
        P,
        json={"prompt": "A bakery in Lagos that sells puff puff."},
        headers={**headers, "Idempotency-Key": "e2e-key-0003"},
    )
    data = r.json()["data"]
    db_session.add(SiteBrief(site_id=UUID(data["site_id"]), tenant_id=tenant.id, text="KEEP ME"))
    db_session.commit()
    run, _, _ = run_with(DIRECTION, "no directives at all", "still nothing", "x")
    assert work(db_session, queue.jobs[0], run) == "failed"
    job_id = UUID(data["job_id"])
    reply = db_session.query(SiteMessage).filter_by(job_id=job_id, role=ChatRole.ASSISTANT).one()
    assert reply.error_code and reply.version_id is None
    last = events.get_store().last(job_id)
    assert last["type"] == "error" and last["code"] == reply.error_code
    status = pg_client.get(f"/api/v1/jobs/{job_id}/status", headers=headers).json()["data"]
    assert status["status"] == "failed" and status["error"]["code"] == reply.error_code
    db_session.expire_all()
    assert db_session.get(SiteBrief, UUID(data["site_id"])).text == "KEEP ME"


# --- the project brief itself (T7 on `site_briefs`) ---------------------------------------------


def test_the_brief_is_stored_capped_and_scoped_to_its_tenant(db_session, owner):
    tenant, _, _ = owner
    site = SiteService(db_session).create(
        tenant.id, None, get_entitlements(tenant, db_session), name="Brief"
    )
    assert memory.load_site_brief(db_session, tenant.id, site.id) == ""
    memory.save_site_brief(db_session, tenant.id, site.id, "BUSINESS: bakery")
    assert memory.load_site_brief(db_session, tenant.id, site.id) == "BUSINESS: bakery"
    long = "\n".join(f"- line {n:04d} " + "x" * 60 for n in range(400))
    memory.save_site_brief(db_session, tenant.id, site.id, long)
    kept = memory.load_site_brief(db_session, tenant.id, site.id)
    assert memory.estimate_tokens(kept) <= 1500 and kept.endswith("line 0399 " + "x" * 60)
    assert memory.load_site_brief(db_session, UUID(int=1), site.id) == ""
