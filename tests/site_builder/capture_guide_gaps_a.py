"""Real response bodies for the gaps in five site-builder FE guides (core, generation, edit, content
export, abuse gates). Not collected by CI: the name does not start with `test_`. Run it against a
scratch Postgres and Redis:

    poetry run pytest tests/site_builder/capture_guide_gaps_a.py --no-cov -q

The real FastAPI app is driven (routing, auth, validation, the Postgres schema). Stand-ins replace
third parties only: the model is a scripted `FakeLLM`, the QA worker a fake gate, the job queue a
no-op (the job body is called directly). Where a state could not be reached over HTTP it was set in
the database, and the capture's `note` says so. Files are written as `gaps-NN-<name>.json` next to
the guide's other captures; no existing capture is touched.

The steps that call `POST /sites/{id}/generate` no longer run once luranai-api#340 (which removes that route)
is merged; their captures are kept as a record.
"""

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.core.config import settings
from app.db.models.audit import AuditLog
from app.db.models.offering import OfferingStatus
from app.db.models.platform_admin import PlatformAdmin, PlatformAdminRole
from app.db.models.site import (
    Site,
    SiteGenerationJob,
    SiteJobKind,
    SiteJobStatus,
    SiteReport,
    SiteRetiredSlug,
    SiteVersion,
    VersionAuthor,
    VersionSource,
)
from app.db.models.tenant import Tenant, TenantStatus
from app.db.models.user import DeletionStatus, User, UserRole
from app.site_builder import editor, jobs, qa, reports, service as service_module
from app.site_builder.llm import ModelCallError, ProviderUnavailable, set_client_for_tests
from app.site_builder.qa import QaVerdict
from app.site_builder.service import SiteService
from app.utils import http_rate_limiter as limiters
from tests.entitlements.helpers import make_user
from tests.site_builder.conftest import URL, create_site, new_tenant, spec
from tests.site_builder.fake_llm import FakeLLM
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    add_draft,
    add_offering,
    by_host,
    host_of,
    public_api_settings,
    published_site,
    renderer,
)
from tests.site_builder.sb_fixtures import generated, raw_brief
from tests.site_builder.test_abuse_gates import ADMIN, FakeGate, _report
from tests.site_builder.test_collections import make_form, submit
from tests.site_builder.test_preview_tokens import mint, signing  # noqa: F401  (fixture)

DOCS = Path(__file__).resolve().parents[2] / "docs" / "fe-integration-captures"
KEPT_HEADERS = ("content-type", "cache-control", "retry-after", "content-disposition")
_numbers: dict[str, count] = {}


@pytest.fixture(autouse=True)
def _no_model_left_behind():
    yield
    set_client_for_tests(None)
    qa.set_gate(None)


@pytest.fixture
def queued(monkeypatch):
    """No worker: the queue records the job id; a test runs the job body itself."""
    ids: list[UUID] = []

    async def fake_enqueue(job_id):
        ids.append(job_id)

    monkeypatch.setattr(jobs, "enqueue_generation", fake_enqueue)
    return ids


def rec(folder, name, response, *, method, path, body=None, headers=None, note=""):
    out = DOCS / f"site-builder-{folder}"
    number = next(_numbers.setdefault(folder, count(1)))
    try:
        payload = response.json() if response.content else None
    except ValueError:
        payload = response.text
    if response.headers.get("content-type") == "application/zip":
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        payload = {
            "bytes": len(response.content),
            "files": {i.filename: i.file_size for i in archive.infolist()},
        }
    shown = {"Authorization": "Bearer <jwt-placeholder>"} if headers is not False else {}
    if isinstance(headers, dict):
        shown.update(headers)
    request = {"method": method, "path": path, "headers": shown}
    if body is not None:
        request["body"] = body
    doc = {
        "scenario": name,
        "note": note,
        "request": request,
        "response": {
            "status": response.status_code,
            "headers": {k: v for k, v in response.headers.items() if k in KEPT_HEADERS},
            "body": payload,
        },
    }
    text = json.dumps(doc, indent=2, ensure_ascii=False).replace("sites.test", "sites.example.test")
    (out / f"gaps-{number:02d}-{name}.json").write_text(text + "\n")
    return response


class Caller:
    """One signed-in caller that records what it asks for."""

    def __init__(self, client, folder, headers):
        self.client, self.folder, self.headers = client, folder, headers

    def __call__(self, name, method, path, *, body=None, note="", extra=None, headers=None):
        sent = {**(self.headers if headers is None else headers), **(extra or {})}
        kwargs = {"json": body} if body is not None else {}
        response = self.client.request(method, path, headers=sent, **kwargs)
        return rec(
            self.folder,
            name,
            response,
            method=method,
            path=path,
            body=body,
            headers=(extra or {}) if sent else False,
            note=note,
        )


def admin_headers(token):
    return {"Authorization": f"Bearer {token}"}


def lapse_plan(db, tenant):
    db.get(Tenant, tenant.id).subscription_status = "canceled"
    db.commit()


# ---------------------------------------------------------------------------------------- core


