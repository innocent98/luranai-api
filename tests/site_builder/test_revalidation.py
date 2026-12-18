"""Purging the renderer: which events send which tags, delivery with retries, tenant scoping."""

import asyncio

import pytest
from arq import Retry

from app.core.config import settings
from app.db.models.offering import Offering
from app.db.models.site import Site
from app.site_builder import revalidate
from app.workers import site_builder as worker
from tests.site_builder.conftest import URL, create_site
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture)
    BASE,
    add_draft,
    add_offering,
    assert_valid,
    public_api_settings,
    published_site,
)


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(
        settings, "SITE_RENDERER_REVALIDATE_URL", "http://renderer.test/api/revalidate"
    )
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_SECRET", "s3cret")
    monkeypatch.setattr(
        revalidate,
        "_run",
        lambda tags, tenants, status=(): calls.append((list(tags), list(tenants))),
    )
    return calls


def all_tags(calls):
    return {t for tags, _ in calls for t in tags}


def test_publish_purges_the_site_its_bound_data_and_its_hosts(pg_client, db_session, sent):
    tenant, _, headers, _ = published_site(pg_client, db_session)
    site = create_site(pg_client, headers, name="Second Site")
    add_draft(db_session, tenant, site["id"])
    sent.clear()
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200
    assert sent == [
        ([f"site:{site['id']}", f"bound:{site['id']}", f"host:{site['slug']}.{BASE}"], [])
    ]


def test_unpublish_and_delete_purge_too_and_delete_sends_the_old_hosts(pg_client, db_session, sent):
    _, _, headers, site = published_site(pg_client, db_session)
    sent.clear()
    pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers)
    assert f"site:{site['id']}" in all_tags(sent)
    sent.clear()
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    assert f"site:{site['id']}" in all_tags(sent)
    assert f"host:{site['slug']}.{BASE}" in all_tags(
        sent
    )  # the host of a site that no longer exists


def test_an_address_change_sends_both_the_old_and_the_new_host(pg_client, db_session, sent):
    tenant, _, headers = __import__(
        "tests.site_builder.conftest", fromlist=["new_tenant"]
    ).new_tenant(db_session)
    site = create_site(pg_client, headers, name="Renamable")
    sent.clear()
    r = pg_client.patch(f"{URL}/{site['id']}", json={"slug": "brand-new-name"}, headers=headers)
    assert r.status_code == 200
    tags = all_tags(sent)
    assert {f"host:{site['slug']}.{BASE}", f"host:brand-new-name.{BASE}"} <= tags
    sent.clear()
    pg_client.patch(f"{URL}/{site['id']}", json={"name": "Just a rename"}, headers=headers)
    assert sent == []  # a name change moves no host


def test_a_committed_offering_change_purges_that_tenants_sites(
    pg_client, db_session, sent, monkeypatch
):
    revalidate.install_listeners()
    tenant, _, _, site = published_site(pg_client, db_session)
    sent.clear()
    add_offering(db_session, tenant, "New dish")  # commits
    assert ([], [str(tenant.id)]) in sent
    sent.clear()
    row = db_session.query(Offering).filter_by(tenant_id=tenant.id).one()
    row.price = 5000
    db_session.commit()
    assert ([], [str(tenant.id)]) in sent
    sent.clear()
    db_session.query(Site).count()  # a read, and an unrelated commit, send nothing
    db_session.commit()
    assert sent == []


def test_a_rolled_back_offering_change_sends_nothing(pg_client, db_session, sent):
    revalidate.install_listeners()
    tenant, _, _, _ = published_site(pg_client, db_session)
    sent.clear()
    row = add_offering(db_session, tenant, "Temp")
    sent.clear()
    row.price = 1
    db_session.flush()
    db_session.rollback()
    db_session.commit()
    assert sent == []


def test_nothing_is_queued_when_no_renderer_is_configured(pg_client, db_session, monkeypatch):
    called = []
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_URL", "")
    monkeypatch.setattr(revalidate, "_run", lambda *a: called.append(a))
    _, _, headers, site = published_site(pg_client, db_session)
    pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers)
    assert called == []


def test_a_failing_queue_never_fails_the_request(pg_client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_URL", "http://renderer.test/x")

    def broken(*a):
        raise RuntimeError("redis is down")

    monkeypatch.setattr(revalidate, "_run", broken)
    _, _, headers, site = published_site(pg_client, db_session)
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).status_code == 200


def test_tags_are_validated_deduplicated_and_capped():
    good = ["site:abc", "bound:abc", "host:a.b.com"]
    bad = ["", "site:", "site:a b", "host:UPPER.com", "other:x", "site:" + "a" * 65, "host:x/y"]
    assert revalidate.clean_tags(good + good + bad) == good
    many = [f"site:{i}" for i in range(80)]
    assert len(revalidate.clean_tags(many)) == 80  # nothing is cut silently; delivery chunks
    assert [len(c) for c in revalidate.chunks(revalidate.clean_tags(many))] == [50, 30]
    for chunk in revalidate.chunks(revalidate.clean_tags(many)):
        assert_valid("public-api-revalidate", {"tags": chunk})
    assert_valid("public-api-revalidate", {"tags": good})


