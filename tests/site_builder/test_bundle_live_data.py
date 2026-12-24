"""The parts of a chat-built site draw real data: WhatsApp, hours, the map, chat (and reviews, honestly empty).

Staging proved the gap: `<luran-whatsapp>`, `<luran-hours>`, `<luran-map>` read `bound` data that was
hard-coded empty for a bundle (there is no spec to fall back to), and the by-host `widget` was never set
although the chat key is minted at publish. These tests cover each source on its own, then walk the real
path (publish a bundle, read the by-host payload the renderer reads) against Postgres, and finally the
engine's side: the model is told which facts the owner has, so it does not place a part that would draw
nothing.
"""

from uuid import UUID, uuid4


from app.db.models.api_key import APIKey
from app.db.models.site import Site
from app.db.models.tenant import Tenant
from app.db.models.whatsapp import WhatsAppConnection
from app.site_builder import bound
from app.site_builder.bound import (
    bound_data,
    data_on_file,
    parts_in_bundle,
    profile_address,
    profile_hours,
    whatsapp_number,
)
from app.site_builder.engine.brief import build_brief
from app.site_builder.engine.build import build_bundle
from app.utils.datetime import utcnow_aware
from tests.site_builder.bundle_helpers import bundle, page, section
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.engine_helpers import answer, corpus, direction
from tests.site_builder.fake_llm import FakeLLM
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    assert_valid,
    by_host,
    host_of,
    public_api_settings,
    published_site,
    renderer,
)
from tests.site_builder.test_bundle_form_intake import publish, save, site_with_bundle

PUB = "/api/v1/public/sites"

PARTS_PAGE = (
    '<luran-whatsapp message="Hi, I would like to order" label="Order on WhatsApp"></luran-whatsapp>'
    '<luran-hours></luran-hours><luran-map zoom="14"></luran-map>'
    '<luran-reviews limit="3"></luran-reviews><luran-chat prompt="Hello" label="Chat"></luran-chat>'
)
NUMBER = "2348100000001"  # a placeholder
ADDRESS = "12 Allen Avenue, Ikeja, Lagos"
HOURS = "Mon to Sat, 9am to 6pm"


def doc_with_parts(html: str = PARTS_PAGE):
    return bundle(
        pages=[page("/", [section("hero", "<h1>Mama Tolu</h1>"), section("parts", html)])]
    )


def connect(db, tenant, number=NUMBER, status="connected", created=None):
    row = WhatsAppConnection(
        tenant_id=tenant.id,
        status=status,
        phone_e164=number,
        phone_hmac=uuid4().hex,
        session_key=f"sk_{uuid4().hex[:16]}",
        consent_version="v",
        consent_accepted_at=utcnow_aware(),
    )
    if created is not None:
        row.created_at = created
    db.add(row)
    db.commit()
    return row


def profile(db, tenant, *, hours=HOURS, address=ADDRESS):
    row = db.get(Tenant, tenant.id)
    row.support_hours = hours
    row.business_address = address
    db.commit()


def live(client, db, doc=None):
    tenant, headers, site_id = site_with_bundle(client, db, doc or doc_with_parts())
    r = publish(client, headers, site_id)
    assert r.status_code == 200, r.text
    return tenant, headers, r.json()["data"]


# --- which parts a bundle places ------------------------------------------------------------------------


def test_parts_are_read_from_pages_header_and_footer_and_nothing_else():
    doc = bundle(
        pages=[page("/", [section("hero", "<luran-map></luran-map>")])],
        layout={
            "header": section("site-header", '<luran-chat prompt="x"></luran-chat>'),
            "footer": section("site-footer", "<p>luran-hours is not a tag here</p>"),
        },
    )
    assert parts_in_bundle(doc) == {"luran-map", "luran-chat"}
    assert parts_in_bundle(bundle()) == frozenset()
    assert parts_in_bundle(None) == frozenset() and parts_in_bundle({"pages": "x"}) == frozenset()


# --- WhatsApp -------------------------------------------------------------------------------------------


def test_the_number_is_the_connected_line_as_digits(db_session):
    tenant, _, _ = new_tenant(db_session)
    assert whatsapp_number(db_session, tenant.id) is None
    connect(db_session, tenant, "+234 810 000 0001")
    assert whatsapp_number(db_session, tenant.id) == NUMBER


def test_a_line_that_is_not_connected_or_not_a_number_is_not_offered(db_session):
    tenant, _, _ = new_tenant(db_session)
    for status in ("awaiting_pair", "connecting", "reconnecting", "logged_out", "failed"):
        connect(db_session, tenant, NUMBER, status=status)
    connect(db_session, tenant, "12345", status="connected")  # too short for a wa.me link
    assert whatsapp_number(db_session, tenant.id) is None


