"""Writes the real response bodies the FE integration guide quotes for the sample-content publish confirmation
and the two new QA finding sentences (not collected by CI: the name does not start with `test_`). Run it
explicitly against a scratch Postgres:

    poetry run pytest tests/site_builder/capture_site_design_quality.py --no-cov -q

It drives the real FastAPI app (routing, auth, validation, the Postgres schema): a draft with sample
testimonials is published without confirmation (409, nothing published, the answer names the draft the list is for), then confirmed for an EARLIER draft after an edit (409 `sample_content_changed`), then confirmed with the id of the current draft (published), then replaced by a draft without samples (published again). The quality
check worker is NOT run: with the gate off the publish skips it, and the two new finding codes are
presented through the real `qa_findings.present` from a worker-shaped record (the worker's own report for
them has not been captured: see the verification table of the guide). Every value is a throwaway
placeholder; ids are replaced by labels. Captures land in
`docs/fe-integration-captures/site-design-quality/`.
"""

import json
import re
from pathlib import Path
from uuid import UUID

from app.db.models.site import VersionAuthor, VersionSource
from app.site_builder import qa_findings
from app.site_builder.service import SiteService
from tests.site_builder.bundle_helpers import bundle, page, section
from tests.site_builder.conftest import URL, create_site, new_tenant

OUT = (
    Path(__file__).resolve().parents[2] / "docs" / "fe-integration-captures" / "site-design-quality"
)
SAMPLE = (
    '<figure data-luran-sample="testimonial"><blockquote><p>Clear, friendly and easy to deal '
    "with.</p></blockquote><figcaption>Sample customer</figcaption></figure>"
)


def _doc(*sections):
    return bundle(pages=[page("/", [section(i, h) for i, h in sections])])


def _write(n: int, name: str, request: dict, status: int, body, refs: dict[str, str]) -> None:
    text = json.dumps(
        {"request": request, "response": {"status": status, "body": body}},
        indent=2,
        ensure_ascii=False,
    )
    for real, shown in refs.items():
        text = text.replace(real, shown)
    text = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<id>", text)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{n:02d}-{name}.json").write_text(text + "\n")


def test_capture_site_design_quality(pg_client, db_session):
    for old in OUT.glob("*.json"):
        old.unlink()
    tenant, _user, headers = new_tenant(db_session)
    site = create_site(pg_client, headers)
    svc = SiteService(db_session)
    sid = UUID(site["id"])
    svc.save_bundle_version(
        tenant.id,
        sid,
        _doc(
            ("home-hero", "<h1>Mama Nkechi Kitchen</h1>"),
            ("home-proof", "<h2>What people say</h2>" + SAMPLE * 3),
        ),
        author_type=VersionAuthor.AI,
        source=VersionSource.GENERATE,
        base_version_id=None,
    )
    db_session.commit()
    refs = {str(tenant.id): "<tenant id>", site["id"]: "<site id>"}
    path = f"{URL}/<site id>/publish"
    request = {"method": "POST", "path": path}

    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 409
    first = r.json()["draft_version_id"]
    refs[first] = "<draft version id 1>"
    _write(
        1, "publish-confirmation-required-sample-content", request, r.status_code, r.json(), refs
    )

    # The owner edits after looking at the list (a chat edit): the draft is a new version.
    svc.save_bundle_version(
        tenant.id,
        sid,
        _doc(
            ("home-hero", "<h1>Mama Nkechi Kitchen</h1>"),
            ("home-proof", "<h2>What people say</h2>" + SAMPLE * 4),
        ),
        author_type=VersionAuthor.AI,
        source=VersionSource.EDIT,
        base_version_id=UUID(first),
    )
    db_session.commit()
    stale_request = {"method": "POST", "path": f"{path}?confirm_samples=<draft version id 1>"}
    r = pg_client.post(f"{URL}/{site['id']}/publish?confirm_samples={first}", headers=headers)
    assert r.status_code == 409 and r.json()["code"] == "sample_content_changed"
    second = r.json()["draft_version_id"]
    assert second != first
    refs[second] = "<draft version id 2>"
    _write(5, "publish-confirmation-stale-draft", stale_request, r.status_code, r.json(), refs)

    confirm_request = {"method": "POST", "path": f"{path}?confirm_samples=<draft version id 2>"}
    r = pg_client.post(f"{URL}/{site['id']}/publish?confirm_samples={second}", headers=headers)
    assert r.status_code == 200
    body = r.json()
    keep = {
        "data": {
            k: body["data"][k] for k in ("status", "published_version_id") if k in body["data"]
        },
        "quality_check": body.get("quality_check"),
    }
    _write(2, "publish-confirmed-with-samples", confirm_request, r.status_code, keep, refs)

    svc.save_bundle_version(
        tenant.id,
        sid,
        _doc(("home-hero", "<h1>Mama Nkechi Kitchen</h1>"), ("home-story", "<h2>Our story</h2>")),
        author_type=VersionAuthor.USER,
        source=VersionSource.EDIT,
        base_version_id=svc.get(tenant.id, sid).draft_version_id,
    )
    db_session.commit()
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    body = r.json()
    keep = {
        "data": {
            k: body["data"][k] for k in ("status", "published_version_id") if k in body["data"]
        },
        "quality_check": body.get("quality_check"),
    }
    _write(3, "publish-ok-after-samples-removed", request, r.status_code, keep, refs)

    findings = [
        qa_findings.present(
            {
                "code": code,
                "severity": severity,
                "page": "/",
                "viewport": "phone",
                "message": "worker free text is never shown",
            }
        )
        for code, severity in (
            ("QA_MOBILE_NAV_MISSING", "error"),
            ("QA_SECTIONS_FEW", "warning"),
            ("QA_MOTION_IGNORES_REDUCED", "warning"),
            ("QA_MOTION_HIDES_CONTENT", "error"),
        )
    ]
    _write(
        4,
        "qa-findings-new-codes-presented",
        {"note": "qa_findings.present() on worker-shaped records; the worker was not run"},
        0,
        findings,
        refs,
    )
