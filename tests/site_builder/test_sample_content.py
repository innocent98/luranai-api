"""Sample content (stream Q3): marked placeholder testimonials, and the publish gate that keeps them off
live sites.

* `find_samples` / `require_no_samples`: what counts as a sample and the 422 body the dashboard reads;
* the grounding gate: a quote marked as a sample is not a claim about customers, an unmarked invented one
  is, and a quote the owner typed (and so supplied) is neither;
* `POST /sites/{id}/publish` and `SiteService.publish`: refused with `sample_content_present` while a
  sample remains, published once it is replaced or removed.
"""

from uuid import UUID, uuid4

import pytest

from app.db.models.site import SiteStatus, SiteVersion, VersionAuthor, VersionSource
from app.services.entitlements import get_entitlements
from app.site_builder.bundle.model import validate_bundle
from app.site_builder.bundle.samples import (
    find_samples,
    parse_confirmation,
    require_confirmed_samples,
)
from app.site_builder.engine.grounding import find_ungrounded_claims
from app.site_builder.errors import SiteError
from app.site_builder.service import SiteService
from tests.entitlements.helpers import make_tenant
from tests.site_builder.bundle_helpers import bundle, page, section
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.engine_helpers import brief

SAMPLE_QUOTE = (
    '<figure data-luran-sample="testimonial"><blockquote><p>Clear, friendly and easy to deal '
    "with.</p></blockquote><figcaption>Sample customer</figcaption></figure>"
)
REAL_QUOTE = "<figure><blockquote><p>The best jollof in Yaba.</p></blockquote></figure>"


def with_sections(*pairs, header=None, footer=None):
    doc = bundle(pages=[page("/", [section(i, h) for i, h in pairs])])
    if header:
        doc["layout"]["header"] = section("site-header", header)
    if footer:
        doc["layout"]["footer"] = section("site-footer", footer)
    return doc


# --- finding samples ---------------------------------------------------------------------------------------


def test_a_site_with_no_sample_has_none():
    assert find_samples(with_sections(("hero", "<h1>Hi</h1>"), ("proof", REAL_QUOTE))) == []
    require_confirmed_samples(with_sections(("hero", "<h1>Hi</h1>")))


def test_samples_are_listed_by_page_section_and_kind_with_a_count():
    doc = with_sections(
        ("hero", "<h1>Hi</h1>"),
        ("proof", SAMPLE_QUOTE * 3),
        footer='<div data-luran-sample="logo">x</div>',
    )
    assert find_samples(doc) == [
        {"page": "/", "section_id": "proof", "kind": "testimonial", "count": 3},
        {"page": "layout", "section_id": "site-footer", "kind": "logo", "count": 1},
    ]


def test_a_bare_marker_is_a_sample_of_kind_content_and_a_validated_bundle_is_read_too():
    doc = with_sections(("proof", "<p data-luran-sample>x</p>"))
    assert find_samples(doc)[0]["kind"] == "content"
    built, errors = validate_bundle(doc)
    assert built is not None, errors
    assert find_samples(built) == find_samples(doc)


def test_the_confirmation_request_names_the_code_the_message_and_where_the_samples_are():
    draft = uuid4()
    with pytest.raises(SiteError) as err:
        require_confirmed_samples(with_sections(("proof", SAMPLE_QUOTE * 2)), draft)
    assert err.value.status_code == 409
    body = err.value.body()
    assert body["code"] == "sample_content_confirmation_required"
    assert body["message"].startswith("Your site still has sample content (2 sample testimonials)")
    # sample testimonials get the firmer wording: the owner answers for what goes live
    assert "advertising and consumer-protection rules" in body["message"]
    assert "you are responsible for everything that goes live" in body["message"]
    assert body["samples"] == [
        {"page": "/", "section_id": "proof", "kind": "testimonial", "count": 2}
    ]
    assert body["counts"] == {"testimonial": 2}
    # the confirmation is for the draft the list was made from: the 409 names it, the owner sends it back
    assert body["draft_version_id"] == str(draft)
    assert body["confirm_with"] == f"confirm_samples={draft}"