def test_core_slug_errors(pg_client, db_session):
    _, _, headers = new_tenant(db_session)
    call = Caller(pg_client, "core", headers)
    for name, slug in (
        ("too-short", "ab"),
        ("too-long", "a" * 41),
        ("invalid-characters", "Bad_Slug!"),
    ):
        call(f"create-slug-{name}", "POST", URL, body={"name": "x", "slug": slug})
    call("slug-check-too-short", "GET", f"{URL}/slug-check?slug=ab")
    call("slug-check-too-long", "GET", f"{URL}/slug-check?slug={'a' * 41}")


def test_core_suspended_site(pg_client, db_session, super_admin_token, signing):  # noqa: F811
    tenant, _, headers, site = published_site(pg_client, db_session)
    older = db_session.get(Site, UUID(site["id"])).draft_version_id
    add_draft(db_session, tenant, site["id"])
    owner = Caller(pg_client, "core", headers)
    staff = Caller(pg_client, "core", admin_headers(super_admin_token))
    base = f"{URL}/{site['id']}"
    platform = f"{ADMIN}/sites/{site['id']}"

    support = PlatformAdmin(
        email=f"support_{uuid4().hex[:8]}@example.com",
        hashed_password="x",
        full_name="Support Admin",
        role=next(r for r in PlatformAdminRole if r != PlatformAdminRole.SUPER_ADMIN),
        is_active=True,
    )
    db_session.add(support)
    db_session.commit()
    from app.core.security import create_access_token

    support_token = create_access_token(
        subject=str(support.id),
        additional_claims={"role": support.role.value, "admin_type": "platform_admin"},
    )
    reason = {"reason": "Phishing page reported"}
    staff(
        "suspend-not-super-admin",
        "POST",
        f"{platform}/suspend",
        body=reason,
        headers=admin_headers(support_token),
        note="A platform admin who is not a super admin.",
    )
    staff(
        "suspend-tenant-token",
        "POST",
        f"{platform}/suspend",
        body=reason,
        headers=headers,
        note="A tenant admin's token on the staff route.",
    )
    staff("suspend-blank-reason", "POST", f"{platform}/suspend", body={"reason": "   "})
    staff("suspend-short-reason", "POST", f"{platform}/suspend", body={"reason": "x"})
    staff("suspend-unknown-site", "POST", f"{ADMIN}/sites/{uuid4()}/suspend", body=reason)
    staff("suspend-ok", "POST", f"{platform}/suspend", body=reason, note="Super admin.")
    staff("suspend-again", "POST", f"{platform}/suspend", body=reason)

    owner("suspended-get-site", "GET", base)
    owner("suspended-list-filtered", "GET", f"{URL}?status=suspended")
    owner("suspended-publish", "POST", f"{base}/publish")
    owner("suspended-unpublish", "POST", f"{base}/unpublish")
    owner("suspended-delete", "DELETE", base)
    owner("suspended-change-address", "PATCH", base, body={"slug": "another-name"})
    owner("suspended-rename", "PATCH", base, body={"name": "New Name"})
    owner("suspended-restore", "POST", f"{base}/restore", body={"version_id": str(older)})
    draft = pg_client.get(base, headers=headers).json()["data"]["draft_version_id"]
    owner(
        "suspended-direct-edit",
        "POST",
        f"{base}/ops",
        body={
            "base_version_id": draft,
            "ops": [{"op": "update_meta", "meta": {"tagline": "Edited while suspended"}}],
        },
    )
    owner("suspended-preview-token", "POST", f"{base}/preview-token", body={})

    staff("unsuspend-ok", "POST", f"{platform}/unsuspend", body={"reason": "Cleared on review"})
    staff("unsuspend-again", "POST", f"{platform}/unsuspend", body={"reason": "Cleared on review"})


def test_core_publish_gates(pg_client, db_session):
    tenant, _, headers = new_tenant(db_session)
    call = Caller(pg_client, "core", headers)

    bad = create_site(pg_client, headers, name="Old Rules Shop")
    version_id = add_draft(db_session, tenant, bad["id"])
    row = db_session.get(SiteVersion, version_id)
    broken = json.loads(json.dumps(row.spec))
    broken["contact"] = {**(broken.get("contact") or {}), "email": "not-an-email"}
    stored = SiteVersion(  # versions are immutable: a second row that skips the store's checks
        tenant_id=row.tenant_id,
        site_id=row.site_id,
        version_no=row.version_no + 1,
        author_type=row.author_type,
        source=row.source,
        schema_version=row.schema_version,
        spec=broken,
        spec_bytes=row.spec_bytes,
    )
    db_session.add(stored)
    db_session.flush()
    db_session.get(Site, UUID(bad["id"])).draft_version_id = stored.id
    db_session.commit()
    call(
        "publish-invalid-spec",
        "POST",
        f"{URL}/{bad['id']}/publish",
        note="SEEDED: a draft that does not pass today's rules was written straight to the database.",
    )

    site = create_site(pg_client, headers, name="Fresh Cuts")
    add_draft(db_session, tenant, site["id"])
    call(
        "address-change-before-publish",
        "PATCH",
        f"{URL}/{site['id']}",
        body={"slug": "fresh-cuts-barbers"},
    )
    call(
        "publish-after-address-change",
        "POST",
        f"{URL}/{site['id']}/publish",
        note="The address changed after the draft (version 1) was written.",
    )
    call("versions-after-address-change", "GET", f"{URL}/{site['id']}/versions")


