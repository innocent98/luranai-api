"""Captures for the gaps of `docs/fe-integration-guide-site-bundles.md` (not collected by CI).

    poetry run pytest tests/site_builder/capture_guide_gaps_c_bundles.py --no-cov -q -s

The real FastAPI app on Postgres. Forced state (said in each note): a stored version that breaks today's
rules is written straight to the table (nothing in the API can create one), a form row is deleted or a chat
key removed by hand. No model, no QA worker, no third party.
"""

from uuid import UUID

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.core.config import settings
from app.db.models.site import Site, SiteVersion, VersionAuthor, VersionSource
from app.db.models.site_collection import SiteCollection
from tests.site_builder.bundle_helpers import bundle, page, section
from tests.site_builder.capture_guide_gaps_c_common import Recorder
from tests.site_builder.conftest import URL, new_tenant
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture + helpers)
    by_host,
    host_of,
    public_api_settings,
    published_site,
)
from tests.site_builder.test_bundle_form_intake import (
    doc_with,
    live,
    publish,
    save,
    site_with_bundle,
)
from tests.site_builder.test_bundle_live_data import connect, doc_with_parts, profile
from tests.site_builder.test_bundle_live_data import live as live_parts
from tests.site_builder.test_collections import submit

P = "/api/v1/projects"
FORCED = "Forced state: the stored version that breaks today's rules was written straight to the database."


def stored(db, tenant, site_id, doc, number, *, head=True):
    """A version written past the save-time checks, as one stored under looser rules would be."""
    site = db.get(Site, UUID(site_id))
    row = SiteVersion(
        site_id=site.id,
        tenant_id=tenant.id,
        version_no=number,
        spec=None,
        bundle=doc,
        schema_version=1,
        spec_bytes=10,
        author_type=VersionAuthor.AI,
        source=VersionSource.EDIT,
        parent_version_id=site.draft_version_id,
    )
    db.add(row)
    db.flush()
    if head:
        site.draft_version_id = row.id
        site.last_version_no = number
    db.commit()
    return row


def unsafe_doc(db, tenant, site_id):
    doc = dict(db.get(SiteVersion, db.get(Site, UUID(site_id)).draft_version_id).bundle)
    doc["pages"] = [
        {
            **doc["pages"][0],
            "sections": [
                {"id": "hero", "html": '<img data-slot="bread" alt="x" onerror=alert(1)>'}
            ],
        }
    ]
    doc["js"] = "eval('x')"
    return doc


def invalid_doc(db, tenant, site_id):
    doc = dict(db.get(SiteVersion, db.get(Site, UUID(site_id)).draft_version_id).bundle)
    doc["pages"] = [
        {
            **doc["pages"][0],
            "sections": [
                {"id": "hero", "html": "<h1>a</h1>"},
                {"id": "hero", "html": "<h1>b</h1>"},
            ],
        }
    ]
    return doc


def fresh(client, db):
    tenant, headers, site_id = site_with_bundle(client, db, bundle())
    return tenant, headers, site_id


