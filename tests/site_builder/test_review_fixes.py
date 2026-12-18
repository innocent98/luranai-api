"""Findings 3 and 7 to 9 of the security review of the generation PR, each reproduced first."""

from uuid import UUID

import pytest

from app.core.config import settings
from app.db.models.site import SiteGenerationJob, SiteJobKind, SiteJobStatus
from app.site_builder import generator as gen
from app.site_builder import jobs
from app.site_builder.brief import check_brief
from app.site_builder.llm import ModelCallError, set_client_for_tests
from app.site_builder.usage import count_failed_jobs, count_jobs
from tests.site_builder.conftest import URL, create_site
from tests.site_builder.fake_llm import FakeLLM
from tests.site_builder.sb_fixtures import brief, generated, raw_brief

KEY = "fix-key-0001"


@pytest.fixture(autouse=True)
def fake_queue_and_model(monkeypatch):
    queued: list[UUID] = []

    async def fake_enqueue(job_id):
        queued.append(job_id)

    monkeypatch.setattr(jobs, "enqueue_generation", fake_enqueue)
    yield queued
    set_client_for_tests(None)


@pytest.fixture
def site(pg_client, owner):
    _, _, headers = owner
    return create_site(pg_client, headers, name="Glow Beauty Lounge")


def post_generate(client, headers, site_id, brief_doc=None, key=KEY, **body):
    return client.post(
        f"{URL}/{site_id}/generate",
        json={"brief": brief_doc or raw_brief("glow-salon"), **body},
        headers={**headers, "Idempotency-Key": key},
    )


# --- 3. a provider timeout costs money: it must be estimated and counted -------------------------


def test_a_timeout_records_an_estimated_cost_and_the_worst_case_output():
    client = FakeLLM([ModelCallError("timed out", retryable=True, timed_out=True)])
    out = gen.generate_site(brief("glow-salon"), client=client)
    assert out.code == gen.MODEL_ERROR
    assert out.meter.usage.input_tokens > 1000, "the prompt was sent, so its tokens are billable"
    assert out.meter.usage.output_tokens == client.calls[0]["max_tokens"]
    assert out.meter.usd > 0 and out.meter.estimated_calls == 1


def test_a_refused_connection_is_free():
    client = FakeLLM([ModelCallError("connection refused", retryable=True)])
    out = gen.generate_site(brief("glow-salon"), client=client)
    assert out.code == gen.MODEL_ERROR and out.meter.usd == 0


def test_a_timed_out_job_is_recorded_with_its_estimated_cost_and_counts_toward_the_cap(
    pg_client, db_session, owner, site
):
    tenant, _, headers = owner
    job_id = UUID(post_generate(pg_client, headers, site["id"]).json()["data"]["id"])
    set_client_for_tests(FakeLLM([ModelCallError("timed out", retryable=True, timed_out=True)]))
    assert jobs.run_generation(db_session, job_id) == "failed"
    job = db_session.get(SiteGenerationJob, job_id)
    assert job.error_code == "model_error" and job.cost_usd > 0 and job.input_tokens > 0
    assert count_failed_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 1
    assert count_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 0  # still free to the tenant


@pytest.mark.parametrize("code", ["model_error", "timed_out"])
def test_model_errors_and_timeouts_after_an_attempt_count_toward_the_cap(
    db_session, owner, site, code
):
    tenant, _, _ = owner

    def job(key, attempts):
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

    job(f"ran-{code}-padding", 1)
    job(f"never-ran-{code}", 0)
    db_session.commit()
    assert count_failed_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 1


# --- 7. the idempotency digest covers every generation input -----------------------------------


def test_the_same_key_with_a_different_blueprint_is_a_conflict(pg_client, owner, site):
    _, _, headers = owner
    first = post_generate(pg_client, headers, site["id"], blueprint="auto")
    assert first.status_code == 202
    again = post_generate(pg_client, headers, site["id"], blueprint="restaurant")
    assert again.status_code == 409 and again.json()["code"] == "idempotency_key_reused"
    same = post_generate(pg_client, headers, site["id"], blueprint="auto")
    assert same.status_code == 200 and same.json()["data"]["id"] == first.json()["data"]["id"]


# --- 8. the worker re-checks the kill switch and the plan --------------------------------------


