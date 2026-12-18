"""The version store and publish run the FULL contract, today's rules, whoever wrote the spec."""

import copy

import pytest

from app.db.models.site import SiteVersion, VersionAuthor, VersionSource
from app.services.entitlements import get_entitlements
from app.site_builder.errors import SiteError
from app.site_builder.service import SiteService
from tests.entitlements.helpers import make_tenant
from tests.site_builder.conftest import spec


def _site(db, tenant):
    ent = get_entitlements(tenant, db)
    return SiteService(db).create(tenant.id, None, ent, name="Gate Shop", slug="gate-shop")


def _write(db, tenant, site, doc):
    return SiteService(db).create_version(
        tenant.id, site.id, doc, author_type=VersionAuthor.USER, source=VersionSource.DIRECT
    )


def _plant(db, tenant, site, doc, *, version_no, schema_version=1):
    """Insert a version the way an OLDER release (looser rules) could have: bypassing the service."""
    row = SiteVersion(
        site_id=site.id,
        tenant_id=tenant.id,
        version_no=version_no,
        spec=doc,
        schema_version=schema_version,
        spec_bytes=100,
        author_type=VersionAuthor.USER,
        source=VersionSource.DIRECT,
    )
    db.add(row)
    site.last_version_no = version_no
    db.flush()
    return row


def _bad_link(doc):
    bad = copy.deepcopy(doc)
    bad["pages"][0]["sections"][0]["primaryCta"] = {
        "label": "Click",
        "action": {"kind": "link", "href": "javascript:alert(1)"},
    }
    return bad


def test_a_script_link_is_refused_with_the_contract_error_and_its_path(db_session):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant)
    with pytest.raises(SiteError) as e:
        _write(db_session, tenant, site, _bad_link(spec()))
    assert (e.value.status_code, e.value.code) == (422, "invalid_spec")
    assert {"code": "unsafe_url", "path": "pages.0.sections.0.primaryCta.action.href"} == {
        k: v for k, v in e.value.extra["errors"][0].items() if k != "message"
    }
    assert site.last_version_no == 0


@pytest.mark.parametrize(
    "mutate,code",
    [
        (lambda d: d["pages"].append(copy.deepcopy(d["pages"][0])), "duplicate_page_id"),
        (lambda d: d["nav"].append({"label": "Gone", "pageSlug": "nowhere"}), "nav_target_missing"),
        (lambda d: d["theme"]["palette"].update(primary="red"), "pattern"),
        (lambda d: d["meta"].update(name="x" * 81), "too_long"),
    ],
)
def test_cross_rules_and_structure_are_both_enforced(db_session, mutate, code):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant)
    doc = spec()
    mutate(doc)
    with pytest.raises(SiteError) as e:
        _write(db_session, tenant, site, doc)
    assert code in {x["code"] for x in e.value.extra["errors"]}


def test_publish_rechecks_the_draft_against_todays_rules(db_session):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant)
    row = _plant(db_session, tenant, site, _bad_link(spec(slug="gate-shop")), version_no=1)
    site.draft_version_id = row.id
    db_session.flush()
    with pytest.raises(SiteError) as e:
        SiteService(db_session).publish(tenant.id, site.id, get_entitlements(tenant, db_session))
    assert (e.value.status_code, e.value.code) == (422, "invalid_spec")
    assert site.published_version_id is None and site.status.value == "draft"


def test_restore_refuses_a_version_that_breaks_todays_rules(db_session):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant)
    old = _plant(db_session, tenant, site, _bad_link(spec(slug="gate-shop")), version_no=1)
    good = _write(db_session, tenant, site, spec())
    assert site.draft_version_id == good.id
    with pytest.raises(SiteError) as e:
        SiteService(db_session).restore(tenant.id, site.id, old.id, None)
    assert (e.value.status_code, e.value.code) == (422, "version_not_restorable")
    assert e.value.extra["errors"][0]["code"] == "unsafe_url"
    assert site.draft_version_id == good.id and site.last_version_no == 2


def test_an_old_format_version_is_upgraded_on_restore_and_on_publish(db_session):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant)
    legacy = spec(slug="gate-shop")
    legacy.pop("schema_version")
    legacy["version"] = 1  # the spike-era marker (schema version 0)
    old = _plant(db_session, tenant, site, legacy, version_no=1, schema_version=0)
    good = _write(db_session, tenant, site, spec())

    restored = SiteService(db_session).restore(tenant.id, site.id, old.id, None)
    assert restored.schema_version == 1 and "version" not in restored.spec
    assert restored.spec["schema_version"] == 1 and restored.id == site.draft_version_id

    # publish of a draft that is still in the old format writes the upgraded copy and publishes it
    site.draft_version_id = old.id
    db_session.flush()
    published = SiteService(db_session).publish(
        tenant.id, site.id, get_entitlements(tenant, db_session)
    )
    live = db_session.get(SiteVersion, published.published_version_id)
    assert live.id != old.id and live.schema_version == 1 and live.spec["schema_version"] == 1
    assert live.author_type == VersionAuthor.SYSTEM and good.id != live.id


def test_the_stored_old_version_itself_is_never_rewritten(db_session):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant)
    legacy = spec(slug="gate-shop")
    legacy.pop("schema_version")
    legacy["version"] = 1
    old = _plant(db_session, tenant, site, legacy, version_no=1, schema_version=0)
    SiteService(db_session).restore(tenant.id, site.id, old.id, None)
    db_session.expire_all()
    stored = db_session.get(SiteVersion, old.id)
    assert stored.schema_version == 0 and stored.spec.get("version") == 1