def test_bundle_errors(pg_client, db_session, monkeypatch):
    key = Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    monkeypatch.setattr(settings, "SITE_PREVIEW_PRIVATE_KEY", key.decode())  # a throwaway key
    cap = Recorder("site-bundle-errors")

    # publish and preview of a draft that no longer passes: 422 unsafe_bundle / invalid_bundle
    for n, (label, make) in enumerate((("unsafe", unsafe_doc), ("invalid", invalid_doc))):
        tenant, headers, sid = fresh(pg_client, db_session)
        stored(db_session, tenant, sid, make(db_session, tenant, sid), 50)
        cap.ref(sid, "<site id>")
        r = publish(pg_client, headers, sid)
        cap.save(
            f"gaps-0{n * 2 + 1}-publish-{label}-bundle",
            "POST",
            "/api/v1/sites/<site id>/publish",
            r,
            note=FORCED,
        )
        r = pg_client.post(f"{URL}/{sid}/preview-token", json={}, headers=headers)
        cap.save(
            f"gaps-0{n * 2 + 2}-preview-token-{label}-bundle",
            "POST",
            "/api/v1/sites/<site id>/preview-token",
            r,
            request={},
            note=FORCED,
        )

    # a form name that starts with a digit
    tenant, headers, sid = fresh(pg_client, db_session)
    doc = dict(db_session.get(SiteVersion, db_session.get(Site, UUID(sid)).draft_version_id).bundle)
    doc["pages"] = [
        {
            **doc["pages"][0],
            "sections": [
                {"id": "hero", "html": '<luran-form name="2024" fields="name"></luran-form>'}
            ],
        }
    ]
    stored(db_session, tenant, sid, doc, 50)
    cap.save(
        "gaps-05-publish-form-name-starts-with-digit",
        "POST",
        "/api/v1/sites/<site id>/publish",
        publish(pg_client, headers, sid),
        note=FORCED,
    )

    # restore of an old version that no longer passes: 422 version_not_restorable (both routes, both extras)
    for label, make, a, b in (
        ("findings", unsafe_doc, "06", "07"),
        ("errors", invalid_doc, "08", "09"),
    ):
        tenant, headers, sid = fresh(pg_client, db_session)
        old = stored(db_session, tenant, sid, make(db_session, tenant, sid), 50, head=False)
        r = pg_client.post(f"{P}/{sid}/versions/{old.id}/restore", headers=headers)
        cap.save(
            f"gaps-{a}-project-restore-not-restorable-{label}",
            "POST",
            "/api/v1/projects/<site id>/versions/<version id>/restore",
            r,
            note=FORCED,
        )
        r = pg_client.post(
            f"{URL}/{sid}/restore", json={"version_id": str(old.id)}, headers=headers
        )
        cap.save(
            f"gaps-{b}-site-restore-not-restorable-{label}",
            "POST",
            "/api/v1/sites/<site id>/restore",
            r,
            request={"version_id": "<version id>"},
            note=FORCED,
        )

    # undo onto a version that no longer passes, and a stale undo
    tenant, headers, sid = fresh(pg_client, db_session)
    stored(db_session, tenant, sid, unsafe_doc(db_session, tenant, sid), 50)
    save(db_session, tenant, sid, bundle(css="a{}"))  # its parent is now the bad version
    head = str(db_session.get(Site, UUID(sid)).draft_version_id)
    cap.ref(head, "<head version id>")
    r = pg_client.post(f"{URL}/{sid}/undo", json={"base_version_id": head}, headers=headers)
    cap.save(
        "gaps-10-undo-not-restorable",
        "POST",
        "/api/v1/sites/<site id>/undo",
        r,
        request={"base_version_id": head},
        note=FORCED,
    )
    stale = "00000000-0000-0000-0000-000000000000"
    r = pg_client.post(f"{URL}/{sid}/undo", json={"base_version_id": stale}, headers=headers)
    cap.save("gaps-11-undo-stale-draft", "POST", "/api/v1/sites/<site id>/undo", r, request={"base_version_id": "<an older version id>"},
             note="The one 409 that carries `current_version_id`: a stale undo or redo (`stale_draft`).")  # fmt: skip

    # a picture swap on a draft that no longer passes: a different 422 shape (no findings list)
    from app.utils.cloudinary_client import cloudinary_manager

    monkeypatch.setattr(
        cloudinary_manager,
        "upload_site_image",
        lambda data, t, s, **kw: (
            {
                "url": "https://res.cloudinary.com/example/image/upload/1.jpg",
                "public_id": "p1",
                "width": 40,
                "height": 30,
                "bytes": 100,
            },
            None,
        ),
    )
    from io import BytesIO

    from PIL import Image

    png = BytesIO()
    Image.new("RGB", (40, 30), "tan").save(png, "PNG")
    tenant, headers, sid = fresh(pg_client, db_session)
    up = pg_client.post(
        f"{P}/{sid}/uploads",
        files={"file": ("a.png", png.getvalue(), "image/png")},
        headers=headers,
    )
    assert up.status_code == 201, up.text
    doc = unsafe_doc(db_session, tenant, sid)
    doc["js"] = ""
    stored(db_session, tenant, sid, doc, 50)
    body = {"kind": "upload", "ref": up.json()["data"]["id"], "alt": "Bread"}
    r = pg_client.put(f"{P}/{sid}/slots/bread", json=body, headers=headers)
    cap.save("gaps-12-set-slot-unsafe-bundle", "PUT", "/api/v1/projects/<site id>/slots/bread", r, request={**body, "ref": "<upload id>"},
             note=FORCED + " Cloudinary is a fake.")  # fmt: skip


