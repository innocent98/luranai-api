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

from app.db.models.site import SiteStatus, VersionAuthor, VersionSource
from app.services.entitlements import get_entitlements
from app.site_builder.bundle.model import validate_bundle
from app.site_builder.bundle.samples import find_samples, require_no_samples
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
    require_no_samples(with_sections(("hero", "<h1>Hi</h1>")))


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


def test_the_refusal_names_the_code_the_message_and_where_the_samples_are():
    with pytest.raises(SiteError) as err:
        require_no_samples(with_sections(("proof", SAMPLE_QUOTE * 2)))
    assert err.value.status_code == 422
    body = err.value.body()
    assert body["code"] == "sample_content_present"
    assert body["message"].startswith("Your site still has sample content (2 sample testimonials)")
    assert body["samples"] == [
        {"page": "/", "section_id": "proof", "kind": "testimonial", "count": 2}
    ]


# --- the grounding gate -----------------------------------------------------------------------------------


def claims(doc, **facts):
    built, errors = validate_bundle(doc)
    assert built is not None, errors
    return [c.kind for c in find_ungrounded_claims(built, brief(**facts))]


def test_a_marked_sample_quote_is_not_a_claim_but_an_invented_one_is():
    assert claims(with_sections(("proof", SAMPLE_QUOTE))) == []
    assert claims(with_sections(("proof", REAL_QUOTE))) == ["testimonial"]
    # the marker covers only what is inside the marked element
    assert claims(with_sections(("proof", SAMPLE_QUOTE + REAL_QUOTE))) == ["testimonial"]
    assert claims(with_sections(("proof", "<blockquote></blockquote>"))) == ["testimonial"]


def test_a_sample_with_an_invented_number_is_still_caught():
    html = SAMPLE_QUOTE.replace("Clear, friendly", "Saved me 40% and Clear, friendly")
    assert "statistic" in claims(with_sections(("proof", html)))


def test_a_quote_the_owner_typed_is_supplied_and_reviews_cover_any_quote():
    typed = "My customer said: The best jollof in Yaba."
    assert claims(with_sections(("proof", REAL_QUOTE))) == ["testimonial"]
    b = brief(typed)
    built, _ = validate_bundle(with_sections(("proof", REAL_QUOTE)))
    assert find_ungrounded_claims(built, b) == []
    spaced = REAL_QUOTE.replace("best jollof", "best\n   JOLLOF")
    built, _ = validate_bundle(with_sections(("proof", spaced)))
    assert find_ungrounded_claims(built, b) == []
    other, _ = validate_bundle(with_sections(("proof", REAL_QUOTE.replace("jollof", "pizza"))))
    assert [c.kind for c in find_ungrounded_claims(other, b)] == ["testimonial"]
    with_reviews = brief(reviews=[{"author": "Ada", "text": "Great", "rating": 5}])
    built, _ = validate_bundle(with_sections(("proof", REAL_QUOTE)))
    assert find_ungrounded_claims(built, with_reviews) == []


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


def test_a_draft_with_a_sample_is_not_published_and_the_same_site_without_it_is(db_session):
    tenant, svc, site, ents = _draft(db_session, with_sections(("proof", SAMPLE_QUOTE)))
    with pytest.raises(SiteError) as err:
        svc.publish(tenant.id, site.id, ents)
    assert err.value.code == "sample_content_present"
    assert svc.get(tenant.id, site.id).published_version_id is None
    svc.save_bundle_version(
        tenant.id,
        site.id,
        with_sections(("proof", "<h2>Our story</h2>")),
        author_type=VersionAuthor.USER,
        source=VersionSource.EDIT,
        base_version_id=svc.get(tenant.id, site.id).draft_version_id,
    )
    assert svc.publish(tenant.id, site.id, ents).status == SiteStatus.PUBLISHED


def test_the_endpoint_answers_422_with_the_samples_before_any_quality_check(pg_client, db_session):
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
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "sample_content_present"
    assert [s["section_id"] for s in body["samples"]] == ["proof", "site-footer"]
    after = pg_client.get(f"{URL}/{site['id']}", headers=headers).json()["data"]
    assert after["status"] != "published"
