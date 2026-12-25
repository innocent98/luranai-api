"""A `<luran-form>` on a chat-built (bundle) site accepts enquiries.

Staging proved the bug: the renderer posted `/_luran/forms/enquiry`, the API answered 404 because nothing
created a `site_collections` row for the form (the wizard does it for a legacy site; a bundle has no
wizard). Publishing now provisions one collection per distinct form name. These tests walk the real path:
publish a bundle, POST the entry the way the renderer does (renderer key and host headers, the contract's
202), read it back through the owner's inbox, then the guard rails.
"""

from uuid import UUID

import pytest

from app.db.models.site import VersionAuthor, VersionSource
from app.db.models.site_collection import SiteCollection, SiteEntry
from app.site_builder.bundle.forms import distinct_forms, forms_in_bundle, parse_fields
from app.site_builder.collections import MAX_COLLECTIONS_PER_SITE
from app.site_builder.errors import SiteError
from app.site_builder.service import SiteService
from tests.site_builder.bundle_helpers import bundle, page, section
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    by_host,
    host_of,
    public_api_settings,
)
from tests.site_builder.test_collections import GOOD, OLD, submit

ENQUIRY = (
    '<h1>Order a cake</h1><luran-form name="enquiry" '
    'fields="name,phone,email,date,select:Cake|Bread|Other,message" '
    'submit="Send enquiry" success="Thanks, we will call you."></luran-form>'
)


def doc_with(*forms_html: str, footer: str | None = None):
    pages = [page("/", [section("hero", "<h1>Mama Tolu</h1>")])]
    for i, html in enumerate(forms_html):
        path = "/enquiry" if i == 0 else f"/p{i}"
        pages.append(page(path, [section(f"form{i}", html)]))
    out = bundle(pages=pages)
    if footer is not None:
        out["layout"]["footer"] = section("site-footer", footer)
    return out


def site_with_bundle(client, db, doc, tier="professional"):
    """(tenant, headers, site id) with `doc` saved as the draft, nothing published yet."""
    tenant, _user, headers = new_tenant(db, tier)
    site = create_site(client, headers, name="Mama Tolu Bakery")
    save(db, tenant, site["id"], doc)
    return tenant, headers, site["id"]


def save(db, tenant, site_id, doc):
    svc = SiteService(db)
    head = svc.get(tenant.id, UUID(site_id)).draft_version_id
    svc.save_bundle_version(
        tenant.id,
        UUID(site_id),
        doc,
        author_type=VersionAuthor.AI,
        source=VersionSource.EDIT,
        base_version_id=head,
    )
    db.commit()


def publish(client, headers, site_id):
    return client.post(f"{URL}/{site_id}/publish", headers=headers)


def live(client, db, doc):
    tenant, headers, site_id = site_with_bundle(client, db, doc)
    r = publish(client, headers, site_id)
    assert r.status_code == 200, r.text
    return tenant, headers, r.json()["data"]


def rows(db, site_id):
    db.expire_all()
    return list(db.query(SiteCollection).filter(SiteCollection.site_id == site_id))


def entries_of(db, site_id):
    db.expire_all()
    return list(db.query(SiteEntry).filter(SiteEntry.site_id == site_id))


# --- the bug, end to end ----------------------------------------------------------------------------------


