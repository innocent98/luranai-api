"""Chat-built versions: save (stale check, scan), restore, publish pinning, public payload, immutability."""

import copy
import json
from pathlib import Path

import pytest
from sqlalchemy.exc import DBAPIError

from app.core.config import settings
from app.db.models.site import (
    Site,
    SiteStatus,
    SiteVersion,
    SiteVersionImmutable,
    VersionAuthor,
    VersionSource,
)
from app.db.models.site_chat import ChatRole, SiteMessage, SiteThread
from app.services.entitlements import get_entitlements
from app.site_builder import public
from app.site_builder.bundle.model import Bundle
from app.site_builder.errors import SiteChanged, SiteError
from app.site_builder.service import SiteService
from tests.entitlements.helpers import make_tenant
from tests.site_builder.bundle_helpers import bundle, page, section
from tests.site_builder.renderer_stub import FakeRenderer

CORPUS = Path(__file__).parent / "bundle_corpus" / "valid"


def _site(db):
    tenant = make_tenant(db, "professional")
    svc = SiteService(db)
    site = svc.create(tenant.id, None, get_entitlements(tenant, db), name="Shop")
    return tenant, svc, site


def _save(svc, tenant, site, doc=None, base="head", **kw):
    if base == "head":
        db_site = svc.get(tenant.id, site.id)
        base = db_site.draft_version_id
    kw.setdefault("author_type", VersionAuthor.AI)
    kw.setdefault("source", VersionSource.EDIT)
    return svc.save_bundle_version(
        tenant.id, site.id, doc if doc is not None else bundle(), base_version_id=base, **kw
    )


@pytest.fixture
def bundle_site(db_session):
    """A site whose draft head is a stored bundle (a new site has no version yet)."""
    tenant, svc, site = _site(db_session)
    first = _save(svc, tenant, site, base=svc.get(tenant.id, site.id).draft_version_id)
    return tenant, svc, svc.get(tenant.id, site.id), first


# --- save -----------------------------------------------------------------------------------------


def test_a_saved_bundle_becomes_the_draft_head_and_round_trips(bundle_site):
    tenant, svc, site, first = bundle_site
    assert site.draft_version_id == first.id
    assert first.spec is None and first.bundle == Bundle.model_validate(bundle()).model_dump(
        mode="json"
    )
    assert first.parts_hash is None and first.schema_version == 1 and first.spec_bytes > 0
    assert first.author_type == VersionAuthor.AI


def test_a_new_version_records_its_base_and_parent(bundle_site):
    tenant, svc, site, first = bundle_site
    # `message_id` has a foreign key to the chat messages (migration sb27), so it names a real one
    thread = SiteThread(tenant_id=tenant.id, site_id=site.id, title="Chat")
    svc.db.add(thread)
    svc.db.flush()
    message = SiteMessage(
        thread_id=thread.id, tenant_id=tenant.id, role=ChatRole.USER, text="make it darker"
    )
    svc.db.add(message)
    svc.db.flush()
    second = _save(
        svc, tenant, site, bundle(css="a{}"), base=first.id, note="darker", message_id=message.id
    )
    assert second.version_no == first.version_no + 1
    assert second.base_version_id == first.id and second.parent_version_id == first.id
    assert second.note == "darker" and second.message_id is not None
    assert svc.get(tenant.id, site.id).draft_version_id == second.id


def test_a_stale_base_is_refused_with_site_changed_and_nothing_is_stored(bundle_site):
    tenant, svc, site, first = bundle_site
    second = _save(svc, tenant, site, bundle(css="a{}"), base=first.id)
    count = svc.db.query(SiteVersion).filter_by(site_id=site.id).count()
    with pytest.raises(SiteChanged) as err:
        _save(svc, tenant, site, bundle(css="b{}"), base=first.id)  # two tabs, same base
    assert err.value.status_code == 409 and err.value.code == "site_changed"
    assert err.value.body()["current_version_id"] == str(second.id)
    assert svc.db.query(SiteVersion).filter_by(site_id=site.id).count() == count
    assert svc.get(tenant.id, site.id).draft_version_id == second.id


