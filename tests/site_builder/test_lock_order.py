"""Opus round 3, L6 and L7: the scan and the identity gate never run while the site row is locked
(a slow scan would hold every other request for that site), and a preview is minted only for a version
that passes today's scan."""

import copy

import pytest

from app.db.models.site import SiteVersion, VersionAuthor, VersionSource
from app.services.entitlements import get_entitlements
from app.site_builder import brands
from app.site_builder import service as service_module
from app.site_builder.errors import SiteError
from app.site_builder.service import SiteService
from tests.entitlements.helpers import make_tenant
from tests.site_builder.bundle_helpers import bundle


@pytest.fixture
def world(db_session):
    tenant = make_tenant(db_session, "professional")
    svc = SiteService(db_session)
    ents = get_entitlements(tenant, db_session)
    site = svc.create(tenant.id, None, ents, name="Shop")

    def save(doc, base):
        return svc.save_bundle_version(
            tenant.id,
            site.id,
            doc,
            author_type=VersionAuthor.AI,
            source=VersionSource.EDIT,
            base_version_id=base,
        )

    first = save(bundle(), svc.get(tenant.id, site.id).draft_version_id)
    second = save(bundle(css="a{color:red}"), first.id)
    return tenant, svc, ents, svc.get(tenant.id, site.id), first, second


@pytest.fixture
def events(monkeypatch):
    """The order of: the scan, the identity gate, and the row lock."""
    seen: list[str] = []
    real_get = SiteService.get
    real_scan = service_module.scan_bundle
    real_check = brands.check_fields

    def get(self, tenant_id, site_id, *, for_update=False):
        if for_update:
            seen.append("lock")
        return real_get(self, tenant_id, site_id, for_update=for_update)

    def scan(bundle_):
        seen.append("scan")
        return real_scan(bundle_)

    def check(*args, **kwargs):
        seen.append("identity")
        return real_check(*args, **kwargs)

    monkeypatch.setattr(SiteService, "get", get)
    monkeypatch.setattr(service_module, "scan_bundle", scan)
    monkeypatch.setattr(brands, "check_fields", check)
    return seen


def _before_the_lock(seen: list[str], what: str) -> bool:
    return what in seen and "lock" in seen and seen.index(what) < seen.index("lock")


def test_restore_scans_before_it_locks_the_row(world, events):
    tenant, svc, _ents, site, first, _second = world
    events.clear()
    svc.restore(tenant.id, site.id, first.id, None)
    assert _before_the_lock(events, "scan"), events


def test_move_draft_scans_before_it_locks_the_row(world, events):
    tenant, svc, _ents, site, first, second = world
    events.clear()
    svc.move_draft(tenant.id, site.id, first.id, expected_current=second.id)
    assert _before_the_lock(events, "scan"), events


def test_publish_scans_and_reads_identity_before_it_locks_the_row(world, events):
    tenant, svc, ents, site, _first, _second = world
    events.clear()
    svc.publish(tenant.id, site.id, ents)
    assert _before_the_lock(events, "scan"), events
    assert _before_the_lock(events, "identity"), events


def test_publish_does_not_scan_twice_when_nothing_changed(world, events):
    tenant, svc, ents, site, _first, _second = world
    events.clear()
    svc.publish(tenant.id, site.id, ents)
    assert events.count("scan") == 1, events


def test_publish_checks_again_under_the_lock_when_the_draft_moved(world, events):
    """The draft moves between the pre-check and the lock (an undo): the version now at the head is the
    one that is checked, and refused when it is hostile."""
    tenant, svc, ents, site, first, second = world
    hostile = copy.deepcopy(first.bundle)
    hostile["js"] = "eval('x')"
    old = SiteVersion(
        site_id=site.id,
        tenant_id=tenant.id,
        version_no=50,
        spec=None,
        bundle=hostile,
        schema_version=1,
        spec_bytes=10,
        author_type=VersionAuthor.AI,
        source=VersionSource.EDIT,
    )
    svc.db.add(old)
    svc.db.flush()
    real_get = SiteService.get
    moved = []

    def get(self, tenant_id, site_id, *, for_update=False):
        if for_update and not moved:
            moved.append(True)
            row = real_get(self, tenant_id, site_id)
            row.draft_version_id = old.id
            self.db.flush()
        return real_get(self, tenant_id, site_id, for_update=for_update)

    SiteService.get = get  # restored by the fixture's monkeypatch teardown below
    try:
        with pytest.raises(SiteError) as err:
            svc.publish(tenant.id, site.id, ents)
    finally:
        SiteService.get = real_get
    assert err.value.code == "unsafe_bundle"


def test_restore_still_refuses_a_version_that_fails_todays_scan(world):
    tenant, svc, _ents, site, first, _second = world
    hostile = copy.deepcopy(first.bundle)
    hostile["js"] = "eval('x')"
    old = SiteVersion(
        site_id=site.id,
        tenant_id=tenant.id,
        version_no=50,
        spec=None,
        bundle=hostile,
        schema_version=1,
        spec_bytes=10,
        author_type=VersionAuthor.AI,
        source=VersionSource.EDIT,
    )
    svc.db.add(old)
    svc.db.flush()
    with pytest.raises(SiteError) as err:
        svc.restore(tenant.id, site.id, old.id, None)
    assert err.value.code == "version_not_restorable"


def test_stale_move_is_still_refused(world):
    tenant, svc, _ents, site, first, _second = world
    with pytest.raises(SiteError) as err:
        svc.move_draft(tenant.id, site.id, first.id, expected_current=first.id)
    assert err.value.code == "stale_draft"


# --- L7: a preview is minted only for a version that passes today's scan --------------------------


def test_a_stored_version_that_fails_todays_scan_is_not_previewable(world):
    tenant, svc, _ents, site, first, _second = world
    hostile = copy.deepcopy(first.bundle)
    hostile["js"] = "eval('x')"
    version = SiteVersion(
        site_id=site.id,
        tenant_id=tenant.id,
        version_no=51,
        spec=None,
        bundle=hostile,
        schema_version=1,
        spec_bytes=10,
        author_type=VersionAuthor.AI,
        source=VersionSource.EDIT,
    )
    svc.db.add(version)
    svc.db.flush()
    with pytest.raises(SiteError) as err:
        svc.require_scanned_version(version)
    assert err.value.status_code == 422 and err.value.code == "unsafe_bundle"


def test_a_clean_version_and_a_spec_version_are_previewable(world):
    _tenant, svc, _ents, _site, first, _second = world
    svc.require_scanned_version(first)
    spec_version = SiteVersion(bundle=None, spec={"x": 1})
    svc.require_scanned_version(spec_version)  # nothing to scan: the spec path has its own checks


def test_the_preview_endpoint_scans(monkeypatch):
    """The endpoint calls the scan after the identity gate (read the source: it is one line)."""
    import inspect

    from app.api.v1.endpoints import sites

    source = inspect.getsource(sites.mint_preview_token)
    assert source.index("require_clean_version_identity") < source.index("require_scanned_version")