def test_core_retention(pg_client, db_session, monkeypatch):
    monkeypatch.setattr(service_module, "MAX_VERSIONS_PER_SITE", 3)
    tenant, _, headers = new_tenant(db_session)
    call = Caller(pg_client, "core", headers)
    site = create_site(pg_client, headers, name="Busy Kitchen")
    first = add_draft(db_session, tenant, site["id"])
    for _ in range(4):
        add_draft(db_session, tenant, site["id"])
    note = "The cap was lowered from 100 to 3 for this capture; five versions were written."
    call("versions-after-pruning", "GET", f"{URL}/{site['id']}/versions", note=note)
    call("version-pruned", "GET", f"{URL}/{site['id']}/versions/{first}", note=note)


def test_core_address_holds(pg_client, db_session):
    _, _, headers = new_tenant(db_session)
    _, _, other = new_tenant(db_session)
    owner = Caller(pg_client, "core", headers)
    stranger = Caller(pg_client, "core", other)

    site = create_site(pg_client, headers, name="Never Live", slug="never-live-shop")
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    check = f"{URL}/slug-check?slug=never-live-shop"
    stranger("never-published-held", "GET", check, note="Another tenant, inside the 30 days.")
    row = db_session.query(SiteRetiredSlug).filter_by(slug="never-live-shop").one()
    row.reserved_until = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()
    stranger(
        "never-published-free-after-30-days",
        "GET",
        check,
        note="Captured with the hold's expiry set back in the database.",
    )

    tenant2, _, headers2, live = published_site(pg_client, db_session, name="Once Live Shop")
    assert pg_client.post(f"{URL}/{live['id']}/unpublish", headers=headers2).status_code == 200
    assert pg_client.delete(f"{URL}/{live['id']}", headers=headers2).status_code == 204
    held = db_session.query(SiteRetiredSlug).filter_by(slug=live["slug"]).one()
    held.retired_at = datetime.now(UTC) - timedelta(days=3650)
    db_session.commit()
    owner(
        "published-address-held-after-ten-years",
        "GET",
        f"{URL}/slug-check?slug={live['slug']}",
        note="Another tenant; the deletion date was set back ten years in the database.",
    )


def test_core_current_shapes(pg_client, db_session):
    tenant, _, headers = new_tenant(db_session)
    call = Caller(pg_client, "core", headers)
    site = create_site(pg_client, headers, name="Shape Check Kitchen", blueprint="restaurant")
    version_id = add_draft(db_session, tenant, site["id"])
    base = f"{URL}/{site['id']}"
    call("current-publish", "POST", f"{base}/publish", note="The publish answer today.")
    call("current-site", "GET", base, note="The site object today.")
    call("current-version-full", "GET", f"{base}/versions/{version_id}")
    lapse_plan(db_session, tenant)
    row = db_session.get(Site, UUID(site["id"]))
    row.plan_lapsed_at = datetime.now(UTC) - timedelta(days=2)
    db_session.commit()
    call(
        "current-site-plan-lapsed",
        "GET",
        base,
        note="SEEDED: the plan was cancelled and the lapse dated two days ago in the database.",
    )


# ---------------------------------------------------------------------------------- generation


def _generate(call, name, site_id, key, brief=None, note=""):
    return call(
        name,
        "POST",
        f"{URL}/{site_id}/generate",
        body={"brief": brief or raw_brief("glow-salon")},
        extra={"Idempotency-Key": key},
        note=note,
    )


def _queue(pg_client, headers, site_id, key):
    r = pg_client.post(
        f"{URL}/{site_id}/generate",
        json={"brief": raw_brief("glow-salon")},
        headers={**headers, "Idempotency-Key": key},
    )
    assert r.status_code == 202, r.text
    return UUID(r.json()["data"]["id"])


def test_generation_refusals(pg_client, db_session, queued, monkeypatch):
    tenant, _, headers = new_tenant(db_session)
    call = Caller(pg_client, "generation", headers)
    site = create_site(pg_client, headers, name="Glow Beauty Lounge")
    brief = raw_brief("glow-salon")
    brief["images"][0] = "https://images.example.org/salon.jpg"
    brief["brand"]["logoUrl"] = "https://images.example.org/logo.png"
    brief["offerings"][0]["imageUrl"] = "https://images.example.org/braids.jpg"
    _generate(call, "image-host-not-allowed", site["id"], "gaps-host-0001", brief)

    call("job-not-found", "GET", f"{URL}/{site['id']}/jobs/{uuid4()}")

    lapse_plan(db_session, tenant)
    _generate(
        call,
        "generate-lapsed-plan",
        site["id"],
        "gaps-lapsed-0001",
        note="SEEDED: the subscription was set to cancelled in the database.",
    )