def test_the_first_version_needs_no_base_but_a_missing_base_on_a_site_with_a_head_is_stale(
    db_session,
):
    tenant, svc, site = _site(db_session)
    assert svc.get(tenant.id, site.id).draft_version_id is None  # a new site has no head yet
    first = _save(svc, tenant, site, base=None)
    with pytest.raises(SiteChanged) as err:
        _save(svc, tenant, site, base=None)  # a head exists now, so None is stale
    assert err.value.body()["current_version_id"] == str(first.id)
    _save(svc, tenant, site, base=first.id)


def test_an_unsafe_bundle_is_refused_with_its_findings_and_never_stored(bundle_site):
    tenant, svc, site, first = bundle_site
    hostile = bundle(
        pages=[page("/", [section("hero", '<img data-slot="a" alt="x" onerror=alert(1)>')])]
    )
    count = svc.db.query(SiteVersion).filter_by(site_id=site.id).count()
    with pytest.raises(SiteError) as err:
        _save(svc, tenant, site, hostile, base=first.id)
    assert err.value.status_code == 422 and err.value.code == "unsafe_bundle"
    assert err.value.extra["findings"][0]["rule"] == "event-handler-attr"
    assert svc.db.query(SiteVersion).filter_by(site_id=site.id).count() == count


def test_a_script_that_would_make_the_scan_slow_is_refused_fast_and_never_stored(bundle_site):
    import time

    tenant, svc, site, first = bundle_site
    count = svc.db.query(SiteVersion).filter_by(site_id=site.id).count()
    started = time.perf_counter()
    with pytest.raises(SiteError) as err:
        _save(svc, tenant, site, bundle(js="/[" * 20000), base=first.id)
    assert time.perf_counter() - started < 5.0
    assert err.value.code == "unsafe_bundle"
    assert [f["rule"] for f in err.value.extra["findings"]] == ["scan-budget"]
    assert svc.db.query(SiteVersion).filter_by(site_id=site.id).count() == count


def test_the_scan_runs_before_the_site_row_is_locked(bundle_site, monkeypatch):
    """The scan may take seconds: it must not hold `FOR UPDATE` on the site while it runs."""
    from sqlalchemy import event

    from app.site_builder import service as service_module

    tenant, svc, site, first = bundle_site
    locked_during_scan: list[bool] = []
    locks = {"held": False}

    def watch(conn, cursor, statement, *args):
        if "FOR UPDATE" in statement.upper():
            locks["held"] = True

    real_scan = service_module.scan_bundle

    def scan(doc, **kw):
        locked_during_scan.append(locks["held"])
        return real_scan(doc, **kw)

    engine = svc.db.get_bind()
    event.listen(engine, "before_cursor_execute", watch)
    monkeypatch.setattr(service_module, "scan_bundle", scan)
    try:
        _save(svc, tenant, site, bundle(), base=first.id)
    finally:
        event.remove(engine, "before_cursor_execute", watch)
    assert locked_during_scan == [False]


def test_a_contract_violation_is_refused_as_invalid_bundle(bundle_site):
    tenant, svc, site, first = bundle_site
    with pytest.raises(SiteError) as err:
        _save(svc, tenant, site, bundle(pages=[page("/about")]), base=first.id)
    assert err.value.code == "invalid_bundle"
    assert err.value.extra["errors"] == [{"code": "first_page_not_home", "path": "pages.0.path"}]


def test_a_bundle_built_without_validation_is_still_scanned(bundle_site):
    from tests.site_builder.bundle_helpers import unchecked

    tenant, svc, site, first = bundle_site
    sneaky = unchecked(bundle(pages=[page("/", [section("hero", "<script>alert(1)</script>")])]))
    with pytest.raises(SiteError) as err:
        _save(svc, tenant, site, sneaky, base=first.id)
    assert (
        err.value.code == "invalid_bundle"
    )  # the contract refuses a <script> before the scan runs