def test_a_stand_in_picture_gets_the_plain_wording_and_a_confirmed_request_passes():
    doc = with_sections(("proof", '<img data-luran-sample="photo" data-slot="a" alt="x">'))
    draft = uuid4()
    with pytest.raises(SiteError) as err:
        require_confirmed_samples(doc, draft)
    assert "consumer-protection" not in err.value.message and "stand-ins" in err.value.message
    require_confirmed_samples(doc, draft, draft)  # confirmed for this draft: nothing is raised
    require_confirmed_samples(with_sections(("proof", SAMPLE_QUOTE)), draft, draft)


# --- publishing -----------------------------------------------------------------------------------------------


def _draft(db, doc):
    tenant = make_tenant(db, "professional")
    svc = SiteService(db)
    ents = get_entitlements(tenant, db)
    site = svc.create(tenant.id, None, ents, name="Mama Nkechi Kitchen")
    svc.save_bundle_version(
        tenant.id,
        site.id,
        doc,
        author_type=VersionAuthor.AI,
        source=VersionSource.GENERATE,
        base_version_id=None,
    )
    return tenant, svc, site, ents


def test_a_draft_with_a_sample_needs_the_owners_confirmation_and_then_publishes_with_the_marks(
    db_session,
):
    tenant, svc, site, ents = _draft(db_session, with_sections(("proof", SAMPLE_QUOTE)))
    with pytest.raises(SiteError) as err:
        svc.publish(tenant.id, site.id, ents)
    assert err.value.code == "sample_content_confirmation_required"
    assert svc.get(tenant.id, site.id).published_version_id is None
    draft_id = UUID(err.value.extra["draft_version_id"])
    assert draft_id == svc.get(tenant.id, site.id).draft_version_id
    published = svc.publish(tenant.id, site.id, ents, confirm_samples=draft_id)
    assert published.status == SiteStatus.PUBLISHED
    live = db_session.get(SiteVersion, published.published_version_id)
    assert find_samples(live.bundle)  # the site stays marked in its data


def test_the_endpoint_answers_409_with_the_samples_before_any_quality_check(pg_client, db_session):
    tenant, _user, headers = new_tenant(db_session)
    site = create_site(pg_client, headers)
    SiteService(db_session).save_bundle_version(
        tenant.id,
        UUID(site["id"]),
        with_sections(("hero", "<h1>Hi</h1>"), ("proof", SAMPLE_QUOTE), footer=SAMPLE_QUOTE),
        author_type=VersionAuthor.AI,
        source=VersionSource.GENERATE,
        base_version_id=None,
    )
    db_session.commit()
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["code"] == "sample_content_confirmation_required"
    assert [s["section_id"] for s in body["samples"]] == ["proof", "site-footer"]
    after = pg_client.get(f"{URL}/{site['id']}", headers=headers).json()["data"]
    assert after["status"] != "published"
    draft_id = body["draft_version_id"]
    assert draft_id == after["draft_version_id"]
    again = pg_client.post(
        f"{URL}/{site['id']}/publish?confirm_samples={draft_id}", headers=headers
    )
    assert again.status_code == 200, again.text
    assert again.json()["data"]["status"] == "published"


# --- the confirmation is for the draft the owner looked at ------------------------------------------------------


def test_a_confirmation_names_a_draft_and_only_a_draft_id_counts():
    draft = uuid4()
    assert parse_confirmation(str(draft)) == draft
    assert parse_confirmation(f"  {draft} ") == draft
    assert parse_confirmation("true") is None and parse_confirmation("") is None
    assert parse_confirmation(None) is None and parse_confirmation("not-a-draft") is None
    doc = with_sections(("proof", SAMPLE_QUOTE))
    for value in (None, parse_confirmation("true")):  # no draft named: not confirmed
        with pytest.raises(SiteError) as err:
            require_confirmed_samples(doc, draft, value)
        assert err.value.code == "sample_content_confirmation_required"