def test_a_job_picked_up_after_the_feature_was_switched_off_is_cancelled_and_free(
    pg_client, db_session, owner, site, monkeypatch
):
    tenant, _, headers = owner
    job_id = UUID(post_generate(pg_client, headers, site["id"]).json()["data"]["id"])
    assert count_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 1
    fake = FakeLLM([generated("glow-salon")])
    set_client_for_tests(fake)
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    assert jobs.run_generation(db_session, job_id) == "canceled"
    job = db_session.get(SiteGenerationJob, job_id)
    assert job.status == SiteJobStatus.CANCELED and job.error_code == "feature_disabled"
    assert fake.calls == [], "no model call, no spend"
    assert count_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 0, "the quota is released"


def test_a_job_picked_up_after_the_plan_lapsed_is_cancelled_and_free(
    pg_client, db_session, owner, site, monkeypatch
):
    tenant, _, headers = owner
    job_id = UUID(post_generate(pg_client, headers, site["id"]).json()["data"]["id"])
    fake = FakeLLM([generated("glow-salon")])
    set_client_for_tests(fake)

    class Lapsed:
        def enabled(self, key):
            return False

    monkeypatch.setattr(jobs, "get_entitlements_for_tenant_id", lambda db, tid: Lapsed())
    assert jobs.run_generation(db_session, job_id) == "canceled"
    assert db_session.get(SiteGenerationJob, job_id).error_code == "plan_changed"
    assert fake.calls == [] and count_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 0


# --- 9. images may only come from our own asset host -------------------------------------------


def _with_image(url):
    b = raw_brief("glow-salon")
    b["images"] = [url]
    return b


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/pixel.gif?uid=1",
        "https://res.cloudinary.com/someone-elses-cloud/image/upload/x.jpg",
        "https://res.cloudinary.com.evil.example/luran-cloud/image/upload/x.jpg",
        "https://picsum.photos/seed/x/1200/800",
        "https://res.cloudinary.com/luran-cloud/image/fetch/https://evil.example/p.gif",
        "https://res.cloudinary.com/luran-cloud/image/upload/../../other-cloud/image/upload/x.jpg",
        "https://res.cloudinary.com/luran-cloud/image/upload/%2e%2e/other/x.jpg",
        "https://res.cloudinary.com/luran-cloud/image/upload/a%2fb.jpg",
        "https://res.cloudinary.com/luran-cloud/image/upload/a\\b.jpg",
        "https://res.cloudinary.com/luran-cloud/raw/upload/x.html",
        "https://res.cloudinary.com/luran-cloud/video/upload/x.mp4",
    ],
)
def test_an_image_from_another_host_is_refused_at_validation(monkeypatch, url):
    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "luran-cloud")
    monkeypatch.setattr(settings, "SITE_BUILDER_IMAGE_HOSTS", "illustrations.luran.example")
    faults = check_brief(_with_image(url))
    assert [f.code for f in faults] == ["image_host_not_allowed"], url
    assert faults[0].path == "images[0]"


def test_our_own_cloudinary_account_and_the_illustration_host_are_allowed(monkeypatch):
    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "luran-cloud")
    monkeypatch.setattr(settings, "SITE_BUILDER_IMAGE_HOSTS", "illustrations.luran.example")
    for url in (
        "https://res.cloudinary.com/luran-cloud/image/upload/luran/offerings/a.jpg",
        "https://illustrations.luran.example/set-1/hero.svg",
    ):
        assert check_brief(_with_image(url)) == [], url


def test_the_logo_and_offering_photos_are_checked_too(monkeypatch):
    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "luran-cloud")
    monkeypatch.setattr(settings, "SITE_BUILDER_IMAGE_HOSTS", "")
    b = raw_brief("glow-salon")
    b["images"] = []
    b["brand"]["logoUrl"] = "https://evil.example/logo.png"
    b["offerings"][0]["imageUrl"] = "https://evil.example/o.png"
    paths = sorted(f.path for f in check_brief(b) if f.code == "image_host_not_allowed")
    assert paths == ["brand.logoUrl", "offerings[0].imageUrl"]


def test_the_api_refuses_a_foreign_image_with_a_clear_error(pg_client, owner, site, monkeypatch):
    _, _, headers = owner
    monkeypatch.setattr(settings, "SITE_BUILDER_IMAGE_HOSTS", "")
    r = post_generate(pg_client, headers, site["id"], _with_image("https://evil.example/p.gif"))
    assert r.status_code == 422 and r.json()["code"] == "invalid_brief"
    assert r.json()["errors"][0]["code"] == "image_host_not_allowed"