def test_other_tenants_cannot_save_to_the_site(bundle_site, db_session):
    tenant, svc, site, first = bundle_site
    other = make_tenant(db_session, "professional")
    with pytest.raises(SiteError) as err:
        svc.save_bundle_version(
            other.id,
            site.id,
            bundle(),
            author_type=VersionAuthor.AI,
            source=VersionSource.EDIT,
            base_version_id=first.id,
        )
    assert err.value.status_code == 404


# --- restore --------------------------------------------------------------------------------------


def test_restore_makes_a_new_head_copying_the_old_bundle(bundle_site):
    tenant, svc, site, first = bundle_site
    second = _save(svc, tenant, site, bundle(css="a{color:red}"), base=first.id)
    restored = svc.restore(tenant.id, site.id, first.id, None)
    assert restored.id not in (first.id, second.id)
    assert restored.bundle == first.bundle and restored.source == VersionSource.RESTORE
    assert restored.version_no == second.version_no + 1 and restored.base_version_id == second.id
    assert svc.get(tenant.id, site.id).draft_version_id == restored.id
    assert svc.db.get(SiteVersion, second.id).bundle["css"] == "a{color:red}"  # history untouched


def test_restoring_the_current_head_is_refused(bundle_site):
    tenant, svc, site, first = bundle_site
    with pytest.raises(SiteError) as err:
        svc.restore(tenant.id, site.id, first.id, None)
    assert err.value.code == "already_current"


def test_a_stored_bundle_that_fails_todays_scan_is_not_restorable(bundle_site):
    tenant, svc, site, first = bundle_site
    looser = copy.deepcopy(first.bundle)
    looser["pages"][0]["sections"][0]["html"] = '<img data-slot="a" alt="x" onerror=alert(1)>'
    old = SiteVersion(
        site_id=site.id,
        tenant_id=tenant.id,
        version_no=50,
        spec=None,
        bundle=looser,
        schema_version=1,
        spec_bytes=10,
        author_type=VersionAuthor.AI,
        source=VersionSource.EDIT,
    )
    svc.db.add(old)
    svc.db.flush()
    _save(svc, tenant, site, bundle(css="a{}"), base=first.id)
    with pytest.raises(SiteError) as err:
        svc.restore(tenant.id, site.id, old.id, None)
    assert err.value.status_code == 422 and err.value.code == "version_not_restorable"
    assert err.value.extra["findings"][0]["rule"] == "event-handler-attr"


def test_history_stays_linear_after_restore(bundle_site):
    tenant, svc, site, first = bundle_site
    second = _save(svc, tenant, site, bundle(css="a{}"), base=first.id)
    restored = svc.restore(tenant.id, site.id, first.id, None)
    versions, _ = svc.list_versions(tenant.id, site.id)
    assert [v.version_no for v in versions][:3] == [
        restored.version_no,
        second.version_no,
        first.version_no,
    ]
    assert restored.parent_version_id == second.id


# --- publish --------------------------------------------------------------------------------------


@pytest.fixture
def ents(bundle_site):
    tenant, svc, site, first = bundle_site
    return get_entitlements(tenant, svc.db)


def test_publish_pins_the_runtime_and_the_pin_survives_a_settings_change(
    bundle_site, ents, monkeypatch
):
    tenant, svc, site, first = bundle_site
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "abc123def456")
    published = svc.publish(tenant.id, site.id, ents)
    live = svc.db.get(SiteVersion, published.published_version_id)
    assert live.parts_hash == "abc123def456" and live.bundle == first.bundle
    assert (
        live.id != first.id
        and live.author_type == VersionAuthor.SYSTEM
        and live.note == "Published"
    )
    assert live.parent_version_id == first.id and live.base_version_id == first.id
    assert published.draft_version_id == live.id and published.status == SiteStatus.PUBLISHED
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "ffffff000000")
    assert svc.db.get(SiteVersion, published.published_version_id).parts_hash == "abc123def456"
    body = public.build(svc.db, svc.get(tenant.id, site.id), "shop.example.test")
    assert body["partsHash"] == "abc123def456"  # the setting changed; the published site did not