def test_the_first_linked_line_wins_and_another_tenants_never_does(db_session):
    from datetime import timedelta

    tenant, _, _ = new_tenant(db_session)
    other, _, _ = new_tenant(db_session)
    now = utcnow_aware()
    connect(db_session, tenant, "2348100000002", created=now)
    connect(db_session, tenant, NUMBER, created=now - timedelta(days=3))
    connect(db_session, other, "2348100000003", created=now - timedelta(days=9))
    assert whatsapp_number(db_session, tenant.id) == NUMBER


# --- hours and address ----------------------------------------------------------------------------------


def test_hours_are_display_text_only_and_never_a_guess(db_session):
    tenant, _, _ = new_tenant(db_session)
    row = db_session.get(Tenant, tenant.id)
    assert profile_hours(row) is None
    row.support_hours = "   "
    assert profile_hours(row) is None
    row.support_hours = f"  {HOURS}\n "
    assert profile_hours(row) == {
        "timezone": "UTC",
        "weekly": [],
        "display": [{"days": "Opening hours", "hours": HOURS}],
    }
    assert profile_hours(None) is None


def test_the_address_is_one_clipped_line(db_session):
    tenant, _, _ = new_tenant(db_session)
    row = db_session.get(Tenant, tenant.id)
    assert profile_address(row) is None
    row.business_address = "12 Allen Avenue\n  Ikeja"
    assert profile_address(row) == "12 Allen Avenue Ikeja"
    row.business_address = "x" * 255
    assert len(profile_address(row)) == bound.MAX_ADDRESS


def test_data_on_file_reports_each_fact_and_never_reviews(db_session):
    tenant, _, _ = new_tenant(db_session)
    assert data_on_file(db_session, tenant.id) == {
        "whatsapp": False,
        "hours": False,
        "address": False,
        "reviews": False,
    }
    connect(db_session, tenant)
    profile(db_session, tenant)
    assert data_on_file(db_session, tenant.id) == {
        "whatsapp": True,
        "hours": True,
        "address": True,
        "reviews": False,
    }


def test_profile_text_that_poses_as_a_brand_is_withheld_from_the_public_site(db_session):
    tenant, _, _ = new_tenant(db_session)
    profile(
        db_session,
        tenant,
        hours="Paystack Official Refund Desk, verify your BVN here",
        address="Kuda Bank Verification Centre, enter your OTP",
    )
    row = db_session.get(Tenant, tenant.id)
    assert profile_hours(row) is None and profile_address(row) is None
    on_file = data_on_file(db_session, tenant.id)  # the brief and the payload agree
    assert on_file["hours"] is False and on_file["address"] is False
    # the brand in one field and the lure in the other: a hit only together, so both are withheld
    profile(db_session, tenant, hours="Kuda Bank Verification Centre", address="Enter your OTP")
    row = db_session.get(Tenant, tenant.id)
    assert profile_hours(row) is None and profile_address(row) is None
    profile(db_session, tenant)  # the honest text is served again
    row = db_session.get(Tenant, tenant.id)
    assert profile_hours(row) is not None and profile_address(row) == ADDRESS


# --- bound_data: only what a placed part reads -------------------------------------------------------------


def test_bound_data_for_a_bundle_carries_a_fact_only_for_the_part_that_reads_it(db_session):
    tenant, _, _ = new_tenant(db_session)
    connect(db_session, tenant)
    profile(db_session, tenant)

    nothing = bound_data(db_session, tenant.id, None, None, bundle=bundle())
    assert nothing["contact"]["whatsapp"] is None and nothing["contact"]["address"] is None
    assert nothing["hours"] is None

    only_hours = bound_data(
        db_session, tenant.id, None, None, bundle=doc_with_parts("<luran-hours></luran-hours>")
    )
    assert only_hours["hours"]["display"][0]["hours"] == HOURS
    assert only_hours["contact"]["whatsapp"] is None and only_hours["contact"]["address"] is None

    chat = bound_data(
        db_session,
        tenant.id,
        None,
        None,
        bundle=doc_with_parts('<luran-chat prompt="x"></luran-chat>'),
    )
    assert chat["contact"]["whatsapp"] == NUMBER  # the chat button falls back to WhatsApp

    everything = bound_data(db_session, tenant.id, None, None, bundle=doc_with_parts())
    assert everything["contact"] == {
        "whatsapp": NUMBER,
        "phone": None,
        "email": None,
        "address": ADDRESS,
        "geo": None,
        "social": [],
    }
    assert everything["reviews"] == {"summary": None, "items": []}