def test_bound_tags_cover_only_published_sites_of_the_named_tenants(pg_client, db_session):
    a, _, headers_a, site_a = published_site(pg_client, db_session)
    b, _, _, site_b = published_site(pg_client, db_session, name="B Shop")
    draft_only = create_site(pg_client, headers_a, name="Never published")
    tags = revalidate.tags_for_tenants(db_session, [str(a.id), "not-a-uuid"])
    assert tags == [f"bound:{site_a['id']}"]
    assert revalidate.tags_for_tenants(db_session, []) == []
    assert f"bound:{draft_only['id']}" not in tags and f"bound:{site_b['id']}" not in tags


def _run(coro):
    return asyncio.run(coro)


def test_delivery_posts_the_tags_with_the_secret_and_reports_delivered(monkeypatch):
    monkeypatch.setattr(
        settings, "SITE_RENDERER_REVALIDATE_URL", "http://renderer.test/api/revalidate"
    )
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_SECRET", "s3cret")
    posted = []

    async def fake_post(tags):
        posted.append(tags)
        return True, 200

    monkeypatch.setattr(revalidate, "post_tags", fake_post)
    out = _run(worker.deliver_site_revalidation({"job_try": 1}, ["site:abc", "site:abc"], []))
    assert out == "delivered" and posted == [["site:abc"]]


def test_delivery_retries_with_backoff_then_gives_up_after_about_five_minutes(monkeypatch):
    monkeypatch.setattr(
        settings, "SITE_RENDERER_REVALIDATE_URL", "http://renderer.test/api/revalidate"
    )
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_SECRET", "s3cret")

    async def down(tags):
        return False, 503

    monkeypatch.setattr(revalidate, "post_tags", down)
    delays = []
    for attempt in range(1, len(revalidate.BACKOFF) + 1):
        with pytest.raises(Retry) as info:
            _run(worker.deliver_site_revalidation({"job_try": attempt}, ["site:abc"], []))
        delays.append(info.value.defer_score / 1000 if info.value.defer_score else None)
    assert sum(revalidate.BACKOFF) in range(240, 361)  # about five minutes
    final = _run(
        worker.deliver_site_revalidation({"job_try": len(revalidate.BACKOFF) + 1}, ["site:abc"], [])
    )
    assert final == "failed"


def test_delivery_skips_when_unconfigured_or_empty(monkeypatch):
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_URL", "")
    assert _run(worker.deliver_site_revalidation({}, ["site:abc"], [])) == "skipped"
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_URL", "http://x.test")
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_SECRET", "s3cret")
    assert _run(worker.deliver_site_revalidation({}, [], [])) == "skipped"


def test_the_post_sends_a_bearer_secret_and_a_json_tag_list(monkeypatch):
    import httpx

    monkeypatch.setattr(
        settings, "SITE_RENDERER_REVALIDATE_URL", "http://renderer.test/api/revalidate"
    )
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_SECRET", "s3cret")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        seen["body"] = request.read()
        return httpx.Response(200, json={"revalidated": ["site:abc"], "at": "2026-12-18T10:15:03Z"})

    real = httpx.AsyncClient

    class Mocked(real):
        def __init__(self, *a, **kw):
            super().__init__(*a, transport=httpx.MockTransport(handler), **kw)

    monkeypatch.setattr(httpx, "AsyncClient", Mocked)
    assert _run(revalidate.post_tags(["site:abc"])) == (True, 200)
    assert seen["auth"] == "Bearer s3cret" and seen["body"] == b'{"tags":["site:abc"]}'


def test_the_worker_registers_the_delivery_job_and_the_lapse_sweep():
    names = {
        getattr(f, "name", getattr(f, "__name__", "")) for f in worker.WorkerSettings.functions
    }
    assert {"run_site_generation", revalidate.JOB_FUNCTION} <= names
    cron_names = {c.name for c in worker.WorkerSettings.cron_jobs}
    assert any("sweep_site_plan_lapses" in n for n in cron_names)
    assert worker.WorkerSettings.max_tries == 1  # model calls are never re-run automatically


def test_two_identical_purges_in_a_row_are_both_queued(monkeypatch):
    """Publish then unpublish send the same tags; the second must not be swallowed as a duplicate."""
    import arq

    queued = []

    class FakeRedis:
        async def enqueue_job(self, fn, *args, **kw):
            queued.append((fn, args, kw["_job_id"], kw["_queue_name"]))

        async def close(self):
            pass

    async def fake_pool(*a, **kw):
        return FakeRedis()

    monkeypatch.setattr(arq, "create_pool", fake_pool)
    monkeypatch.setattr(revalidate, "_pool", None)
    _run(revalidate._enqueue(["site:abc"], [], []))
    _run(revalidate._enqueue(["site:abc"], [], []))
    assert len(queued) == 2 and queued[0][2] != queued[1][2]
    assert queued[0][0] == revalidate.JOB_FUNCTION
    assert queued[0][3] == settings.SITE_BUILDER_QUEUE_NAME