def test_publishing_the_same_version_again_is_a_no_op(bundle_site, ents, monkeypatch):
    tenant, svc, site, first = bundle_site
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "abc123def456")
    once = svc.publish(tenant.id, site.id, ents).published_version_id
    again = svc.publish(tenant.id, site.id, ents).published_version_id
    assert once == again
    assert (
        svc.db.query(SiteVersion).filter_by(site_id=site.id).count() == 2
    )  # the saved bundle and its published copy


def test_republishing_after_a_runtime_bump_repins(bundle_site, ents, monkeypatch):
    tenant, svc, site, first = bundle_site
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "abc123def456")
    old = svc.publish(tenant.id, site.id, ents).published_version_id
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "ffffff000000")
    new = svc.publish(tenant.id, site.id, ents).published_version_id
    assert new != old
    assert svc.db.get(SiteVersion, new).parts_hash == "ffffff000000"
    assert svc.db.get(SiteVersion, old).parts_hash == "abc123def456"


@pytest.mark.parametrize("environment", ["production", "staging", "prod"])
@pytest.mark.parametrize("value", ["", "   ", "../etc", "ab", "x" * 65, "has space"])
def test_publish_is_refused_outside_dev_without_a_valid_runtime_pin(
    bundle_site, ents, monkeypatch, environment, value
):
    tenant, svc, site, first = bundle_site
    monkeypatch.setattr(settings, "ENVIRONMENT", environment)
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", value)
    with pytest.raises(SiteError) as err:
        svc.publish(tenant.id, site.id, ents)
    assert err.value.status_code == 503 and err.value.code == "parts_runtime_unavailable"
    assert svc.get(tenant.id, site.id).status != SiteStatus.PUBLISHED


@pytest.fixture
def renderer(monkeypatch):
    """A renderer that serves its manifest, and a production-shaped config that points at it with NO
    hand-set SITE_PARTS_HASH."""
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "")
    monkeypatch.setattr(settings, "SITE_RENDERER_PARTS_MANIFEST_URL", "")
    with FakeRenderer() as fake:
        monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_URL", f"{fake.base}/api/revalidate")
        yield fake


def test_publish_pins_the_runtime_the_renderer_serves_with_no_setting(bundle_site, ents, renderer):
    tenant, svc, site, first = bundle_site
    renderer.serve("74966c6664c9", "964b9d424c38")
    published = svc.publish(tenant.id, site.id, ents)
    live = svc.db.get(SiteVersion, published.published_version_id)
    assert live.parts_hash == "74966c6664c9"
    body = public.build(svc.db, svc.get(tenant.id, site.id), "shop.example.test")
    assert body["partsHash"] == "74966c6664c9"


def test_a_renderer_deploy_does_not_move_a_published_site_and_a_republish_repins(
    bundle_site, ents, renderer
):
    from app.site_builder import parts_runtime

    tenant, svc, site, first = bundle_site
    renderer.serve("74966c6664c9")
    old = svc.publish(tenant.id, site.id, ents).published_version_id
    renderer.serve("0123456789ab", "74966c6664c9")  # a new renderer image, cache expired
    parts_runtime.reset_cache()
    live = public.build(svc.db, svc.get(tenant.id, site.id), "shop.example.test")
    assert svc.db.get(SiteVersion, old).parts_hash == "74966c6664c9"
    assert (
        live["partsHash"] == "74966c6664c9"
    )  # the live site still loads the runtime it was pinned to
    new = svc.publish(tenant.id, site.id, ents).published_version_id
    assert new != old and svc.db.get(SiteVersion, new).parts_hash == "0123456789ab"
    assert svc.db.get(SiteVersion, old).parts_hash == "74966c6664c9"


def test_an_explicit_setting_still_wins_over_the_renderer(bundle_site, ents, renderer, monkeypatch):
    tenant, svc, site, first = bundle_site
    renderer.serve("74966c6664c9")
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "abc123def456")
    live = svc.publish(tenant.id, site.id, ents).published_version_id
    assert svc.db.get(SiteVersion, live).parts_hash == "abc123def456"
    assert renderer.calls == []