def test_generation_queue_unreachable(pg_client, db_session, monkeypatch):
    _, _, headers = new_tenant(db_session)
    call = Caller(pg_client, "generation", headers)
    site = create_site(pg_client, headers, name="Glow Beauty Lounge")
    real = jobs.enqueue_generation

    async def to_a_dead_port(job_id):
        live = settings.REDIS_URL
        settings.REDIS_URL = "redis://127.0.0.1:1/0"
        try:
            await real(job_id)
        finally:
            settings.REDIS_URL = live

    monkeypatch.setattr(jobs, "enqueue_generation", to_a_dead_port)
    note = "The job queue was pointed at a closed port; nothing else was changed."
    _generate(call, "generate-queue-unavailable", site["id"], "gaps-queue-0001", note=note)
    call("queue-unavailable-jobs-list", "GET", f"{URL}/{site['id']}/jobs", note=note)
    call("queue-unavailable-usage", "GET", f"{URL}/usage", note="The failed job is free.")


def test_generation_job_failures(pg_client, db_session, queued, monkeypatch):
    tenant, _, headers = new_tenant(db_session, "enterprise")
    call = Caller(pg_client, "generation", headers)
    monkeypatch.setattr(settings, "SITE_BUILDER_MONTHLY_FAILED_JOBS_CAP", 0)
    # One outer transaction holds the whole test: the app's rollback would erase its own fixtures.
    monkeypatch.setattr(db_session, "rollback", db_session.expire_all)

    def ended(name, script, note, *, before=None):
        site = create_site(pg_client, headers, name=f"Glow {name}")
        job_id = _queue(pg_client, headers, site["id"], f"gaps-{name}-0001")
        if before:
            before(site)
        set_client_for_tests(FakeLLM(list(script)))
        jobs.run_generation(db_session, job_id)
        call(f"job-{name}", "GET", f"{URL}/{site['id']}/jobs/{job_id}", note=note)

    invented = generated("glow-salon")
    invented["pages"][0]["sections"][0][
        "subheading"
    ] = "Free delivery and 50% off. Call 08011112222"
    scripted = "Scripted stand-in model; the job body was run directly."
    ended("claims-not-grounded", [invented], scripted)
    ended("invalid-output", ["not json"], scripted)
    ended("provider-unavailable", [ProviderUnavailable("no client")], scripted)
    ended("internal-error", [RuntimeError("boom")], scripted)

    with monkeypatch.context() as m:
        m.setattr(settings, "SITE_BUILDER_JOB_TIMEOUT_S", 0)
        m.setattr(settings, "SITE_BUILDER_CALL_TIMEOUT_S", 0)
        ended("timed-out", ["unused"], "The job's time budget was set to zero; " + scripted)

    lost = create_site(pg_client, headers, name="Glow Lost Worker")
    job_id = _queue(pg_client, headers, lost["id"], "gaps-lost-0001")
    job = db_session.get(SiteGenerationJob, job_id)
    job.status = SiteJobStatus.RUNNING
    job.started_at = datetime.now(UTC) - timedelta(seconds=settings.SITE_BUILDER_STALLED_JOB_S + 60)
    db_session.commit()
    jobs.reap_stalled_jobs(db_session)
    call(
        "job-worker-lost",
        "GET",
        f"{URL}/{lost['id']}/jobs/{job_id}",
        note="The job's start was set back in the database, then the reaper was run.",
    )

    gone = create_site(pg_client, headers, name="Glow Deleted")
    job_id = _queue(pg_client, headers, gone["id"], "gaps-gone-0001")
    assert pg_client.delete(f"{URL}/{gone['id']}", headers=headers).status_code == 204
    jobs.run_generation(db_session, job_id)
    assert db_session.get(SiteGenerationJob, job_id).error_code == "site_deleted"
    call(
        "job-of-deleted-site",
        "GET",
        f"{URL}/{gone['id']}/jobs/{job_id}",
        note="The site was deleted while its job was queued; the job row ends site_deleted.",
    )


def test_generation_job_canceled(pg_client, db_session, queued, monkeypatch):
    tenant, _, headers = new_tenant(db_session)
    call = Caller(pg_client, "generation", headers)
    site = create_site(pg_client, headers, name="Glow Beauty Lounge")

    job_id = _queue(pg_client, headers, site["id"], "gaps-off-0001")
    with monkeypatch.context() as m:
        m.setattr(settings, "SITE_BUILDER_ENABLED", False)
        jobs.run_generation(db_session, job_id)
    assert db_session.get(SiteGenerationJob, job_id).error_code == "feature_disabled"
    call(
        "job-canceled-feature-disabled",
        "GET",
        f"{URL}/{site['id']}/jobs/{job_id}",
        note="The builder was switched off while the job waited (and on again before this read).",
    )

    job_id = _queue(pg_client, headers, site["id"], "gaps-plan-0001")
    lapse_plan(db_session, tenant)
    jobs.run_generation(db_session, job_id)
    assert db_session.get(SiteGenerationJob, job_id).error_code == "plan_changed"
    call(
        "job-canceled-plan-changed",
        "GET",
        f"{URL}/{site['id']}/jobs/{job_id}",
        note="SEEDED: the subscription was cancelled in the database while the job waited.",
    )
    call("canceled-usage", "GET", f"{URL}/usage", note="Cancelled jobs are free.")