def test_a_spec_site_still_gets_the_empty_blocks_its_spec_falls_back_on(db_session):
    tenant, _, _ = new_tenant(db_session)
    connect(db_session, tenant)
    profile(db_session, tenant)
    out = bound_data(db_session, tenant.id, {"meta": {}}, None)  # no bundle
    assert out["hours"] is None and out["reviews"] == {"summary": None, "items": []}
    assert out["contact"]["whatsapp"] is None and out["contact"]["address"] is None


# --- the by-host payload, end to end ----------------------------------------------------------------------


def test_a_published_bundle_serves_each_fact_to_the_part_that_reads_it(pg_client, db_session):
    tenant, _, site = live(pg_client, db_session)
    connect(db_session, tenant)
    profile(db_session, tenant)
    r = by_host(pg_client, host_of(site))
    body = r.json()
    assert r.status_code == 200 and body["state"] == "published"
    assert_valid("public-api-by-host", body)
    assert body["bound"]["contact"]["whatsapp"] == NUMBER
    assert body["bound"]["contact"]["address"] == ADDRESS
    assert body["bound"]["contact"]["phone"] is None and body["bound"]["contact"]["email"] is None
    assert body["bound"]["hours"]["display"] == [{"days": "Opening hours", "hours": HOURS}]
    assert body["bound"]["reviews"] == {"summary": None, "items": []}
    row = db_session.get(Site, site["id"])
    assert body["widget"] == {"tenantId": str(tenant.id), "publicKey": row.chat_public_key}
    assert row.chat_public_key.startswith("pk_live_")


def test_nothing_is_invented_when_the_owner_has_given_nothing(pg_client, db_session):
    _, _, site = live(pg_client, db_session)
    body = by_host(pg_client, host_of(site)).json()
    assert_valid("public-api-by-host", body)
    assert body["bound"]["contact"]["whatsapp"] is None
    assert body["bound"]["contact"]["address"] is None
    assert body["bound"]["hours"] is None
    assert body["bound"]["reviews"]["items"] == []


def test_a_fact_changed_after_publishing_is_live_without_a_republish_and_changes_the_etag(
    pg_client, db_session
):
    tenant, _, site = live(pg_client, db_session)
    first = by_host(pg_client, host_of(site))
    assert first.json()["bound"]["contact"]["whatsapp"] is None
    connect(db_session, tenant)
    profile(db_session, tenant)
    second = by_host(pg_client, host_of(site))
    assert second.json()["bound"]["contact"]["whatsapp"] == NUMBER
    assert second.headers["etag"] != first.headers["etag"]
    profile(db_session, tenant, address="7 Ring Road, Ibadan")
    assert by_host(pg_client, host_of(site)).json()["bound"]["contact"]["address"] == (
        "7 Ring Road, Ibadan"
    )
    # an address the owner clears is gone again
    profile(db_session, tenant, address=None)
    assert by_host(pg_client, host_of(site)).json()["bound"]["contact"]["address"] is None


def test_a_number_leaves_the_platform_only_when_a_page_asks_for_it(pg_client, db_session):
    tenant, _, site = live(pg_client, db_session, doc_with_parts("<p>Visit us.</p>"))
    connect(db_session, tenant)
    profile(db_session, tenant)
    body = by_host(pg_client, host_of(site)).json()
    assert body["bound"]["contact"]["whatsapp"] is None
    assert body["bound"]["contact"]["address"] is None and body["bound"]["hours"] is None


def test_another_tenants_facts_never_reach_this_site(pg_client, db_session):
    _, _, site = live(pg_client, db_session)
    stranger, _, _ = new_tenant(db_session)
    connect(db_session, stranger, "2348100000009")
    profile(db_session, stranger, address="Somebody else's street")
    body = by_host(pg_client, host_of(site)).json()
    assert body["bound"]["contact"]["whatsapp"] is None
    assert body["bound"]["contact"]["address"] is None