@pytest.mark.parametrize(
    "answer",
    [
        (404, b"Not found", {}),
        (500, b"{}", {}),
        (200, b"<html>landing</html>", {}),
        (200, b'{"current": "NOT-A-HASH", "hashes": ["NOT-A-HASH"]}', {}),
    ],
    ids=["not-found", "server-error", "not-json", "malformed-hash"],
)
def test_production_fails_closed_when_the_renderer_gives_no_usable_runtime(
    bundle_site, ents, renderer, answer
):
    tenant, svc, site, first = bundle_site
    renderer.answer = answer
    with pytest.raises(SiteError) as err:
        svc.publish(tenant.id, site.id, ents)
    assert err.value.status_code == 503 and err.value.code == "parts_runtime_unavailable"
    assert svc.get(tenant.id, site.id).status != SiteStatus.PUBLISHED
    assert svc.db.query(SiteVersion).filter_by(site_id=site.id).count() == 1  # nothing was written


def test_production_fails_closed_when_the_renderer_is_unreachable(bundle_site, ents, monkeypatch):
    tenant, svc, site, first = bundle_site
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "")
    monkeypatch.setattr(settings, "SITE_RENDERER_PARTS_MANIFEST_URL", "")
    with FakeRenderer() as fake:
        dead = fake.base
    monkeypatch.setattr(settings, "SITE_RENDERER_REVALIDATE_URL", f"{dead}/api/revalidate")
    with pytest.raises(SiteError) as err:
        svc.publish(tenant.id, site.id, ents)
    assert err.value.status_code == 503 and err.value.code == "parts_runtime_unavailable"


def test_the_runtime_is_asked_for_before_the_row_is_locked(bundle_site, ents, renderer):
    """The renderer call can take seconds when it is unwell: it is made by the precheck, not under the
    site row lock."""
    tenant, svc, site, first = bundle_site
    renderer.serve("74966c6664c9")
    precheck = svc._precheck_bundle_publish(tenant.id, site.id)
    assert precheck.pin == "74966c6664c9" and precheck.pin_error is None
    renderer.answer = (500, b"{}", {})
    from app.site_builder import parts_runtime

    parts_runtime.reset_cache()
    bad = svc._precheck_bundle_publish(tenant.id, site.id)
    assert bad.pin is None and bad.pin_error.code == "parts_runtime_unavailable"


def test_in_test_and_dev_an_empty_setting_publishes_without_a_pin(bundle_site, ents, monkeypatch):
    tenant, svc, site, first = bundle_site
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "")
    live = svc.publish(tenant.id, site.id, ents).published_version_id
    assert live == first.id and svc.db.get(SiteVersion, live).parts_hash is None
    assert (
        public.build(svc.db, svc.get(tenant.id, site.id), "shop.example.test")["partsHash"] is None
    )


def test_a_draft_that_no_longer_passes_the_scan_is_not_published(bundle_site, ents, monkeypatch):
    tenant, svc, site, first = bundle_site
    looser = copy.deepcopy(first.bundle)
    looser["js"] = "eval('x')"
    old = SiteVersion(
        site_id=site.id,
        tenant_id=tenant.id,
        version_no=50,
        spec=None,
        bundle=looser,
        schema_version=1,
        spec_bytes=10,
        author_type=VersionAuthor.AI,
        source=VersionSource.EDIT,
    )
    svc.db.add(old)
    svc.db.flush()
    site.draft_version_id = old.id
    svc.db.flush()
    with pytest.raises(SiteError) as err:
        svc.publish(tenant.id, site.id, ents)
    assert err.value.code == "unsafe_bundle"
    assert svc.get(tenant.id, site.id).status != SiteStatus.PUBLISHED


# --- the public payload ---------------------------------------------------------------------------