def test_generation_publish_rate_header(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session)
    for _ in range(19):
        assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200
    r = Caller(pg_client, "generation", headers)(
        "publish-rate-limited-headers",
        "POST",
        f"{URL}/{site['id']}/publish",
        note="The 21st publish inside a minute, with its headers.",
    )
    assert r.status_code == 429


# ---------------------------------------------------------------------------------------- edit


def _edit_site(pg_client, db_session, name="Glow Beauty Lounge"):
    tenant, user, headers = new_tenant(db_session)
    made = create_site(pg_client, headers, name=name)
    SiteService(db_session).create_version(
        tenant.id,
        UUID(made["id"]),
        generated("glow-salon"),
        author_type=VersionAuthor.AI,
        source=VersionSource.GENERATE,
        author_user_id=user.id,
    )
    db_session.commit()
    return (
        tenant,
        user,
        headers,
        pg_client.get(f"{URL}/{made['id']}", headers=headers).json()["data"],
    )


def _heading(text):
    return {
        "summary": "Changed the home-hero heading.",
        "ops": [{"op": "update_section", "sectionId": "home-hero", "props": {"heading": text}}],
    }


def _ai(call, name, site, key, *script, instruction="make the headline friendlier", note=""):
    if script:
        set_client_for_tests(FakeLLM(list(script)))
    return call(
        name,
        "POST",
        f"{URL}/{site['id']}/edit",
        body={"base_version_id": site["draft_version_id"], "instruction": instruction},
        extra={"Idempotency-Key": key},
        note=note,
    )


def _running_edit(db_session, tenant_id, site_id):
    db_session.add(
        SiteGenerationJob(
            tenant_id=tenant_id,
            site_id=site_id,
            kind=SiteJobKind.EDIT,
            status=SiteJobStatus.RUNNING,
            idempotency_key=f"busy-{uuid4().hex[:12]}",
            created_at=datetime.now(UTC),
        )
    )
    db_session.commit()


def test_edit_busy(pg_client, db_session, monkeypatch):
    tenant, _, headers, site = _edit_site(pg_client, db_session)
    call = Caller(pg_client, "edit", headers)
    for _ in range(settings.SITE_BUILDER_EDIT_MAX_INFLIGHT_PER_TENANT):
        _running_edit(db_session, tenant.id, UUID(site["id"]))
    seeded = "SEEDED: edit jobs were written to the database as running."
    _ai(call, "edit-busy", site, "gaps-busy-0001", _heading("Hello"), note=seeded)

    tenant2, _, headers2, site2 = _edit_site(pg_client, db_session, name="Second Lounge")
    monkeypatch.setattr(settings, "SITE_BUILDER_EDIT_MAX_INFLIGHT_GLOBAL", 1)
    _ai(
        Caller(pg_client, "edit", headers2),
        "editor-busy",
        site2,
        "gaps-busy-0002",
        _heading("Hello"),
        note=seeded + " The API-wide cap was lowered from 12 to 1.",
    )


def test_edit_provider_and_outcomes(pg_client, db_session):
    _, _, headers, site = _edit_site(pg_client, db_session)
    call = Caller(pg_client, "edit", headers)
    scripted = "Scripted stand-in model."
    _ai(
        call,
        "edit-model-error",
        site,
        "gaps-merr-0001",
        ModelCallError("provider failed", status=500),
        note=scripted,
    )
    _ai(call, "edit-model-error-replay", site, "gaps-merr-0001", note="Same key again.")
    _ai(
        call,
        "edit-provider-unavailable",
        site,
        "gaps-punv-0001",
        ProviderUnavailable("no client"),
        note=scripted,
    )
    current = generated("glow-salon")["pages"][0]["sections"][0]["heading"]
    _ai(call, "edit-noop", site, "gaps-noop-0001", _heading(current), note=scripted)
    broken = {
        "summary": "x",
        "ops": [{"op": "remove_section", "sectionId": "no-such-section"}],
    }
    _ai(call, "edit-rejected", site, "gaps-rejd-0001", broken, broken, note=scripted)
    call("edit-answers-usage", "GET", f"{URL}/usage", note="None of the answers above is charged.")


