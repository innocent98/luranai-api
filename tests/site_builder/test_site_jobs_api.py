"""Site jobs: the plan limits the ledger enforces, polling over HTTP, stalled jobs and the queue."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.core.config import settings
from app.db.models.site import SiteGenerationJob, SiteJobKind, SiteJobStatus
from app.db.models.user import UserRole
from app.services.entitlements import get_entitlements
from app.site_builder import jobs, ledger
from app.site_builder.errors import SiteError
from app.site_builder.usage import count_failed_jobs
from tests.entitlements.helpers import make_user
from tests.site_builder.conftest import URL, create_site, new_tenant


@pytest.fixture
def site(pg_client, owner):
    _, _, headers = owner
    return create_site(pg_client, headers, name="Glow Beauty Lounge")


def reserve(db_session, owner, site_id, key):
    """A queued build job, reserved the way the chat builder reserves one."""
    tenant, user, _ = owner
    job, _ = ledger.reserve_job(
        db_session,
        get_entitlements(tenant, db_session),
        SiteJobKind.GENERATE,
        site_id=UUID(site_id),
        user_id=user.id,
        idempotency_key=key,
        request={},
    )
    db_session.commit()
    return job


def used(pg_client, headers):
    return pg_client.get(f"{URL}/usage", headers=headers).json()["data"]["generations"]["used"]


# --- the ledger's limits -----------------------------------------------------------------------


def test_generation_is_charged_until_it_fails(pg_client, db_session, owner, site):
    _, _, headers = owner
    assert used(pg_client, headers) == 0
    job = reserve(db_session, owner, site["id"], "charged-key-0001")
    assert used(pg_client, headers) == 1
    ledger.record_failure(db_session, job, code="provider_unavailable", message="x")
    db_session.commit()
    assert used(pg_client, headers) == 0


def test_the_plan_limit_stops_a_generation(db_session, site, owner):
    tenant, _, _ = owner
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
    with pytest.raises(SiteError) as exc:
        reserve(db_session, owner, site["id"], "over-the-limit-1")
    assert exc.value.status_code == 403 and exc.value.code == "generation_limit_reached"


def test_repeated_failures_caused_by_the_tenants_brief_pause_generation(
    db_session, owner, site, monkeypatch
):
    monkeypatch.setattr(settings, "SITE_BUILDER_MONTHLY_FAILED_JOBS_CAP", 2)
    tenant, _, _ = owner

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
    job = reserve(db_session, owner, site["id"], "after-one-fail")
    # that one is still active; finish it as a tenant-caused failure to reach the cap
    job.status, job.error_code = SiteJobStatus.FAILED, "invalid_output"
    db_session.commit()
    with pytest.raises(SiteError) as exc:
        reserve(db_session, owner, site["id"], "after-two-fail")
    assert exc.value.status_code == 429 and exc.value.code == "too_many_failed_generations"


# --- GET jobs ----------------------------------------------------------------------------------


def test_a_job_can_be_polled_and_listed(pg_client, db_session, owner, site):
    _, _, headers = owner
    job_id = str(reserve(db_session, owner, site["id"], "polled-key-0001").id)
    got = pg_client.get(f"{URL}/{site['id']}/jobs/{job_id}", headers=headers)
    assert got.status_code == 200, got.text
    data = got.json()["data"]
    assert data["id"] == job_id and data["status"] == "queued" and data["kind"] == "generate"
    assert data["site_id"] == site["id"] and data["error"] is None
    assert data["poll_after_ms"] == 2000 and data["result_version_id"] is None
    assert "cost_usd" not in data and "provider" not in data
    listed = pg_client.get(f"{URL}/{site['id']}/jobs", headers=headers).json()["data"]
    assert [j["id"] for j in listed] == [job_id]


def test_a_job_is_invisible_to_other_tenants_and_other_sites(pg_client, db_session, owner, site):
    _, _, headers = owner
    job_id = str(reserve(db_session, owner, site["id"], "hidden-key-0001").id)
    _, _, other = new_tenant(db_session)
    other_site = create_site(pg_client, other, name="Other Shop")
    for path in (
        f"{URL}/{site['id']}/jobs/{job_id}",  # a stranger asking via our site
        f"{URL}/{other_site['id']}/jobs/{job_id}",  # a stranger asking via theirs
    ):
        r = pg_client.get(path, headers=other)
        assert r.status_code == 404, path
    assert pg_client.get(f"{URL}/{site['id']}/jobs", headers=other).status_code == 404
    own_other_site = create_site(pg_client, headers, name="Second Shop")
    r = pg_client.get(f"{URL}/{own_other_site['id']}/jobs/{job_id}", headers=headers)
    assert r.status_code == 404 and r.json()["code"] == "job_not_found"
    assert pg_client.get(f"{URL}/{site['id']}/jobs/{uuid4()}", headers=headers).status_code == 404


def test_a_viewer_can_poll(pg_client, db_session, owner, site):
    tenant, _, _ = owner
    job = reserve(db_session, owner, site["id"], "viewer-key-0001")
    _, viewer = make_user(db_session, tenant, UserRole.VIEWER)
    assert pg_client.get(f"{URL}/{site['id']}/jobs/{job.id}", headers=viewer).status_code == 200


# --- stalled jobs ------------------------------------------------------------------------------


def test_the_last_model_call_must_end_before_the_job_timeout():
    deadline = jobs._generation_deadline()
    assert deadline + settings.SITE_BUILDER_CALL_TIMEOUT_S < settings.SITE_BUILDER_JOB_TIMEOUT_S
    assert settings.SITE_BUILDER_STALLED_JOB_S > settings.SITE_BUILDER_JOB_TIMEOUT_S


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
    assert site_builder.run_site_chat_job in ws.functions
    assert ws.max_tries == 1 and ws.job_timeout == settings.SITE_BUILDER_JOB_TIMEOUT_S
    assert not hasattr(MainWorker, "queue_name") or MainWorker.queue_name != ws.queue_name
    names = [getattr(f, "name", None) or getattr(f, "__name__", "") for f in MainWorker.functions]
    assert "run_site_chat_job" not in names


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


def test_two_simultaneous_requests_cannot_both_start_a_generation(
    pg_client, db_session, owner, site
):
    """The one-generation-per-site rule lives in the ledger, under the tenant lock."""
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