def test_the_public_payload_carries_the_bundle_and_no_spec(bundle_site, ents, monkeypatch):
    tenant, svc, site, first = bundle_site
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "abc123def456")
    svc.publish(tenant.id, site.id, ents)
    body = public.build(svc.db, svc.get(tenant.id, site.id), "shop.example.test")
    assert body["state"] == "published" and body["spec"] is None
    assert body["bundle"] == first.bundle and body["partsHash"] == "abc123def456"
    assert body["schemaVersion"] == 1 and body["bound"]["offerings"] == []
    json.dumps(body)  # serialisable


def test_a_draft_preview_serves_the_runtime_the_image_ships_today(bundle_site, monkeypatch):
    tenant, svc, site, first = bundle_site
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "ffffff000000")
    body = public.build(svc.db, svc.get(tenant.id, site.id), "shop.example.test", version=first)
    assert body["state"] == "draft" and body["bundle"] == first.bundle
    assert body["partsHash"] == "ffffff000000"


def test_the_etag_changes_when_the_bundle_does(bundle_site, monkeypatch):
    tenant, svc, site, first = bundle_site
    a = public.build(svc.db, svc.get(tenant.id, site.id), "shop.example.test", version=first)
    second = _save(svc, tenant, site, bundle(css="a{}"), base=first.id)
    b = public.build(svc.db, svc.get(tenant.id, site.id), "shop.example.test", version=second)
    assert a["etag"] != b["etag"]


def test_a_spec_site_still_serves_its_spec_and_a_null_bundle(db_session):
    from tests.site_builder.conftest import spec

    tenant, svc, site = _site(db_session)
    version = svc.create_version(
        tenant.id, site.id, spec(), author_type=VersionAuthor.AI, source=VersionSource.GENERATE
    )
    body = public.build(
        db_session, svc.get(tenant.id, site.id), "shop.example.test", version=version
    )
    assert body["spec"] is not None
    assert body["bundle"] is None and body["partsHash"] is None


# --- immutability ---------------------------------------------------------------------------------


def test_a_stored_bundle_cannot_be_changed_through_the_orm(bundle_site):
    tenant, svc, site, first = bundle_site
    first.bundle = {"x": 1}
    with pytest.raises(SiteVersionImmutable):
        svc.db.flush()
    svc.db.rollback()


def test_a_version_holds_exactly_one_of_spec_and_bundle(bundle_site):
    tenant, svc, site, first = bundle_site
    both = SiteVersion(
        site_id=site.id,
        tenant_id=tenant.id,
        version_no=60,
        spec={"a": 1},
        bundle=first.bundle,
        schema_version=1,
        spec_bytes=1,
        author_type=VersionAuthor.AI,
        source=VersionSource.EDIT,
    )
    neither = SiteVersion(
        site_id=site.id,
        tenant_id=tenant.id,
        version_no=61,
        spec=None,
        bundle=None,
        schema_version=1,
        spec_bytes=1,
        author_type=VersionAuthor.AI,
        source=VersionSource.EDIT,
    )
    for bad in (both, neither):
        with pytest.raises(DBAPIError):
            with svc.db.begin_nested():
                svc.db.add(bad)
                svc.db.flush()


def test_pruning_keeps_working_with_bundle_versions(bundle_site, monkeypatch):
    from app.site_builder import service as service_module

    tenant, svc, site, first = bundle_site
    monkeypatch.setattr(service_module, "MAX_VERSIONS_PER_SITE", 3)
    head = first.id
    for i in range(5):
        head = _save(svc, tenant, site, bundle(css=f"a{{order:{i}}}"), base=head).id
    assert svc.db.query(SiteVersion).filter_by(site_id=site.id).count() == 3
    assert svc.get(tenant.id, site.id).draft_version_id == head


def test_the_corpus_sites_store_and_publish(db_session, monkeypatch):
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "abc123def456")
    for path in sorted(CORPUS.glob("*.json")):
        tenant, svc, site = _site(db_session)
        head = svc.get(tenant.id, site.id).draft_version_id
        doc = json.loads(path.read_text())["bundle"]
        _save(svc, tenant, site, doc, base=head)
        svc.publish(tenant.id, site.id, get_entitlements(tenant, db_session))
        assert svc.db.get(Site, site.id).status == SiteStatus.PUBLISHED, path.stem