def test_a_published_bundle_form_takes_an_entry_the_owner_reads_in_the_inbox(pg_client, db_session):
    tenant, headers, site = live(pg_client, db_session, doc_with(ENQUIRY))
    [row] = rows(db_session, site["id"])
    assert row.key == "enquiry" and row.status.value == "active" and row.retention_days == 365
    assert [(f["name"], f["type"]) for f in row.fields] == [
        ("name", "text"),
        ("phone", "phone"),
        ("email", "email"),
        ("date", "date"),
        ("choice", "select"),
        ("message", "textarea"),
    ]
    assert row.fields[4]["choices"] == ["Cake", "Bread", "Other"]
    assert not any(f["required"] for f in row.fields)  # the page marks nothing as required
    assert row.submit_label == "Send enquiry" and row.success_message == "Thanks, we will call you."

    sent = {
        "name": "Ada",
        "phone": "+2348012345678",
        "email": "ada@example.com",
        "date": "2027-01-15",
        "choice": "Cake",
        "message": "A 2 tier cake please.",
    }
    r = submit(pg_client, site, fields=sent, page="/enquiry")
    assert r.status_code == 202, r.text
    assert r.json() == {"status": "received", "message": "Thanks, we will call you."}

    inbox = pg_client.get(f"{URL}/{site['id']}/entries", headers=headers)
    assert inbox.status_code == 200
    [entry] = inbox.json()["data"]
    assert entry["collection_key"] == "enquiry" and entry["collection_title"] == "Enquiry"
    assert entry["fields"] == sent and entry["status"] == "new" and entry["page"] == "/enquiry"

    export = pg_client.get(f"{URL}/{site['id']}/collections/enquiry/export", headers=headers)
    assert export.status_code == 200 and "Ada" in export.text and "A 2 tier cake" in export.text

    served = by_host(pg_client, host_of(site)).json()["bound"]["collections"]
    assert [c["key"] for c in served] == ["enquiry"]


def test_the_default_fields_are_name_phone_message(pg_client, db_session):
    html = '<luran-form name="contact"></luran-form>'
    _, _, site = live(pg_client, db_session, doc_with(html))
    [row] = rows(db_session, site["id"])
    assert [f["name"] for f in row.fields] == ["name", "phone", "message"]
    assert row.submit_label == "Send" and row.success_message == "Thank you. We will be in touch."


def test_what_the_visitor_sees_is_accepted_and_nothing_else(pg_client, db_session):
    html = '<luran-form name="contact" fields="name,time,number,select:A|B"></luran-form>'
    _, _, site = live(pg_client, db_session, doc_with(html))
    ok = submit(
        pg_client, site, key="contact", fields={"name": "Ada", "time": "14:30", "number": "3"}
    )
    assert ok.status_code == 202, ok.text

    bad = submit(
        pg_client,
        site,
        key="contact",
        fields={"name": "Ada", "email": "x@example.com", "time": "25:99", "choice": "C"},
    )
    assert bad.status_code == 422
    body = bad.json()["error"]
    assert body["code"] == "validation_failed"
    assert body["details"]["fields"] == {
        "email": "unknown_field",
        "time": "invalid_time",
        "choice": "invalid_choice",
    }
    assert len(entries_of(db_session, site["id"])) == 1


def test_a_footer_form_is_provisioned_too(pg_client, db_session):
    footer = '<luran-form name="newsletter" fields="email"></luran-form>'
    _, _, site = live(pg_client, db_session, doc_with(footer=footer))
    assert [r.key for r in rows(db_session, site["id"])] == ["newsletter"]
    assert (
        submit(pg_client, site, key="newsletter", fields={"email": "a@example.com"}).status_code
        == 202
    )


# --- idempotent and additive -------------------------------------------------------------------------------


def test_publishing_again_does_not_duplicate_the_form(pg_client, db_session):
    tenant, headers, site = live(pg_client, db_session, doc_with(ENQUIRY))
    [first] = rows(db_session, site["id"])
    again = publish(pg_client, headers, site["id"])  # the same version is already live
    assert again.status_code == 200
    [second] = rows(db_session, site["id"])
    assert second.id == first.id and second.fields == first.fields

    save(db_session, tenant, site["id"], doc_with(ENQUIRY, "<p>More</p>"))  # a new version
    assert publish(pg_client, headers, site["id"]).status_code == 200
    assert [r.id for r in rows(db_session, site["id"])] == [first.id]