def test_public_payload_and_versions(pg_client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "SITE_PARTS_HASH", "abc123def456")  # a placeholder runtime pin
    cap = Recorder("site-bundle-live-data/gaps")
    keys = ("state", "schemaVersion", "spec", "bundle", "partsHash", "widget", "bound")

    def cut(r):
        body = r.json()
        out = {k: body[k] for k in keys}
        for k in ("spec", "bundle"):
            if isinstance(out[k], dict):
                out[k] = f"<the {k} document: {', '.join(sorted(out[k]))}>"
        return out

    note = "Answer cut to the keys shown; `spec`/`bundle` documents replaced by a marker. SITE_PARTS_HASH is a placeholder."
    tenant, headers, site = live(pg_client, db_session, bundle())
    r = by_host(pg_client, host_of(site))
    cap.save(
        "gaps-01-by-host-chat-built-site",
        "GET",
        "/api/v1/public/sites/by-host?host=mama-tolu.sites.test",
        r,
        body=cut(r),
        note=note,
    )
    *_, wizard = published_site(pg_client, db_session, name="Wizard Shop")
    r = by_host(pg_client, host_of(wizard))
    cap.save(
        "gaps-02-by-host-wizard-site",
        "GET",
        "/api/v1/public/sites/by-host?host=mama-tolu.sites.test",
        r,
        body=cut(r),
        note=note,
    )
    for i, path in enumerate((f"{URL}/{site['id']}/versions", f"{P}/{site['id']}/versions")):
        r = pg_client.get(path, headers=headers)
        cap.save(f"gaps-0{3 + i}-versions-after-publish-{'sites' if i == 0 else 'projects'}", "GET",
                 path.replace(site["id"], "<site id>"), r, note="Draft saved once, then published (the publish added the pinned system version).")  # fmt: skip