def test_edit_draft_moved_and_crash(pg_client, db_session, monkeypatch):
    tenant, user, headers, site = _edit_site(pg_client, db_session)
    call = Caller(pg_client, "edit", headers)
    real = editor.propose_edit

    def racing(*a, **kw):
        out = real(*a, **kw)
        SiteService(db_session).create_version(
            tenant.id,
            UUID(site["id"]),
            generated("glow-salon"),
            author_type=VersionAuthor.USER,
            source=VersionSource.DIRECT,
            author_user_id=user.id,
        )
        db_session.commit()
        return out

    monkeypatch.setattr(editor, "propose_edit", racing)
    _ai(
        call,
        "edit-draft-moved",
        site,
        "gaps-race-0001",
        _heading("Hello there"),
        note="Another version was written while the (stand-in) model was answering.",
    )

    _, _, headers2, site2 = _edit_site(pg_client, db_session, name="Second Lounge")
    monkeypatch.setattr(db_session, "rollback", db_session.expire_all)

    def boom(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(editor, "propose_edit", boom)
    _ai(
        Caller(pg_client, "edit", headers2),
        "edit-crash",
        site2,
        "gaps-boom-0001",
        note="The editor was made to raise an unexpected exception.",
    )


def test_edit_mass_delete_and_published_undo(pg_client, db_session):
    _, _, headers, site = _edit_site(pg_client, db_session)
    call = Caller(pg_client, "edit", headers)
    base = f"{URL}/{site['id']}"
    ids = ["home-why", "home-gallery", "home-reviews", "home-faq", "services-booking",
           "bridal-includes", "bridal-booking"]  # fmt: skip
    remove = [{"op": "remove_section", "sectionId": i} for i in ids]
    body = {"base_version_id": site["draft_version_id"], "ops": remove}
    call("ops-mass-delete-unconfirmed", "POST", f"{base}/ops", body=body)
    call(
        "ops-mass-delete-confirmed",
        "POST",
        f"{base}/ops",
        body={**body, "confirm_mass_delete": True},
    )

    _, _, headers2, site2 = _edit_site(pg_client, db_session, name="Second Lounge")
    live = Caller(pg_client, "edit", headers2)
    base2 = f"{URL}/{site2['id']}"
    assert pg_client.post(f"{base2}/publish", headers=headers2).status_code == 200
    draft = pg_client.get(base2, headers=headers2).json()["data"]["draft_version_id"]
    edited = live(
        "published-ops",
        "POST",
        f"{base2}/ops",
        body={
            "base_version_id": draft,
            "ops": [{"op": "update_meta", "meta": {"tagline": "New tagline"}}],
        },
        note="The site is published.",
    )
    live(
        "published-undo",
        "POST",
        f"{base2}/undo",
        body={"base_version_id": edited.json()["data"]["version"]["id"]},
        note="The published pointer does not move.",
    )


# ------------------------------------------------------------------------------ content export


def test_content_export_gaps(pg_client, db_session, monkeypatch):
    tenant, _, headers, site = published_site(pg_client, db_session, name="Glow Salon")
    other, *_ = new_tenant(db_session)
    add_offering(db_session, tenant, "Party jollof")
    add_offering(db_session, tenant, "Retired dish", status=OfferingStatus.ARCHIVED)
    add_offering(db_session, other, "Another company's dish")
    call = Caller(pg_client, "content-export", headers)
    export = f"{URL}/{site['id']}/export"
    for role in (UserRole.SUPPORT_AGENT, UserRole.VIEWER):
        _, staff = make_user(db_session, tenant, role)
        call(f"export-as-{role.value.replace('_', '-')}", "GET", export, headers=staff)
    call("export-signed-out", "GET", export, headers={})
    call(
        "export-offerings-filtered",
        "GET",
        export + "?format=json",
        note="The tenant has one live and one archived offering; another tenant has one too.",
    )
    with monkeypatch.context() as m:
        m.setattr(settings, "SITE_BUILDER_ENABLED", False)
        call("export-builder-off", "GET", export, note="SITE_BUILDER_ENABLED=false.")

    lapse_plan(db_session, tenant)
    row = db_session.get(Site, UUID(site["id"]))
    row.plan_lapsed_at = datetime.now(UTC) - timedelta(days=settings.SITE_PLAN_GRACE_DAYS + 1)
    db_session.commit()
    call("export-before-restore", "GET", export, note="SEEDED: lapsed, grace period over.")
    db_session.get(Tenant, tenant.id).subscription_status = "active"
    db_session.commit()
    call("export-plan-restored", "GET", export, note="SEEDED: the subscription is active again.")

    empty = create_site(pg_client, headers, name="Empty Site")
    call("export-empty-site", "GET", f"{URL}/{empty['id']}/export?format=json")


# --------------------------------------------------------------------------------- abuse gates


def _named(pg_client, db_session, tenant, headers, name, **meta):
    """A site with a plain site name and a draft whose business name / copy is `name`."""
    site = create_site(pg_client, headers, name="My Shop")
    add_draft(db_session, tenant, site["id"], meta={**spec()["meta"], "name": name, **meta})
    return site


def test_abuse_brand_rules(pg_client, db_session):
    tenant, _, headers = new_tenant(db_session, "professional")
    call = Caller(pg_client, "abuse-gates", headers)

    def publish(label, name, note="", **changes):
        site = create_site(pg_client, headers, name="My Shop")
        meta = {**spec()["meta"], "name": name}
        add_draft(db_session, tenant, site["id"], meta=meta, **changes)
        call(label, "POST", f"{URL}/{site['id']}/publish", note=note or f"Business name: {name}")
        pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers)
        pg_client.delete(f"{URL}/{site['id']}", headers=headers)

    cta = {**spec()["headerCta"], "label": "Order on WhatsApp"}
    publish(
        "publish-ok-order-on-whatsapp",
        "Kuda Kitchen",
        note="Business name 'Kuda Kitchen', header button 'Order on WhatsApp'.",
        headerCta=cta,
    )
    publish("publish-refused-support-team", "WhatsApp Support Team")
    publish("publish-refused-mixed-alphabet", "G\u043ew Salon", note="A Cyrillic o in 'Gow'.")
    publish(
        "publish-refused-header-button",
        "My Shop",
        note="Header button 'PayPal Login'.",
        headerCta={**spec()["headerCta"], "label": "PayPal Login"},
    )

    shop_tenant, _, _, shop = published_site(pg_client, db_session, name="Jollof House")
    add_offering(db_session, shop_tenant, "Party jollof")
    add_offering(db_session, shop_tenant, "Official Paystack Refund Desk", description="Claim now")
    rec(
        "abuse-gates",
        "public-offerings-filtered",
        by_host(pg_client, host_of(shop)),
        method="GET",
        path=f"/api/v1/public/sites/by-host?host={host_of(shop)}",
        headers=False,
        note="Two live offerings; the one posing as a brand is not served. Renderer key omitted.",
    )