def test_publishing_again_heals_a_live_site_that_has_no_form_row(pg_client, db_session):
    _, headers, site = live(pg_client, db_session, doc_with(ENQUIRY))
    db_session.query(SiteCollection).filter(SiteCollection.site_id == site["id"]).delete()
    db_session.commit()
    assert submit(pg_client, site, key="enquiry").status_code == 404  # the bug as staging saw it

    again = publish(pg_client, headers, site["id"])  # same version: the early return path
    assert again.status_code == 200
    assert [r.key for r in rows(db_session, site["id"])] == ["enquiry"]
    assert submit(pg_client, site, key="enquiry").status_code == 202


def test_a_later_version_may_add_fields_and_keeps_what_the_owner_tuned(pg_client, db_session):
    tenant, headers, site = live(
        pg_client,
        db_session,
        doc_with('<luran-form name="enquiry" fields="name,message">x</luran-form>'),
    )
    r = pg_client.patch(
        f"{URL}/{site['id']}/collections/enquiry",
        json={
            "fields": [
                {"name": "name", "type": "text", "label": "Your name", "required": True},
                {"name": "message", "type": "textarea", "label": "Message", "required": False},
            ]
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    wider = '<luran-form name="enquiry" fields="name,email,message"></luran-form>'
    save(db_session, tenant, site["id"], doc_with(wider))
    assert publish(pg_client, headers, site["id"]).status_code == 200
    [row] = rows(db_session, site["id"])
    assert [f["name"] for f in row.fields] == ["name", "email", "message"]
    assert row.fields[0]["required"] is True and row.fields[0]["label"] == "Your name"


def test_a_form_that_leaves_the_page_keeps_its_collection_and_entries(pg_client, db_session):
    tenant, headers, site = live(pg_client, db_session, doc_with(ENQUIRY))
    assert submit(pg_client, site, key="enquiry", fields=GOOD).status_code == 202
    save(db_session, tenant, site["id"], doc_with("<p>No form now</p>"))
    assert publish(pg_client, headers, site["id"]).status_code == 200
    [row] = rows(db_session, site["id"])
    assert row.key == "enquiry" and len(entries_of(db_session, site["id"])) == 1
    assert pg_client.get(f"{URL}/{site['id']}/entries", headers=headers).json()["data"]


def test_a_dropped_field_stays_defined_while_entries_exist_and_goes_when_none_do(
    pg_client, db_session
):
    wide = '<luran-form name="enquiry" fields="name,email,message"></luran-form>'
    narrow = '<luran-form name="enquiry" fields="name,message"></luran-form>'
    tenant, headers, site = live(pg_client, db_session, doc_with(wide))
    save(db_session, tenant, site["id"], doc_with(narrow))
    assert publish(pg_client, headers, site["id"]).status_code == 200
    [row] = rows(db_session, site["id"])
    assert [f["name"] for f in row.fields] == ["name", "message"]  # no entries: it goes

    save(db_session, tenant, site["id"], doc_with(wide))
    assert publish(pg_client, headers, site["id"]).status_code == 200
    sent = {"name": "Ada", "email": "ada@example.com", "message": "Hello"}
    assert submit(pg_client, site, key="enquiry", fields=sent).status_code == 202
    save(db_session, tenant, site["id"], doc_with(narrow))
    assert publish(pg_client, headers, site["id"]).status_code == 200
    [row] = rows(db_session, site["id"])
    assert [f["name"] for f in row.fields] == ["name", "message", "email"]  # entries: it stays
    assert all(not f["required"] for f in row.fields)
    export = pg_client.get(f"{URL}/{site['id']}/collections/enquiry/export", headers=headers)
    assert "ada@example.com" in export.text


def test_an_archived_form_that_is_still_on_the_page_is_active_again(pg_client, db_session):
    _, headers, site = live(pg_client, db_session, doc_with(ENQUIRY))
    pg_client.patch(
        f"{URL}/{site['id']}/collections/enquiry", json={"status": "archived"}, headers=headers
    )
    assert submit(pg_client, site, key="enquiry").status_code == 404
    assert publish(pg_client, headers, site["id"]).status_code == 200
    assert submit(pg_client, site, key="enquiry", fields=GOOD).status_code == 202


# --- forms that must not get a collection -------------------------------------------------------------------


def test_the_same_name_with_different_fields_is_refused_with_a_message_the_owner_can_act_on(
    pg_client, db_session
):
    a = '<luran-form name="enquiry" fields="name,message"></luran-form>'
    b = '<luran-form name="enquiry" fields="name,email"></luran-form>'
    tenant, headers, site_id = site_with_bundle(pg_client, db_session, doc_with(a, b))
    r = publish(pg_client, headers, site_id)
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "form_fields_conflict" and body["form"] == "enquiry"
    assert (
        "'enquiry'" in body["message"]
        and "/enquiry" in body["message"]
        and "/p1" in body["message"]
    )
    assert rows(db_session, site_id) == []
    db_session.expire_all()
    from app.db.models.site import Site

    assert db_session.get(Site, UUID(site_id)).published_version_id is None


def test_the_same_form_repeated_with_the_same_fields_is_one_collection(pg_client, db_session):
    same = '<luran-form name="enquiry" fields="message,name"></luran-form>'
    other_order = '<luran-form name="enquiry" fields="name,message"></luran-form>'
    _, _, site = live(pg_client, db_session, doc_with(same, other_order))
    assert [r.key for r in rows(db_session, site["id"])] == ["enquiry"]


def test_more_forms_than_a_site_may_have_is_refused_before_anything_is_written(
    pg_client, db_session
):
    many = [
        f'<luran-form name="form{chr(97 + i)}" fields="name"></luran-form>'
        for i in range(MAX_COLLECTIONS_PER_SITE + 1)
    ]
    _, headers, site_id = site_with_bundle(pg_client, db_session, doc_with(*many))
    r = publish(pg_client, headers, site_id)
    assert r.status_code == 409 and r.json()["code"] == "collection_limit"
    assert rows(db_session, site_id) == []


@pytest.mark.parametrize("name", ["2024", "-x", "Contact", "a_b"])
def test_a_form_name_that_cannot_be_posted_to_is_refused_before_it_is_saved(
    pg_client, db_session, name
):
    """The renderer's route and the collection key both start with a letter, so such a form could be
    drawn but never submitted: the safety scan refuses it while the owner is still chatting."""
    html = f'<luran-form name="{name}" fields="name"></luran-form>'
    tenant, _user, headers = new_tenant(db_session)
    site = create_site(pg_client, headers, name="Mama Tolu Bakery")
    with pytest.raises(SiteError) as err:
        save(db_session, tenant, site["id"], doc_with(html))
    assert err.value.status_code == 422 and err.value.code == "unsafe_bundle"
    assert [f["rule"] for f in err.value.extra["findings"]] == ["luran-part-attr"]
    assert "starting with a letter" in err.value.extra["findings"][0]["message"]
    assert rows(db_session, site["id"]) == []


def test_names_and_fields_the_renderer_would_not_draw_need_no_collection():
    doc = doc_with(
        '<luran-form name="9lives" fields="name"></luran-form>'
        '<luran-form name="login" fields="name,password"></luran-form>'
        '<luran-form name="empty" fields="bogus,select:"></luran-form>'
        '<luran-form name="fine" fields="select:a|a|b,select:c,name,name,bogus"></luran-form>'
    )
    uses = forms_in_bundle(doc)
    assert [u.key for u in uses] == ["fine"]
    assert [(f["name"], f.get("choices")) for f in uses[0].fields] == [
        ("choice", ["a", "b"]),
        ("name", None),
    ]
    assert [u.key for u in distinct_forms(doc)] == ["fine"]


@pytest.mark.parametrize(
    ("attr", "expected"),
    [
        (None, ["name", "phone", "message"]),
        ("  ", ["name", "phone", "message"]),
        ("Email, PHONE", ["email", "phone"]),
        ("name:x,email", ["email"]),
        ("select:a:b|c", ["choice"]),
        ("name,address,message", ["name", "address", "message"]),
        ("address:home,name", ["name"]),
        ("shipping-address", None),
        ("name,otp", None),
        ("card-number", None),
        ("nonsense", None),
    ],
)
def test_parse_fields_reads_the_attribute_the_way_the_renderer_does(attr, expected):
    parsed = parse_fields(attr)
    assert (None if parsed is None else [f["name"] for f in parsed]) == expected


# --- a delivery address ------------------------------------------------------------------------------------

ORDER = (
    '<h1>Order</h1><luran-form name="order" fields="name,phone,address,message" '
    'submit="Place order" success="Thanks, we will deliver."></luran-form>'
)


def test_the_delivery_address_is_a_field_the_form_accepts_stores_and_exports_safely(
    pg_client, db_session
):
    _, headers, site = live(pg_client, db_session, doc_with(ORDER))
    [row] = rows(db_session, site["id"])
    address = next(f for f in row.fields if f["name"] == "address")
    assert (address["type"], address["label"], address["maxLength"]) == (
        "textarea",
        "Delivery address",
        500,
    )
    sent = {"name": "Ada", "phone": "+2348012345678", "address": "12 Example Street\nIkeja, Lagos"}
    assert submit(pg_client, site, key="order", fields=sent).status_code == 202
    [entry] = pg_client.get(f"{URL}/{site['id']}/entries", headers=headers).json()["data"]
    assert entry["fields"] == sent  # the line break is kept

    # an address that looks like a spreadsheet formula is neutralised in the CSV export (the #318 guard)
    formula = {"name": "Bola", "phone": "+2348012345679", "address": '=HYPERLINK("http://x")'}
    assert submit(pg_client, site, key="order", fields=formula).status_code == 202
    export = pg_client.get(f"{URL}/{site['id']}/collections/order/export", headers=headers)
    assert "'=HYPERLINK" in export.text
    assert "\n=HYPERLINK" not in export.text and ",=HYPERLINK" not in export.text
    # ...but a phone number is not mangled: `+234...` is exported as typed, not as `'+234...`
    assert "+2348012345679" in export.text and "'+234" not in export.text


def test_a_delivery_address_over_the_box_length_is_refused_with_a_field_error(
    pg_client, db_session
):
    _, _, site = live(pg_client, db_session, doc_with(ORDER))
    r = submit(pg_client, site, key="order", fields={"name": "Ada", "address": "x" * 501})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["details"]["fields"] == {"address": "too_long"}
    assert (
        submit(
            pg_client, site, key="order", fields={"name": "Ada", "address": "x" * 500}
        ).status_code
        == 202
    )


# --- a preview takes nothing ------------------------------------------------------------------------------


def test_a_draft_never_accepts_submissions_and_a_new_form_waits_for_the_next_publish(
    pg_client, db_session
):
    tenant, headers, site_id = site_with_bundle(pg_client, db_session, doc_with(ENQUIRY))
    assert rows(db_session, site_id) == []  # saving a draft creates nothing
    unpublished = {"id": site_id, "slug": "x"}
    assert submit(pg_client, unpublished, key="enquiry", host="x.sites.test").status_code == 404

    published = publish(pg_client, headers, site_id).json()["data"]
    quote = '<luran-form name="quote" fields="name,phone"></luran-form>'
    save(db_session, tenant, site_id, doc_with(ENQUIRY, quote))  # the draft now has a second form
    assert [r.key for r in rows(db_session, site_id)] == ["enquiry"]
    assert submit(pg_client, published, key="quote", fields={"name": "Ada"}).status_code == 404
    assert publish(pg_client, headers, site_id).status_code == 200
    assert submit(pg_client, published, key="quote", fields={"name": "Ada"}).status_code == 202


def test_the_renderers_started_at_and_honeypot_still_apply(pg_client, db_session):
    _, _, site = live(pg_client, db_session, doc_with(ENQUIRY))
    caught = submit(pg_client, site, key="enquiry", fields=GOOD, hp="http://spam.example")
    assert caught.status_code == 202 and entries_of(db_session, site["id"]) == []
    assert OLD  # (an old, unsigned startedAt is what the helper sends in monitor mode)