def test_forms_behaviour(pg_client, db_session):
    cap = Recorder("site-bundle-forms/gaps")

    def form(fields, name="enquiry"):
        return f'<luran-form name="{name}" fields="{fields}"></luran-form>'

    tenant, headers, site = live(pg_client, db_session, doc_with(form("name,phone")))
    sid = site["id"]
    cap.ref(sid, "<site id>")

    def forms(name, note):
        r = pg_client.get(f"{URL}/{sid}/collections", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        rows = body["data"] if isinstance(body, dict) else body
        cut = [
            {
                "key": c["key"],
                "status": c["status"],
                "fields": [f["name"] for f in c["fields"]],
                "entry_counts": c.get("entry_counts"),
            }
            for c in rows
        ]
        cap.save(name, "GET", "/api/v1/sites/<site id>/collections", r, body={"forms": cut},
                 note=note + " Each form cut to key, status, field names and entry_counts.")  # fmt: skip

    def republish(doc=None):
        if doc is not None:
            save(db_session, tenant, sid, doc)
        r = publish(pg_client, headers, sid)
        assert r.status_code == 200, r.text

    republish()
    forms("gaps-01-forms-after-republish", "Published twice: still one form.")
    db_session.query(SiteCollection).filter(SiteCollection.site_id == UUID(sid)).delete()
    db_session.commit()
    republish()
    forms(
        "gaps-02-forms-row-recreated",
        "The form's row was deleted by hand, then the site published again.",
    )
    republish(doc_with(form("name,phone,email")))
    forms("gaps-03-forms-field-added", "A later version added `email` to the form.")
    republish(doc_with(form("name,phone")))
    forms(
        "gaps-04-forms-field-dropped-no-entries",
        "`email` removed again while the form has no entries: the field is gone.",
    )
    republish(doc_with(form("name,phone,email")))
    r = submit(
        pg_client,
        {**site},
        fields={"name": "Ada Placeholder", "email": "ada@example.com"},
        key="enquiry",
        page="/enquiry",
    )
    assert r.status_code == 202, r.text
    republish(doc_with(form("name,phone")))
    forms(
        "gaps-05-forms-field-dropped-with-entries",
        "`email` removed from the page after an entry used it: the field is kept.",
    )
    r = pg_client.patch(
        f"{URL}/{sid}/collections/enquiry", json={"status": "archived"}, headers=headers
    )
    cap.save("gaps-06-archive-form", "PATCH", "/api/v1/sites/<site id>/collections/enquiry", r, request={"status": "archived"},
             body={"status": r.json()["data"]["status"]} if r.status_code == 200 else None)  # fmt: skip
    republish()
    forms(
        "gaps-07-forms-archived-reactivated",
        "Archived by the owner, then published with the form still on the page.",
    )
    republish(doc_with("<p>No form here.</p>"))
    forms(
        "gaps-08-forms-form-removed-from-pages", "The form left the pages: it and its entries stay."
    )

    # a form only in the draft, a never-published site, an unpublished site
    republish(doc_with(form("name,phone")))
    save(db_session, tenant, sid, doc_with(form("name,phone"), form("name", "booking")))
    r = submit(pg_client, site, fields={"name": "Ada"}, key="booking", page="/p1")
    cap.save(
        "gaps-09-submit-form-only-in-draft",
        "POST",
        "/api/v1/public/sites/<site id>/collections/booking/entries",
        r,
    )
    assert pg_client.post(f"{URL}/{sid}/unpublish", headers=headers).status_code == 200
    r = submit(pg_client, site, fields={"name": "Ada"}, key="enquiry", page="/enquiry")
    cap.save(
        "gaps-10-submit-unpublished-site",
        "POST",
        "/api/v1/public/sites/<site id>/collections/enquiry/entries",
        r,
    )
    _t, _h, draft_sid = site_with_bundle(pg_client, db_session, doc_with(form("name")))
    draft = {"id": draft_sid, "slug": db_session.get(Site, UUID(draft_sid)).slug}
    r = submit(pg_client, draft, fields={"name": "Ada"}, key="enquiry", page="/enquiry")
    cap.save(
        "gaps-11-submit-never-published-site",
        "POST",
        "/api/v1/public/sites/<site id>/collections/enquiry/entries",
        r,
    )


def test_live_data(pg_client, db_session):
    cap = Recorder("site-bundle-live-data/gaps")
    tenant, headers, site = live_parts(pg_client, db_session, doc_with_parts())
    body = {"business_address": "x" * 256}
    r = pg_client.put("/api/v1/tenant", json=body, headers=headers)
    shown = r.json()
    for err in shown.get("detail", []) if isinstance(shown.get("detail"), list) else []:
        err["input"] = "<256 characters>"
    cap.save("gaps-05-tenant-address-too-long", "PUT", "/api/v1/tenant", r, body=shown,
             request={"business_address": "<256 characters>"}, note="`detail[].input` (the text sent) replaced by a marker.")  # fmt: skip

    def widget_bound(r):
        b = r.json()
        return {k: b[k] for k in ("state", "widget", "bound")}

    row = db_session.get(Site, UUID(site["id"]))
    row.chat_key_id = None
    db_session.commit()
    r = by_host(pg_client, host_of(site))
    cap.save("gaps-06-by-host-chat-key-lost", "GET", "/api/v1/public/sites/by-host?host=mama-tolu.sites.test", r, body=widget_bound(r),
             note="Forced: the site's chat key link was removed by hand. Cut to state, widget, bound.")  # fmt: skip
    assert publish(pg_client, headers, site["id"]).status_code == 200
    r = by_host(pg_client, host_of(site))
    cap.save("gaps-07-by-host-after-republish-healed", "GET", "/api/v1/public/sites/by-host?host=mama-tolu.sites.test", r, body=widget_bound(r),
             note="The same site after publishing again: the chat key is back.")  # fmt: skip
    stranger, _, _ = new_tenant(db_session)
    connect(db_session, stranger, "2348100000009")
    profile(db_session, stranger, address="A different tenant's street")
    r = by_host(pg_client, host_of(site))
    cap.save("gaps-08-by-host-other-tenant-has-facts", "GET", "/api/v1/public/sites/by-host?host=mama-tolu.sites.test", r, body=widget_bound(r),
             note="Another tenant has a WhatsApp line and an address; this site's owner has none.")  # fmt: skip


def test_sample_confirmation_order(pg_client, db_session, monkeypatch):
    cap = Recorder("site-design-quality/gaps")
    html = "".join(
        f'<blockquote data-luran-sample="testimonial">Quote {i}</blockquote>' for i in range(3)
    )
    doc = bundle(pages=[page("/", [section("home-proof", html)])])
    tenant, headers, sid = site_with_bundle(pg_client, db_session, doc)
    key = Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    monkeypatch.setattr(settings, "SITE_PREVIEW_PRIVATE_KEY", key.decode())  # a throwaway key
    monkeypatch.setattr(settings, "SITE_QA_GATE", "enforce")
    monkeypatch.setattr(settings, "SITE_QA_URL", "http://127.0.0.1:1")
    monkeypatch.setattr(settings, "SITE_QA_TOKEN", "q" * 32)
    draft = str(db_session.get(Site, UUID(sid)).draft_version_id)
    cap.ref(draft, "<draft version id>")
    cap.ref(sid, "<site id>")
    note = "The quality check is ON and its worker unreachable: the sample question is still answered first (no 503)."
    r = publish(pg_client, headers, sid)
    cap.save(
        "gaps-01-sample-409-before-quality-check",
        "POST",
        "/api/v1/sites/<site id>/publish",
        r,
        note=note,
    )
    r = pg_client.post(f"{URL}/{sid}/publish?confirm_samples=true", headers=headers)
    cap.save("gaps-02-confirm-samples-true", "POST", "/api/v1/sites/<site id>/publish?confirm_samples=true", r,
             note="`true` is not a draft id: the step-1 answer again.")  # fmt: skip
    r = pg_client.post(f"{URL}/{sid}/publish?confirm_samples={draft}", headers=headers)
    cap.save("gaps-03-confirmed-then-quality-check-unreachable", "POST",
             "/api/v1/sites/<site id>/publish?confirm_samples=<draft version id>", r,
             note="Confirmed: only now is the (unreachable) quality check asked.")  # fmt: skip


def test_redo_stale(pg_client, db_session):
    cap = Recorder("site-bundle-errors")
    tenant, headers, sid = fresh(pg_client, db_session)
    save(db_session, tenant, sid, bundle(css="a{}"))
    cap.ref(str(db_session.get(Site, UUID(sid)).draft_version_id), "<head version id>")
    stale = "00000000-0000-0000-0000-000000000000"
    r = pg_client.post(
        f"{URL}/{sid}/redo", json={"base_version_id": stale, "version_id": stale}, headers=headers
    )
    cap.save("gaps-13-redo-stale-draft", "POST", "/api/v1/sites/<site id>/redo", r,
             request={"base_version_id": "<an older version id>", "version_id": "<version id>"})  # fmt: skip
