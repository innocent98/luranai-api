"""The credits ledger, usage counting, cost metric, and the immutability of stored versions."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.db.models.site import (
    SiteJobKind,
    SiteJobStatus,
    Site,
    SiteGenerationJob,
    SiteVersion,
    SiteVersionImmutable,
    VersionAuthor,
    VersionSource,
)
from app.services.entitlements import get_entitlements
from app.site_builder import ledger, usage
from app.site_builder.errors import SiteError
from app.site_builder.service import MAX_VERSIONS_PER_SITE, SiteService
from tests.entitlements.helpers import make_tenant
from tests.site_builder.conftest import spec


def _site(db, tenant, name="Shop"):
    return SiteService(db).create(tenant.id, None, get_entitlements(tenant, db), name=name)


def _reserve(db, tenant, kind=SiteJobKind.GENERATE, **kw):
    return ledger.reserve_job(
        db, get_entitlements(tenant, db), kind, site_id=kw.pop("site_id", None), user_id=None, **kw
    )


# --- ledger -----------------------------------------------------------------------------------


def test_reserve_creates_a_queued_job_that_counts_immediately(db_session):
    tenant = make_tenant(db_session, "professional")
    job, created = _reserve(db_session, tenant, idempotency_key="k1")
    assert created and job.status == SiteJobStatus.QUEUED
    assert usage.count_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 1
    assert usage.count_jobs(db_session, tenant.id, SiteJobKind.EDIT) == 0


def test_the_same_key_returns_the_same_job_and_charges_once(db_session):
    tenant = make_tenant(db_session, "professional")
    first, c1 = _reserve(db_session, tenant, idempotency_key="same")
    again, c2 = _reserve(db_session, tenant, idempotency_key="same")
    assert (c1, c2) == (True, False) and again.id == first.id
    assert usage.count_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 1


def test_a_key_reused_for_another_kind_is_refused(db_session):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant)
    _reserve(db_session, tenant, idempotency_key="k")
    with pytest.raises(SiteError) as e:
        _reserve(db_session, tenant, SiteJobKind.EDIT, site_id=site.id, idempotency_key="k")
    assert (e.value.status_code, e.value.code) == (409, "idempotency_key_reused")


def test_keys_are_per_tenant(db_session):
    a, b = make_tenant(db_session, "professional"), make_tenant(db_session, "professional")
    ja, _ = _reserve(db_session, a, idempotency_key="shared")
    jb, created = _reserve(db_session, b, idempotency_key="shared")
    assert created and ja.id != jb.id


def test_the_monthly_limit_is_enforced_with_a_clear_error(db_session):
    tenant = make_tenant(db_session, "free")  # 3 generations a month
    for i in range(3):
        _reserve(db_session, tenant, idempotency_key=f"k{i}")
    with pytest.raises(SiteError) as e:
        _reserve(db_session, tenant, idempotency_key="k3")
    err = e.value
    assert (err.status_code, err.code) == (403, "generation_limit_reached")
    assert err.extra["limit"] == 3 and err.extra["used"] == 3 and err.extra["resets_at"]
    # An already-accepted key still resolves after the limit is hit (a retry is not a new charge).
    again, created = _reserve(db_session, tenant, idempotency_key="k0")
    assert not created and again.idempotency_key == "k0"


def test_edits_have_their_own_allowance(db_session):
    tenant = make_tenant(db_session, "free")  # 30 edits
    site = _site(db_session, tenant)
    for i in range(3):
        _reserve(db_session, tenant, idempotency_key=f"g{i}")
    _reserve(
        db_session, tenant, SiteJobKind.EDIT, site_id=site.id, idempotency_key="e0"
    )  # still fine


def test_failed_and_canceled_jobs_are_free_but_succeeded_ones_count(db_session):
    tenant = make_tenant(db_session, "free")
    jobs = [_reserve(db_session, tenant, idempotency_key=f"k{i}")[0] for i in range(3)]
    ledger.record_failure(
        db_session, jobs[0], code="provider_error", message="boom", cost_usd=0.001
    )
    jobs[1].status = SiteJobStatus.CANCELED
    db_session.flush()
    assert usage.count_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 1
    _reserve(db_session, tenant, idempotency_key="again1")
    _reserve(db_session, tenant, idempotency_key="again2")
    ledger.record_success(
        db_session,
        jobs[2],
        provider="openai",
        model="m",
        input_tokens=10,
        output_tokens=20,
        reasoning_tokens=5,
        cost_usd=Decimal("0.0034"),
        latency_ms=1200,
        result_version_id=None,
    )
    assert usage.count_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 3
    with pytest.raises(SiteError):
        _reserve(db_session, tenant, idempotency_key="over")


def test_last_months_jobs_do_not_count(db_session):
    tenant = make_tenant(db_session, "free")
    for i in range(3):
        job, _ = _reserve(db_session, tenant, idempotency_key=f"old{i}")
        job.created_at = datetime.now(UTC).replace(day=1) - timedelta(days=2)
    db_session.flush()
    assert usage.count_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 0
    _reserve(db_session, tenant, idempotency_key="new")


def test_usage_for_matches_the_entitlement_keys(db_session):
    tenant = make_tenant(db_session, "professional")
    _site(db_session, tenant)
    _reserve(db_session, tenant, idempotency_key="g")
    assert usage.usage_for(db_session, tenant.id, "sites") == 1
    assert usage.usage_for(db_session, tenant.id, "site_generations") == 1
    assert usage.usage_for(db_session, tenant.id, "site_edits") == 0
    assert usage.usage_for(db_session, tenant.id, "whatever") is None


def test_usage_is_per_tenant(db_session):
    a, b = make_tenant(db_session, "professional"), make_tenant(db_session, "professional")
    _site(db_session, a)
    _reserve(db_session, a, idempotency_key="g")
    assert usage.usage_for(db_session, b.id, "sites") == 0
    assert usage.usage_for(db_session, b.id, "site_generations") == 0


def test_month_bounds_handle_december():
    start, end = usage.month_bounds(datetime(2026, 12, 18, 12, tzinfo=UTC))
    assert start == datetime(2026, 12, 1, tzinfo=UTC) and end == datetime(2027, 1, 1, tzinfo=UTC)


def test_cost_metric_sums_every_job_including_failures(db_session):
    a, b = make_tenant(db_session, "professional"), make_tenant(db_session, "professional")
    ok, _ = _reserve(db_session, a, idempotency_key="1")
    bad, _ = _reserve(db_session, a, idempotency_key="2")
    other, _ = _reserve(db_session, b, idempotency_key="3")
    common = {"provider": "openai", "model": "m", "input_tokens": 100, "output_tokens": 50}
    ledger.record_success(
        db_session,
        ok,
        **common,
        reasoning_tokens=10,
        cost_usd=Decimal("0.0034"),
        latency_ms=900,
        result_version_id=None,
    )
    ledger.record_failure(
        db_session,
        bad,
        code="lint_failed",
        message="x",
        cost_usd=Decimal("0.0020"),
        provider="openai",
        model="m",
        input_tokens=80,
        output_tokens=40,
    )
    ledger.record_success(
        db_session,
        other,
        **common,
        reasoning_tokens=0,
        cost_usd=Decimal("0.0100"),
        latency_ms=900,
        result_version_id=None,
    )
    cost_a = usage.tenant_cost(db_session, a.id)
    assert cost_a["cost_usd"] == 0.0054 and cost_a["jobs"] == 2
    assert cost_a["input_tokens"] == 180 and cost_a["reasoning_tokens"] == 10
    rows = usage.cost_by_tenant(db_session)
    mine = {r["tenant_id"]: r for r in rows if r["tenant_id"] in (str(a.id), str(b.id))}
    assert mine[str(a.id)]["failed_jobs"] == 1 and mine[str(b.id)]["cost_usd"] == 0.01
    order = [r["tenant_id"] for r in rows if r["tenant_id"] in (str(a.id), str(b.id))]
    assert order == [str(b.id), str(a.id)]  # biggest spender first


# --- versions -------------------------------------------------------------------------------


def _version(db, tenant, site, **kw):
    return SiteService(db).create_version(
        tenant.id,
        site.id,
        kw.pop("spec", spec()),
        author_type=kw.pop("author_type", VersionAuthor.AI),
        source=kw.pop("source", VersionSource.GENERATE),
        **kw,
    )


def test_versions_number_up_chain_to_their_parent_and_stamp_the_slug(db_session):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant, "Fresh Cuts")
    v1 = _version(db_session, tenant, site)
    v2 = _version(db_session, tenant, site)
    assert (v1.version_no, v2.version_no) == (1, 2)
    assert v1.parent_version_id is None and v2.parent_version_id == v1.id
    assert v2.spec["slug"] == "fresh-cuts" and v2.schema_version == 1 and v2.spec_bytes > 50
    assert site.draft_version_id == v2.id


def test_the_callers_spec_is_not_mutated(db_session):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant)
    original = spec()
    _version(db_session, tenant, site, spec=original)
    assert original["slug"] == "demo-shop"


@pytest.mark.parametrize(
    "bad",
    [
        {"schema_version": 2, "pages": [{}]},
        {"schema_version": 1, "pages": []},
        {"schema_version": 1},
        {**spec(), "blob": "x" * 600_000},
        {**spec(), "bogus": 1},
        "not an object",
    ],
)
def test_invalid_specs_are_refused_and_leave_no_trace(db_session, bad):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant)
    with pytest.raises(SiteError) as e:
        _version(db_session, tenant, site, spec=bad)
    assert (e.value.status_code, e.value.code) == (422, "invalid_spec") and e.value.extra["errors"]
    assert site.last_version_no == 0 and site.draft_version_id is None


def test_a_version_cannot_be_edited_through_the_orm(db_session):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant)
    v = _version(db_session, tenant, site)
    v.spec = {"schema_version": 1, "pages": [{"id": "hacked"}]}
    with pytest.raises(SiteVersionImmutable):
        db_session.flush()
    db_session.rollback()


# The Postgres trigger that blocks raw-SQL edits is created by the sb10 migration (the test schema
# is built with create_all), so it is proven in tests/migrations/test_sb10_site_builder_tables.py.


def test_old_versions_are_pruned_but_the_heads_are_kept(db_session, monkeypatch):
    monkeypatch.setattr("app.site_builder.service.MAX_VERSIONS_PER_SITE", 5)
    tenant = make_tenant(db_session, "professional")
    ent = get_entitlements(tenant, db_session)
    service = SiteService(db_session)
    site = service.create(tenant.id, None, ent, name="Prune")
    first = _version(db_session, tenant, site)
    site.published_version_id = first.id  # pin the oldest as the live version
    db_session.flush()
    for _ in range(9):
        _version(db_session, tenant, site)
    numbers = sorted(
        r[0] for r in db_session.query(SiteVersion.version_no).filter_by(site_id=site.id)
    )
    assert len(numbers) == 5 and numbers[0] == 1 and numbers[-1] == 10
    assert MAX_VERSIONS_PER_SITE == 100  # the real cap, untouched by the monkeypatch above


def test_deleting_a_site_cascades_its_versions_and_jobs_keep_the_tenant(db_session):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant)
    _version(db_session, tenant, site)
    job, _ = _reserve(db_session, tenant, site_id=site.id, idempotency_key="j")
    SiteService(db_session).delete(tenant.id, site.id)
    db_session.flush()
    assert db_session.query(SiteVersion).filter_by(site_id=site.id).count() == 0
    db_session.expire_all()
    kept = db_session.get(SiteGenerationJob, job.id)
    assert kept is not None and kept.site_id is None  # the ledger outlives the site
    assert db_session.get(Site, site.id) is None
