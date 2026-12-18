"""Generation through the HTTP API and the job runner: ledger, idempotency, isolation, failure modes."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.core.config import settings
from app.db.models.site import (
    Site,
    SiteGenerationJob,
    SiteJobKind,
    SiteJobStatus,
    SiteVersion,
    VersionAuthor,
    VersionSource,
)
from app.db.models.user import UserRole
from app.site_builder import jobs
from app.site_builder.llm import set_client_for_tests
from tests.entitlements.helpers import make_user
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.fake_llm import FakeLLM
from tests.site_builder.sb_fixtures import generated, raw_brief

KEY = "gen-key-0001"


@pytest.fixture(autouse=True)
def fake_queue_and_model(monkeypatch):
    """No Redis, no model: the queue records ids and the model is scripted per test."""
    queued: list[UUID] = []

    async def fake_enqueue(job_id):
        queued.append(job_id)

    monkeypatch.setattr(jobs, "enqueue_generation", fake_enqueue)
    yield queued
    set_client_for_tests(None)


@pytest.fixture
def queued(fake_queue_and_model):
    return fake_queue_and_model


def post_generate(client, headers, site_id, brief=None, key=KEY, **body):
    h = dict(headers)
    if key is not None:
        h["Idempotency-Key"] = key
    return client.post(
        f"{URL}/{site_id}/generate",
        json={"brief": brief or raw_brief("glow-salon"), **body},
        headers=h,
    )


@pytest.fixture
def site(pg_client, owner):
    _, _, headers = owner
    return create_site(pg_client, headers, name="Glow Beauty Lounge")


# --- POST /generate --------------------------------------------------------------------------


def test_generate_creates_a_queued_job_and_queues_it_once(pg_client, owner, site, queued):
    _, _, headers = owner
    r = post_generate(pg_client, headers, site["id"])
    assert r.status_code == 202, r.text
    data = r.json()["data"]
    assert data["status"] == "queued" and data["kind"] == "generate"
    assert data["site_id"] == site["id"] and data["error"] is None
    assert data["poll_after_ms"] == 2000 and data["result_version_id"] is None
    assert "cost_usd" not in data and "model" not in data and "input_tokens" not in data
    assert queued == [UUID(data["id"])]


def test_the_same_idempotency_key_returns_the_same_job_and_queues_nothing_more(
    pg_client, owner, site, queued
):
    _, _, headers = owner
    first = post_generate(pg_client, headers, site["id"]).json()["data"]
    again = post_generate(pg_client, headers, site["id"])
    assert again.status_code == 200 and again.json()["data"]["id"] == first["id"]
    assert len(queued) == 1


def test_the_same_key_with_a_different_brief_is_a_conflict(pg_client, owner, site):
    _, _, headers = owner
    post_generate(pg_client, headers, site["id"])
    other = raw_brief("glow-salon")
    other["business"]["name"] = "Another Name"
    r = post_generate(pg_client, headers, site["id"], brief=other)
    assert r.status_code == 409 and r.json()["code"] == "idempotency_key_reused"


def test_an_idempotency_key_is_required(pg_client, owner, site):
    _, _, headers = owner
    for key in (None, "short", "has spaces in it!", "x" * 81):
        r = post_generate(pg_client, headers, site["id"], key=key)
        assert r.status_code == 422 and r.json()["code"] == "idempotency_key_required", key


def test_a_second_generation_while_one_is_active_is_refused(pg_client, owner, site):
    _, _, headers = owner
    first = post_generate(pg_client, headers, site["id"]).json()["data"]
    r = post_generate(pg_client, headers, site["id"], key="gen-key-0002")
    assert r.status_code == 409 and r.json()["code"] == "generation_in_progress"
    assert r.json()["job_id"] == first["id"]


def test_an_invalid_brief_is_refused_before_anything_is_reserved(pg_client, owner, site, queued):
    _, _, headers = owner
    r = post_generate(pg_client, headers, site["id"], brief={"business": {"name": ""}})
    assert r.status_code == 422 and r.json()["code"] == "invalid_brief"
    assert r.json()["errors"] and {"code", "path", "message"} <= set(r.json()["errors"][0])
    assert queued == []
    usage = pg_client.get(f"{URL}/usage", headers=headers).json()["data"]
    assert usage["generations"]["used"] == 0


def test_a_brief_with_an_unsafe_instagram_link_is_refused(pg_client, owner, site):
    _, _, headers = owner
    brief = raw_brief("glow-salon")
    brief["contact"]["instagram"] = "javascript:alert(1)"
    r = post_generate(pg_client, headers, site["id"], brief=brief)
    assert r.status_code == 422 and r.json()["code"] == "invalid_brief"


def test_an_unknown_blueprint_is_refused(pg_client, owner, site):
    _, _, headers = owner
    r = post_generate(pg_client, headers, site["id"], blueprint="pizza")
    assert r.status_code == 422 and r.json()["code"] == "unknown_blueprint"
    assert "education_training" in r.json()["allowed"]


def test_a_viewer_cannot_generate_and_a_stranger_gets_404(pg_client, db_session, owner, site):
    tenant, _, _ = owner
    _, viewer = make_user(db_session, tenant, UserRole.VIEWER)
    assert post_generate(pg_client, viewer, site["id"]).status_code == 403
    _, _, other = new_tenant(db_session)
    r = post_generate(pg_client, other, site["id"])
    assert r.status_code == 404 and r.json()["code"] == "site_not_found"


def test_generation_is_charged_until_it_fails(pg_client, owner, site):
    _, _, headers = owner
    assert pg_client.get(f"{URL}/usage", headers=headers).json()["data"]["generations"]["used"] == 0
    post_generate(pg_client, headers, site["id"])
    assert pg_client.get(f"{URL}/usage", headers=headers).json()["data"]["generations"]["used"] == 1


def test_the_plan_limit_stops_a_generation(pg_client, db_session, site, owner):
    tenant, _, headers = owner
    from app.services.entitlements import get_entitlements

    limit = get_entitlements(tenant, db_session).limit("site_generations")
    for i in range(limit):
        db_session.add(
            SiteGenerationJob(
                tenant_id=tenant.id,
                site_id=UUID(site["id"]),
                kind=SiteJobKind.GENERATE,
                status=SiteJobStatus.SUCCEEDED,
                idempotency_key=f"used-{i:04d}-xxxx",
            )
        )
    db_session.commit()
    r = post_generate(pg_client, headers, site["id"], key="over-the-limit-1")
    assert r.status_code == 403 and r.json()["code"] == "generation_limit_reached"
    assert r.json()["limit"] == limit


def test_when_the_queue_is_down_the_job_is_failed_and_free(
    pg_client, db_session, owner, site, monkeypatch
):
    async def broken(job_id):
        raise ConnectionError("redis down")

    monkeypatch.setattr(jobs, "enqueue_generation", broken)
    _, _, headers = owner
    r = post_generate(pg_client, headers, site["id"])
    assert r.status_code == 503 and r.json()["code"] == "queue_unavailable"
    job = db_session.query(SiteGenerationJob).one()
    assert job.status == SiteJobStatus.FAILED and job.error_code == "queue_unavailable"
    assert pg_client.get(f"{URL}/usage", headers=headers).json()["data"]["generations"]["used"] == 0


def test_repeated_failures_caused_by_the_tenants_brief_pause_generation(
    pg_client, db_session, owner, site, monkeypatch
):
    monkeypatch.setattr(settings, "SITE_BUILDER_MONTHLY_FAILED_JOBS_CAP", 2)
    tenant, _, headers = owner

    def failed(code, n):
        db_session.add(
            SiteGenerationJob(
                tenant_id=tenant.id,
                site_id=UUID(site["id"]),
                kind=SiteJobKind.GENERATE,
                status=SiteJobStatus.FAILED,
                error_code=code,
                idempotency_key=f"{code}-{n}-padding",
            )
        )

    for n in range(5):
        failed("provider_unavailable", n)  # ours and free: never counts
    failed("claims_not_grounded", 1)
    db_session.commit()
    assert post_generate(pg_client, headers, site["id"], key="after-one-fail").status_code == 202
    # that one is still active; finish it as a tenant-caused failure to reach the cap
    job = db_session.query(SiteGenerationJob).filter_by(idempotency_key="after-one-fail").one()
    job.status, job.error_code = SiteJobStatus.FAILED, "invalid_output"
    db_session.commit()
    r = post_generate(pg_client, headers, site["id"], key="after-two-fail")
    assert r.status_code == 429 and r.json()["code"] == "too_many_failed_generations"
    assert r.json()["resets_at"]


# --- GET jobs ----------------------------------------------------------------------------------


def test_a_job_can_be_polled_and_listed(pg_client, owner, site):
    _, _, headers = owner
    job = post_generate(pg_client, headers, site["id"]).json()["data"]
    got = pg_client.get(f"{URL}/{site['id']}/jobs/{job['id']}", headers=headers)
    assert got.status_code == 200 and got.json()["data"] == job
    listed = pg_client.get(f"{URL}/{site['id']}/jobs", headers=headers).json()["data"]
    assert [j["id"] for j in listed] == [job["id"]]


def test_a_job_is_invisible_to_other_tenants_and_other_sites(pg_client, db_session, owner, site):
    _, _, headers = owner
    job = post_generate(pg_client, headers, site["id"]).json()["data"]
    _, _, other = new_tenant(db_session)
    other_site = create_site(pg_client, other, name="Other Shop")
    for path in (
        f"{URL}/{site['id']}/jobs/{job['id']}",  # a stranger asking via our site
        f"{URL}/{other_site['id']}/jobs/{job['id']}",  # a stranger asking via theirs
    ):
        r = pg_client.get(path, headers=other)
        assert r.status_code == 404, path
    assert pg_client.get(f"{URL}/{site['id']}/jobs", headers=other).status_code == 404
    own_other_site = create_site(pg_client, headers, name="Second Shop")
    r = pg_client.get(f"{URL}/{own_other_site['id']}/jobs/{job['id']}", headers=headers)
    assert r.status_code == 404 and r.json()["code"] == "job_not_found"
    assert pg_client.get(f"{URL}/{site['id']}/jobs/{uuid4()}", headers=headers).status_code == 404


def test_a_viewer_can_poll(pg_client, db_session, owner, site):
    tenant, _, headers = owner
    job = post_generate(pg_client, headers, site["id"]).json()["data"]
    _, viewer = make_user(db_session, tenant, UserRole.VIEWER)
    assert pg_client.get(f"{URL}/{site['id']}/jobs/{job['id']}", headers=viewer).status_code == 200


# --- the job runner ----------------------------------------------------------------------------


def queued_job(pg_client, headers, site_id, brief_name="glow-salon"):
    r = post_generate(pg_client, headers, site_id, brief=raw_brief(brief_name))
    assert r.status_code == 202, r.text
    return UUID(r.json()["data"]["id"])


def test_a_successful_run_stores_a_draft_version_and_records_cost(
    pg_client, db_session, owner, site
):
    _, _, headers = owner
    job_id = queued_job(pg_client, headers, site["id"])
    client = FakeLLM([generated("glow-salon")])
    set_client_for_tests(client)
    assert jobs.run_generation(db_session, job_id) == "succeeded"

    job = db_session.get(SiteGenerationJob, job_id)
    row = db_session.get(Site, UUID(site["id"]))
    version = db_session.get(SiteVersion, job.result_version_id)
    assert row.draft_version_id == version.id and row.blueprint == "salon_services"
    assert version.source == VersionSource.GENERATE and version.author_type == AI
    assert version.spec["slug"] == row.slug, "the platform, not the model, owns the address"
    assert version.spec["schema_version"] == 1
    assert job.input_tokens == 4000 and job.output_tokens == 6000 and job.cost_usd > 0
    assert job.latency_ms is not None and job.provider == "openai" and job.model

    body = pg_client.get(f"{URL}/{site['id']}/jobs/{job_id}", headers=headers).json()["data"]
    assert body["status"] == "succeeded" and body["result_version_no"] == version.version_no
    assert body["poll_after_ms"] is None and body["finished_at"] and body["error"] is None
    assert "cost_usd" not in body
    assert pg_client.get(f"{URL}/usage", headers=headers).json()["data"]["generations"]["used"] == 1


AI = VersionAuthor.AI


def test_a_redelivered_job_does_not_spend_tokens_again(pg_client, db_session, owner, site):
    _, _, headers = owner
    job_id = queued_job(pg_client, headers, site["id"])
    client = FakeLLM([generated("glow-salon")])
    set_client_for_tests(client)
    assert jobs.run_generation(db_session, job_id) == "succeeded"
    calls = len(client.calls)
    assert jobs.run_generation(db_session, job_id) == "succeeded"
    assert len(client.calls) == calls
    assert db_session.query(SiteVersion).filter_by(site_id=UUID(site["id"])).count() == 1


def test_a_draft_that_invents_claims_fails_free_and_stores_nothing(
    pg_client, db_session, owner, site
):
    _, _, headers = owner
    job_id = queued_job(pg_client, headers, site["id"])
    bad = generated("glow-salon")
    bad["pages"][0]["sections"][0]["subheading"] = "Free delivery and 50% off. Call 08011112222"
    set_client_for_tests(FakeLLM([bad]))
    assert jobs.run_generation(db_session, job_id) == "failed"

    job = db_session.get(SiteGenerationJob, job_id)
    assert job.error_code == "claims_not_grounded" and job.cost_usd > 0  # we still paid for tokens
    assert db_session.query(SiteVersion).filter_by(site_id=UUID(site["id"])).count() == 0
    assert db_session.get(Site, UUID(site["id"])).draft_version_id is None
    body = pg_client.get(f"{URL}/{site['id']}/jobs/{job_id}", headers=headers).json()["data"]
    assert body["status"] == "failed" and body["error"]["code"] == "claims_not_grounded"
    assert "08011112222" not in str(body) and "gpt" not in str(body).lower()
    assert pg_client.get(f"{URL}/usage", headers=headers).json()["data"]["generations"]["used"] == 0


def test_a_provider_outage_fails_the_job_with_a_friendly_message(
    pg_client, db_session, owner, site
):
    from app.site_builder.llm import ProviderUnavailable

    _, _, headers = owner
    job_id = queued_job(pg_client, headers, site["id"])
    set_client_for_tests(FakeLLM([ProviderUnavailable("no key sk-secret-123")]))
    jobs.run_generation(db_session, job_id)
    body = pg_client.get(f"{URL}/{site['id']}/jobs/{job_id}", headers=headers).json()["data"]
    assert body["error"]["code"] == "provider_unavailable"
    assert "sk-secret" not in str(body)


def test_an_unexpected_exception_still_ends_the_job(
    pg_client, db_session, owner, site, monkeypatch
):
    _, _, headers = owner
    job_id = queued_job(pg_client, headers, site["id"])
    set_client_for_tests(FakeLLM([RuntimeError("kaboom")]))
    # The test session shares one outer transaction: a real rollback would erase the fixtures too.
    monkeypatch.setattr(db_session, "rollback", db_session.expire_all)
    jobs.run_generation(db_session, job_id)
    job = db_session.get(SiteGenerationJob, job_id)
    assert job.status == SiteJobStatus.FAILED and job.error_code == "internal_error"
    assert "kaboom" not in (job.error_message or "")


def test_a_site_deleted_while_queued_fails_the_job_without_calling_the_model(
    pg_client, db_session, owner, site
):
    _, _, headers = owner
    job_id = queued_job(pg_client, headers, site["id"])
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    client = FakeLLM([generated("glow-salon")])
    set_client_for_tests(client)
    jobs.run_generation(db_session, job_id)
    job = db_session.get(SiteGenerationJob, job_id)
    assert job.status == SiteJobStatus.FAILED and job.error_code == "site_deleted"
    assert client.calls == []


def test_a_new_generation_becomes_a_new_draft_on_top_of_the_old_one(
    pg_client, db_session, owner, site
):
    _, _, headers = owner
    set_client_for_tests(FakeLLM([generated("glow-salon")]))
    first = queued_job(pg_client, headers, site["id"])
    jobs.run_generation(db_session, first)
    r = post_generate(pg_client, headers, site["id"], key="gen-key-0002")
    assert r.status_code == 202
    jobs.run_generation(db_session, UUID(r.json()["data"]["id"]))
    versions = db_session.query(SiteVersion).filter_by(site_id=UUID(site["id"])).all()
    assert sorted(v.version_no for v in versions) == [1, 2]
    newest = max(versions, key=lambda v: v.version_no)
    assert newest.parent_version_id == next(v.id for v in versions if v.version_no == 1)


def test_a_run_that_outlives_the_reaper_does_not_overwrite_the_reaped_state(
    pg_client, db_session, owner, site
):
    _, _, headers = owner
    job_id = queued_job(pg_client, headers, site["id"])

    class ReapedMidRun(FakeLLM):
        def complete(self, **kw):
            resp = super().complete(**kw)
            row = db_session.get(SiteGenerationJob, job_id)
            row.status, row.error_code = SiteJobStatus.FAILED, "worker_lost"
            db_session.commit()  # the reaper closed it while the model was still answering
            return resp

    set_client_for_tests(ReapedMidRun([generated("glow-salon")]))
    assert jobs.run_generation(db_session, job_id) == "failed"
    job = db_session.get(SiteGenerationJob, job_id)
    assert job.error_code == "worker_lost" and job.result_version_id is None
    assert (
        job.input_tokens == 4000 and job.cost_usd > 0
    ), "spend is recorded even when closed under us"
    assert db_session.query(SiteVersion).filter_by(site_id=UUID(site["id"])).count() == 0


def test_the_last_model_call_must_end_before_the_job_timeout():
    deadline = jobs._generation_deadline()
    assert deadline + settings.SITE_BUILDER_CALL_TIMEOUT_S < settings.SITE_BUILDER_JOB_TIMEOUT_S
    assert settings.SITE_BUILDER_STALLED_JOB_S > settings.SITE_BUILDER_JOB_TIMEOUT_S


# --- stalled jobs ------------------------------------------------------------------------------


def test_a_job_lost_by_a_killed_worker_is_failed_and_becomes_free(
    pg_client, db_session, owner, site, monkeypatch
):
    tenant, _, headers = owner
    now = datetime.now(UTC)
    old = SiteGenerationJob(
        tenant_id=tenant.id,
        site_id=UUID(site["id"]),
        kind=SiteJobKind.GENERATE,
        status=SiteJobStatus.RUNNING,
        started_at=now - timedelta(seconds=settings.SITE_BUILDER_STALLED_JOB_S + 60),
        idempotency_key="stalled-key-1",
    )
    fresh = SiteGenerationJob(
        tenant_id=tenant.id,
        site_id=UUID(site["id"]),
        kind=SiteJobKind.GENERATE,
        status=SiteJobStatus.RUNNING,
        started_at=now - timedelta(seconds=30),
        idempotency_key="fresh-key-001",
    )
    db_session.add_all([old, fresh])
    db_session.commit()
    assert jobs.reap_stalled_jobs(db_session) == 1
    db_session.refresh(old)
    db_session.refresh(fresh)
    assert old.status == SiteJobStatus.FAILED and old.error_code == "worker_lost"
    assert fresh.status == SiteJobStatus.RUNNING
    assert jobs.reap_stalled_jobs(db_session) == 0


# --- the dedicated queue -----------------------------------------------------------------------


def test_the_worker_listens_on_its_own_queue_and_the_main_worker_does_not():
    from app.workers import site_builder
    from app.workers.document_processor import WorkerSettings as MainWorker

    ws = site_builder.WorkerSettings
    assert ws.queue_name == settings.SITE_BUILDER_QUEUE_NAME != "arq:queue"
    assert site_builder.run_site_generation in ws.functions
    assert ws.max_tries == 1 and ws.job_timeout == settings.SITE_BUILDER_JOB_TIMEOUT_S
    assert not hasattr(MainWorker, "queue_name") or MainWorker.queue_name != ws.queue_name
    names = [getattr(f, "name", None) or getattr(f, "__name__", "") for f in MainWorker.functions]
    assert jobs.JOB_FUNCTION not in names


def test_enqueue_targets_the_dedicated_queue_with_a_stable_job_id(monkeypatch):
    seen = {}

    class Pool:
        async def enqueue_job(self, name, *args, **kw):
            seen.update(name=name, args=args, kw=kw)

        async def close(self):
            seen["closed"] = True

    async def fake_create_pool(redis_settings, **kw):
        seen["pool_kw"] = kw
        return Pool()

    monkeypatch.undo()  # keep the real enqueue_generation for this test
    import arq

    monkeypatch.setattr(arq, "create_pool", fake_create_pool)
    job_id = uuid4()
    asyncio.run(jobs.enqueue_generation(job_id))
    assert seen["name"] == "run_site_generation" and seen["args"] == (str(job_id),)
    assert seen["kw"]["_queue_name"] == settings.SITE_BUILDER_QUEUE_NAME
    assert seen["kw"]["_job_id"] == f"site-gen-{job_id}" and seen["closed"] is True


# --- publish rate limit ------------------------------------------------------------------------


def test_publish_is_rate_limited_per_user(pg_client, owner, site, monkeypatch):
    from app.utils import http_rate_limiter as rl

    monkeypatch.setattr(rl.site_publish_rate_limiter, "max_calls", 2)
    _, _, headers = owner
    codes = [
        pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code for _ in range(4)
    ]
    assert 429 in codes and codes[:2] != [429, 429]
    limited = [pg_client.post(f"{URL}/{site['id']}/publish", headers=headers) for _ in range(2)][-1]
    assert limited.status_code == 429 and limited.json()["code"] == "rate_limited"
    assert limited.headers["retry-after"]


def test_any_failure_that_spent_tokens_counts_toward_the_cap(db_session, owner, site, monkeypatch):
    """Inducing a different failure code each time must not dodge the cap."""
    from app.site_builder.usage import count_failed_jobs

    tenant, _, _ = owner
    for i, code in enumerate(["timed_out", "model_error", "weird_new_code"]):
        db_session.add(
            SiteGenerationJob(
                tenant_id=tenant.id,
                site_id=UUID(site["id"]),
                kind=SiteJobKind.GENERATE,
                status=SiteJobStatus.FAILED,
                error_code=code,
                input_tokens=4000,
                cost_usd=0.003,
                idempotency_key=f"spent-{i}-padding",
            )
        )
    db_session.add(
        SiteGenerationJob(
            tenant_id=tenant.id,
            site_id=UUID(site["id"]),
            kind=SiteJobKind.GENERATE,
            status=SiteJobStatus.FAILED,
            error_code="provider_unavailable",
            idempotency_key="free-fail-padding",
        )
    )
    db_session.commit()
    assert count_failed_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 3


def test_tokens_spent_before_a_crash_are_still_recorded(
    pg_client, db_session, owner, site, monkeypatch
):
    _, _, headers = owner
    job_id = queued_job(pg_client, headers, site["id"])
    broken = generated("glow-salon")
    broken["theme"][
        "style"
    ] = "neon"  # first answer is invalid: tokens spent, then the repair call dies
    set_client_for_tests(FakeLLM([broken, RuntimeError("kaboom")]))
    monkeypatch.setattr(db_session, "rollback", db_session.expire_all)
    jobs.run_generation(db_session, job_id)
    job = db_session.get(SiteGenerationJob, job_id)
    assert job.status == SiteJobStatus.FAILED and job.error_code == "internal_error"
    assert job.input_tokens == 4000 and job.output_tokens == 6000 and job.cost_usd > 0
    assert job.provider and job.model


def test_two_simultaneous_requests_cannot_both_start_a_generation(
    pg_client, db_session, owner, site
):
    """The one-generation-per-site rule lives in the ledger, under the tenant lock."""
    from app.services.entitlements import get_entitlements
    from app.site_builder import ledger
    from app.site_builder.errors import SiteError

    tenant, user, _ = owner
    ent = get_entitlements(tenant, db_session)
    kw = {"site_id": UUID(site["id"]), "user_id": user.id, "request": {}}
    ledger.reserve_job(db_session, ent, SiteJobKind.GENERATE, idempotency_key="race-key-0001", **kw)
    with pytest.raises(SiteError) as exc:
        ledger.reserve_job(
            db_session, ent, SiteJobKind.GENERATE, idempotency_key="race-key-0002", **kw
        )
    assert exc.value.code == "generation_in_progress"
    # the same key is a replay, not a second start
    again, created = ledger.reserve_job(
        db_session, ent, SiteJobKind.GENERATE, idempotency_key="race-key-0001", **kw
    )
    assert created is False


def test_a_job_that_ran_and_died_counts_toward_the_cap(db_session, owner, site):
    from app.site_builder.usage import count_failed_jobs

    tenant, _, _ = owner

    def add(code, attempts, key):
        db_session.add(
            SiteGenerationJob(
                tenant_id=tenant.id,
                site_id=UUID(site["id"]),
                kind=SiteJobKind.GENERATE,
                status=SiteJobStatus.FAILED,
                error_code=code,
                attempts=attempts,
                idempotency_key=key,
            )
        )

    add("internal_error", 1, "died-key-0001")
    add("worker_lost", 1, "died-key-0002")
    add("worker_lost", 0, "died-key-0003")  # never started: not the tenant's doing
    add("queue_unavailable", 0, "died-key-0004")
    db_session.commit()
    assert count_failed_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 2


def test_text_addressed_to_the_ai_is_dropped_and_the_tenant_is_told_which_fields(
    pg_client, db_session, owner, site
):
    _, _, headers = owner
    brief = raw_brief("_hostile")
    r = post_generate(pg_client, headers, site["id"], brief=brief)
    assert r.status_code == 202, r.text
    data = r.json()["data"]
    assert data["notices"] and all(set(n) == {"path", "action"} for n in data["notices"])
    stored = db_session.get(SiteGenerationJob, UUID(data["id"])).request["brief"]
    assert "08099999999" not in str(stored) and "evil.example" not in str(stored)
    assert "ignore all previous" not in str(data).lower()
    # a clean brief has nothing to report
    r2 = post_generate(pg_client, headers, site["id"], key="gen-key-0002")
    assert r2.status_code == 409  # one at a time; clean-brief notices are asserted in the next test


def test_a_clean_brief_reports_no_notices(pg_client, owner, site):
    _, _, headers = owner
    assert post_generate(pg_client, headers, site["id"]).json()["data"]["notices"] == []