def test_a_confirmation_for_another_draft_is_refused_and_shows_the_new_list():
    seen, now = uuid4(), uuid4()
    doc = with_sections(("proof", SAMPLE_QUOTE * 2))
    with pytest.raises(SiteError) as err:
        require_confirmed_samples(doc, now, seen)
    assert err.value.status_code == 409 and err.value.code == "sample_content_changed"
    body = err.value.body()
    assert body["message"].startswith("The site changed after you looked at its sample content.")
    assert body["draft_version_id"] == str(now) and body["confirm_with"] == f"confirm_samples={now}"
    assert body["counts"] == {"testimonial": 2}
    require_confirmed_samples(doc, now, now)  # the same list, now confirmed for this draft
    # no samples left in the new draft: nothing to confirm, the old confirmation is simply not needed
    require_confirmed_samples(with_sections(("hero", "<h1>Hi</h1>")), now, seen)


def test_publish_refuses_a_confirmation_given_for_an_earlier_draft(db_session):
    tenant, svc, site, ents = _draft(db_session, with_sections(("proof", SAMPLE_QUOTE)))
    with pytest.raises(SiteError) as first:
        svc.publish(tenant.id, site.id, ents)
    seen = UUID(first.value.extra["draft_version_id"])
    # the owner edits after looking at the list: the new draft carries its own samples
    svc.save_bundle_version(
        tenant.id,
        site.id,
        with_sections(("proof", SAMPLE_QUOTE * 3)),
        author_type=VersionAuthor.AI,
        source=VersionSource.EDIT,
        base_version_id=seen,
    )
    now = svc.get(tenant.id, site.id).draft_version_id
    assert now != seen
    with pytest.raises(SiteError) as stale:
        svc.publish(tenant.id, site.id, ents, confirm_samples=seen)
    assert stale.value.code == "sample_content_changed" and stale.value.status_code == 409
    assert stale.value.extra["draft_version_id"] == str(now)
    assert svc.get(tenant.id, site.id).published_version_id is None  # nothing went live
    published = svc.publish(tenant.id, site.id, ents, confirm_samples=now)
    assert published.published_version_id == now


def test_the_endpoint_ties_the_confirmation_to_the_draft_the_list_was_made_from(
    pg_client, db_session
):
    tenant, _user, headers = new_tenant(db_session)
    site = create_site(pg_client, headers)
    service = SiteService(db_session)

    def save(doc, parent):
        service.save_bundle_version(
            tenant.id,
            UUID(site["id"]),
            doc,
            author_type=VersionAuthor.AI,
            source=VersionSource.GENERATE,
            base_version_id=parent,
        )
        db_session.commit()
        return service.get(tenant.id, UUID(site["id"])).draft_version_id

    first = save(with_sections(("proof", SAMPLE_QUOTE)), None)
    publish = f"{URL}/{site['id']}/publish"
    asked = pg_client.post(publish, headers=headers)
    assert asked.status_code == 409 and asked.json()["draft_version_id"] == str(first)
    # `true` names no draft: it confirms nothing, and the answer carries the id to send back
    legacy = pg_client.post(f"{publish}?confirm_samples=true", headers=headers)
    assert legacy.status_code == 409, legacy.text
    assert legacy.json()["code"] == "sample_content_confirmation_required"
    assert legacy.json()["draft_version_id"] == str(first)
    # the draft changes (a chat edit) after the owner looked at the list
    second = save(with_sections(("proof", SAMPLE_QUOTE * 3)), first)
    stale = pg_client.post(f"{publish}?confirm_samples={first}", headers=headers)
    assert stale.status_code == 409, stale.text
    assert stale.json()["code"] == "sample_content_changed"
    assert stale.json()["draft_version_id"] == str(second)
    assert stale.json()["counts"] == {"testimonial": 3}
    after = pg_client.get(f"{URL}/{site['id']}", headers=headers).json()["data"]
    assert after["status"] != "published"
    ok = pg_client.post(f"{publish}?confirm_samples={second}", headers=headers)
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["status"] == "published"