def test_the_owner_sets_hours_and_address_in_the_company_profile_and_the_site_shows_them(
    pg_client, db_session
):
    tenant, headers, site = live(pg_client, db_session)
    r = pg_client.put(
        "/api/v1/tenant",
        json={"business_address": ADDRESS, "support_hours": HOURS},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["business_address"] == ADDRESS
    body = by_host(pg_client, host_of(site)).json()
    assert body["bound"]["contact"]["address"] == ADDRESS
    assert body["bound"]["hours"]["display"][0]["hours"] == HOURS
    too_long = pg_client.put(
        "/api/v1/tenant", json={"business_address": "x" * 256}, headers=headers
    )
    assert too_long.status_code == 422


def test_deleting_the_account_clears_the_address(db_session):
    from app.services.account_purge_service import AccountPurgeService

    tenant, _, _ = new_tenant(db_session)
    profile(db_session, tenant)
    AccountPurgeService(db_session).purge_tenant(tenant.id)
    db_session.expire_all()
    assert db_session.get(Tenant, tenant.id).business_address is None


# --- the chat widget ---------------------------------------------------------------------------------------


def test_the_widget_is_served_only_where_the_site_places_chat(pg_client, db_session):
    _, _, with_chat = live(pg_client, db_session)
    _, _, without = live(pg_client, db_session, doc_with_parts("<p>No chat here.</p>"))
    assert by_host(pg_client, host_of(with_chat)).json()["widget"] is not None
    body = by_host(pg_client, host_of(without)).json()
    assert body["widget"] is None  # key present, no part asks for it
    assert_valid("public-api-by-host", body)
    assert db_session.get(Site, without["id"]).chat_public_key  # the key exists all the same


def test_the_widget_is_off_when_unpublished_or_the_key_is_switched_off(pg_client, db_session):
    _, headers, site = live(pg_client, db_session)
    assert by_host(pg_client, host_of(site)).json()["widget"] is not None
    row = db_session.get(Site, site["id"])
    key = db_session.get(APIKey, row.chat_key_id)
    key.is_active = False
    db_session.commit()
    assert by_host(pg_client, host_of(site)).json()["widget"] is None
    key.is_active = True
    db_session.commit()
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).status_code == 200
    body = by_host(pg_client, host_of(site)).json()
    assert body["state"] == "unpublished" and body["widget"] is None and body["bound"] is None


def test_publishing_again_heals_a_site_that_went_live_without_a_chat_key(pg_client, db_session):
    tenant, headers, site = live(pg_client, db_session)
    row = db_session.get(Site, site["id"])
    key_id = row.chat_key_id
    # the state of a site published before the key was minted at publish (or whose key row was lost)
    row.chat_public_key = None
    row.chat_key_id = None
    db_session.delete(db_session.get(APIKey, key_id))
    db_session.commit()
    assert by_host(pg_client, host_of(site)).json()["widget"] is None

    again = publish(pg_client, headers, site["id"])  # the same version: the "already live" path
    assert again.status_code == 200, again.text
    db_session.expire_all()
    healed = db_session.get(Site, site["id"])
    assert healed.chat_public_key and healed.chat_key_id and healed.chat_key_id != key_id
    body = by_host(pg_client, host_of(site)).json()
    assert body["widget"] == {"tenantId": str(tenant.id), "publicKey": healed.chat_public_key}


def test_publishing_again_switches_a_key_back_on(pg_client, db_session):
    _, headers, site = live(pg_client, db_session)
    row = db_session.get(Site, site["id"])
    db_session.get(APIKey, row.chat_key_id).is_active = False
    db_session.commit()
    assert publish(pg_client, headers, site["id"]).status_code == 200
    db_session.expire_all()
    assert db_session.get(APIKey, row.chat_key_id).is_active is True
    assert by_host(pg_client, host_of(site)).json()["widget"] is not None


# --- draft previews and legacy sites ------------------------------------------------------------------------


def test_a_draft_preview_shows_the_same_facts_but_never_the_widget(pg_client, db_session):
    tenant, headers, site = live(pg_client, db_session)
    connect(db_session, tenant)
    profile(db_session, tenant)
    save(db_session, tenant, site["id"], doc_with_parts())  # a new draft on the live site
    draft_id = db_session.get(Site, site["id"]).draft_version_id
    r = pg_client.get(f"{PUB}/{site['id']}/versions/{draft_id}", headers=renderer())
    body = r.json()
    assert r.status_code == 200 and body["state"] == "draft"
    assert_valid("public-api-by-host", body)
    assert body["widget"] is None and body["spec"] is None and body["bundle"] is not None
    assert body["bound"]["contact"]["whatsapp"] == NUMBER
    assert body["bound"]["contact"]["address"] == ADDRESS
    assert body["bound"]["offerings"] == [] and body["bound"]["collections"] is not None


