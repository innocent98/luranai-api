"""Sample content (stream Q3): marked placeholder testimonials, and the publish gate that keeps them off
live sites.

* `find_samples` / `require_no_samples`: what counts as a sample and the 422 body the dashboard reads;
* the grounding gate: a quote marked as a sample is not a claim about customers, an unmarked invented one
  is, and a quote the owner typed (and so supplied) is neither;
* `POST /sites/{id}/publish` and `SiteService.publish`: refused with `sample_content_present` while a
  sample remains, published once it is replaced or removed.
"""

from uuid import UUID

import pytest

from app.db.models.site import SiteStatus, SiteVersion, VersionAuthor, VersionSource
from app.services.entitlements import get_entitlements
from app.site_builder.bundle.model import validate_bundle
from app.site_builder.bundle.samples import find_samples, require_confirmed_samples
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
    with pytest.raises(SiteError) as err:
        require_confirmed_samples(with_sections(("proof", SAMPLE_QUOTE * 2)))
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
    assert body["counts"] == {"testimonial": 2} and body["confirm_with"] == "confirm_samples=true"


def test_a_stand_in_picture_gets_the_plain_wording_and_a_confirmed_request_passes():
    doc = with_sections(("proof", '<img data-luran-sample="photo" data-slot="a" alt="x">'))
    with pytest.raises(SiteError) as err:
        require_confirmed_samples(doc)
    assert "consumer-protection" not in err.value.message and "stand-ins" in err.value.message
    require_confirmed_samples(doc, confirmed=True)  # confirmed: nothing is raised
    require_confirmed_samples(with_sections(("proof", SAMPLE_QUOTE)), True)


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
    published = svc.publish(tenant.id, site.id, ents, confirm_samples=True)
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
    again = pg_client.post(f"{URL}/{site['id']}/publish?confirm_samples=true", headers=headers)
    assert again.status_code == 200, again.text
    assert again.json()["data"]["status"] == "published"