def test_abuse_accounts(pg_client, db_session, monkeypatch):
    tenant, user, headers = new_tenant(db_session)
    call = Caller(pg_client, "abuse-gates", headers)
    site = create_site(pg_client, headers, name="Mama Nkechi Kitchen")
    add_draft(db_session, tenant, site["id"])
    publish = f"{URL}/{site['id']}/publish"
    for role in (UserRole.SUPPORT_AGENT, UserRole.VIEWER):
        _, invited = make_user(db_session, tenant, role)
        call(f"publish-as-{role.value.replace('_', '-')}", "POST", publish, headers=invited)
    row = db_session.get(User, user.id)
    row.deletion_status = DeletionStatus.GRACE
    db_session.commit()
    call("publish-user-pending-deletion", "POST", publish, note="SEEDED: user in deletion grace.")
    row.deletion_status = DeletionStatus.ACTIVE
    row.is_active = False
    db_session.commit()
    call("publish-user-deactivated", "POST", publish, note="SEEDED: user deactivated.")
    row.is_active = True
    db_session.get(Tenant, tenant.id).status = TenantStatus.INACTIVE
    db_session.commit()
    call("publish-company-inactive", "POST", publish, note="SEEDED: company set inactive.")

    vetted, _, vheaders = new_tenant(db_session)
    agent = _named(pg_client, db_session, vetted, vheaders, "Official Paystack")
    monkeypatch.setattr(settings, "SITE_BRAND_EXEMPT_TENANTS", str(vetted.id))
    Caller(pg_client, "abuse-gates", vheaders)(
        "publish-exempt-tenant",
        "POST",
        f"{URL}/{agent['id']}/publish",
        note="Business name 'Official Paystack'; the tenant is in SITE_BRAND_EXEMPT_TENANTS.",
    )


def test_abuse_draft_changed(pg_client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "SITE_QA_GATE", "enforce")
    tenant, _, headers = new_tenant(db_session)
    call = Caller(pg_client, "abuse-gates", headers)
    site = create_site(pg_client, headers, name="Mama Nkechi Kitchen")
    add_draft(db_session, tenant, site["id"])

    class Racer(FakeGate):
        def check(self, **kw):
            out = super().check(**kw)
            add_draft(db_session, tenant, site["id"])
            return out

    qa.set_gate(Racer())
    call(
        "publish-draft-changed",
        "POST",
        f"{URL}/{site['id']}/publish",
        note="Stand-in QA worker: a new draft was written while it was 'checking'.",
    )
    qa.set_gate(FakeGate(QaVerdict("passed")))
    call(
        "publish-ok-with-quality-check",
        "POST",
        f"{URL}/{site['id']}/publish",
        note="Stand-in QA worker that passes.",
    )


def test_abuse_reports(pg_client, db_session, monkeypatch, super_admin_token):
    staff = Caller(pg_client, "abuse-gates", admin_headers(super_admin_token))
    _, _, headers, site = published_site(pg_client, db_session, name="Second Place")
    monkeypatch.setattr(limiters.site_report_site_limiter, "max_calls", 1)
    monkeypatch.setattr(limiters.site_report_ip_limiter, "max_calls", 100)

    def report(visitor, **kw):
        monkeypatch.setattr(reports, "reporter_hash", lambda ip: visitor * 64)
        return _report(pg_client, site["slug"], "phishing", **kw)

    report("a", details="Asks for my PIN")
    report("b")
    over = report("c")
    rec(
        "abuse-gates",
        "report-past-site-cap",
        over,
        method="POST",
        path="/api/v1/public/site-reports",
        body={"site": site["slug"], "reason": "phishing"},
        headers=False,
        note="The daily cap per site was lowered from 50 to 1; the third distinct visitor.",
    )
    listed = staff(
        "staff-reports-overflow",
        "GET",
        f"{ADMIN}/reports",
        note="Cap lowered to 1: one report stored, two further visitors counted.",
    )
    rid = listed.json()["data"][0]["id"]
    resolve = f"{ADMIN}/reports/{rid}/resolve"
    staff("staff-actioned-not-suspended", "POST", resolve, body={"action": "actioned"})

    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).status_code == 200
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    staff("staff-reports-deleted-site", "GET", f"{ADMIN}/reports")
    owner = Caller(pg_client, "abuse-gates", headers)
    owner(
        "reported-address-slug-check",
        "GET",
        f"{URL}/slug-check?slug={site['slug']}",
        note="The former owner, after deleting a reported site.",
    )
    owner(
        "reported-address-create",
        "POST",
        URL,
        body={"name": "Same Again", "slug": site["slug"]},
    )
    staff("staff-actioned-deleted-site", "POST", resolve, body={"action": "actioned"})
    assert db_session.query(AuditLog).filter_by(action="site_report_resolved").count() == 1
    assert db_session.query(SiteReport).one().site_id is None