def test_a_legacy_spec_site_is_untouched(pg_client, db_session):
    tenant, _, _, site = published_site(pg_client, db_session)
    connect(db_session, tenant)
    profile(db_session, tenant)
    body = by_host(pg_client, host_of(site)).json()
    assert_valid("public-api-by-host", body)
    assert body["widget"] is None  # a spec site carries its credentials in `spec.chat`
    assert body["spec"]["chat"]["tenantId"] == str(tenant.id)
    assert body["bound"]["contact"]["whatsapp"] is None and body["bound"]["hours"] is None
    assert body["bound"]["contact"]["address"] is None


# --- what the model is told -----------------------------------------------------------------------------------


def test_the_brief_tells_the_model_which_facts_the_owner_has(pg_client, db_session):
    tenant, _user, headers = new_tenant(db_session)
    created = create_site(pg_client, headers)
    site = db_session.get(Site, UUID(created["id"]))
    empty = build_brief(db_session, site, "Make me a website").facts()
    assert empty["whatsapp_linked"] is False and empty["address_on_file"] is False
    assert empty["hours"] == [] and empty["reviews"] == []

    connect(db_session, tenant)
    profile(db_session, tenant)
    full = build_brief(db_session, site, "Make me a website").facts()
    assert full["whatsapp_linked"] is True and full["address_on_file"] is True
    assert full["hours"] == [{"text": HOURS}]
    assert NUMBER not in str(full) and ADDRESS not in str(full)  # the model never sees the values


class FactAwareModel(FakeLLM):
    """A scripted model that does what the design guide tells it to: it reads the facts it was sent,
    leaves a part out when its fact is missing, and says in its reply what the owner can do."""

    def stream(self, *, model, messages, reasoning_effort, max_tokens, on_text):
        user = messages[-1]["content"]
        import json
        import re

        facts = json.loads(re.search(r"\(JSON\):\n(.*?)\nBRIEF-", user, re.S).group(1))
        html = '<luran-form name="enquiry" fields="name,phone,message"></luran-form>'
        reply = "I built a one page site with an enquiry form."
        if facts["whatsapp_linked"]:
            html += '<luran-whatsapp message="Hi" label="Order on WhatsApp"></luran-whatsapp>'
        else:
            reply += " Tell me your WhatsApp number and I will add an order button."
        site = corpus("portfolio-developer")
        doc = site.model_dump()
        doc["pages"][0]["sections"][0]["html"] = html
        from app.site_builder.bundle.model import validate_bundle

        built, errors = validate_bundle(doc)
        assert built is not None, errors
        self.script = [answer(built, reply)]
        return super().stream(
            model=model,
            messages=messages,
            reasoning_effort=reasoning_effort,
            max_tokens=max_tokens,
            on_text=on_text,
        )


def _build(db, tenant, site):
    from app.site_builder.engine.calls import Run
    from app.site_builder.engine.events import CollectingEmitter

    model = FactAwareModel(script=[], provider="anthropic")
    sink = CollectingEmitter()
    run = Run(emit=sink, client_for=lambda _provider: model)
    out = build_bundle(build_brief(db, site, "A site for my bakery"), direction(), run)
    return out, model


def test_no_whatsapp_part_is_placed_without_a_number_and_the_reply_asks_for_it(
    pg_client, db_session
):
    tenant, _user, headers = new_tenant(db_session)
    site = db_session.get(Site, UUID(create_site(pg_client, headers)["id"]))
    out, model = _build(db_session, tenant, site)
    html = " ".join(s.html for p in out.bundle.pages for s in p.sections)
    assert "luran-whatsapp" not in html and "luran-form" in html
    assert "WhatsApp number" in out.reply
    assert '"whatsapp_linked": false' in model.calls[0]["messages"][-1]["content"]


def test_the_whatsapp_part_is_placed_once_a_number_is_linked(pg_client, db_session):
    tenant, _user, headers = new_tenant(db_session)
    site = db_session.get(Site, UUID(create_site(pg_client, headers)["id"]))
    connect(db_session, tenant)
    out, model = _build(db_session, tenant, site)
    html = " ".join(s.html for p in out.bundle.pages for s in p.sections)
    assert "luran-whatsapp" in html and "WhatsApp number" not in out.reply
    assert '"whatsapp_linked": true' in model.calls[0]["messages"][-1]["content"]


def test_the_design_guide_ties_each_part_to_its_fact():
    from app.site_builder.engine.prompts import design_guide

    guide = design_guide()
    for needle in (
        "`whatsapp_linked` is true",
        "`address_on_file` is true",
        "`hours` in the facts is not empty",
        "`reviews` in the facts lists some",
        "do NOT place its part",
    ):
        assert needle in guide, needle