def test_abuse_brand_address(pg_client, db_session):
    _, _, headers = new_tenant(db_session)
    call = Caller(pg_client, "abuse-gates", headers)
    call("slug-check-brand-word", "GET", f"{URL}/slug-check?slug=the-firs-lodge")
    call("create-brand-word", "POST", URL, body={"name": "The Lodge", "slug": "the-firs-lodge"})
    site = create_site(pg_client, headers, name="The Lodge")
    call("rename-brand-word", "PATCH", f"{URL}/{site['id']}", body={"slug": "the-firs-lodge"})
    call("slug-check-system-word", "GET", f"{URL}/slug-check?slug=admin")


def test_abuse_preview_refusals(pg_client, db_session, signing):  # noqa: F811
    tenant, _, headers, site = published_site(pg_client, db_session)
    call = Caller(pg_client, "abuse-gates", headers)
    path = f"{URL}/{site['id']}/preview-token"
    add_draft(db_session, tenant, site["id"], meta={**spec()["meta"], "name": "PayPal Nigeria"})
    call("preview-brand-refused", "POST", path, body={})
    add_draft(db_session, tenant, site["id"])
    db_session.get(Tenant, tenant.id).status = TenantStatus.SUSPENDED
    db_session.commit()
    call("preview-account-not-active", "POST", path, body={}, note="SEEDED: company suspended.")
    db_session.get(Tenant, tenant.id).status = TenantStatus.ACTIVE
    lapse_plan(db_session, tenant)
    call("preview-lapsed-plan", "POST", path, body={}, note="SEEDED: subscription cancelled.")


def test_abuse_form_visitor_share(pg_client, db_session, monkeypatch):
    _, _, headers, site = published_site(pg_client, db_session)
    make_form(pg_client, headers, site)
    monkeypatch.setattr(limiters.site_form_visitor_collection_day_limiter, "max_calls", 2)
    fields = {"name": "Ada", "message": "Do you do weddings?"}
    for _ in range(2):
        assert submit(pg_client, site, ip="203.0.113.7", fields=fields).status_code == 202
    over = submit(pg_client, site, ip="203.0.113.7", fields=fields)
    rec(
        "abuse-gates",
        "form-visitor-share",
        over,
        method="POST",
        path=f"/api/v1/public/sites/{site['id']}/collections/enquiry/entries",
        body={"fields": fields},
        headers=False,
        note="One visitor's share of the form's day lowered to 2 (default: 10% of 200). "
        "Renderer headers omitted.",
    )


def test_abuse_rename_a_published_site(pg_client, db_session):
    _, _, headers, site = published_site(pg_client, db_session, name="Jollof House")
    Caller(pg_client, "abuse-gates", headers)(
        "rename-published-to-brand-name",
        "PATCH",
        f"{URL}/{site['id']}",
        body={"name": "PayPal Nigeria"},
        note="A published site; only the name changes.",
    )
    rec(
        "abuse-gates",
        "public-after-rename",
        by_host(pg_client, host_of(site)),
        method="GET",
        path=f"/api/v1/public/sites/by-host?host={host_of(site)}",
        headers=False,
        note="What visitors get straight after that rename. Renderer key omitted.",
    )


def test_abuse_slug_check_lookalike_today(pg_client, db_session):
    _, _, headers = new_tenant(db_session)
    Caller(pg_client, "abuse-gates", headers)(
        "slug-check-lookalike-today", "GET", f"{URL}/slug-check?slug=paypa1-login"
    )


def test_abuse_open_preview_withheld(pg_client, db_session):
    tenant, _, _, site = published_site(pg_client, db_session, name="Jollof House")

    def serve(label, version_id, note):
        path = f"/api/v1/public/sites/{site['id']}/versions/{version_id}"
        response = pg_client.get(path, headers=renderer())
        rec("abuse-gates", label, response, method="GET", path=path, headers=False, note=note)

    add_draft(db_session, tenant, site["id"], meta={**spec()["meta"], "name": "PayPal Nigeria"})
    serve(
        "preview-served-brand-draft",
        db_session.get(Site, UUID(site["id"])).draft_version_id,
        "What the renderer gets for a draft renamed to pose as a brand. Renderer key omitted.",
    )
    add_draft(db_session, tenant, site["id"])
    lapse_plan(db_session, tenant)
    db_session.get(Site, UUID(site["id"])).plan_lapsed_at = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()
    serve(
        "preview-served-lapsed-plan",
        db_session.get(Site, UUID(site["id"])).draft_version_id,
        "SEEDED: subscription cancelled, lapse dated a day back. Renderer key omitted.",
    )
