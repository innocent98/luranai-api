"""The publish-time QA gate on BUNDLE sites (stream S7 T2): the worker's findings become the publish decision.

Three layers, none touching the network (the worker is an `httpx.MockTransport` that replays the
worker's REAL reports, `fixtures/qa_worker/bundle-seeded-*.json`, copied from luran-sites
`docs/evidence/bundle-qa/`):

* the mapping (`qa_findings`): copy per code, no echo of the worker's free text, severity from the worker
  for a code we do not know;
* the client + `require_pass`: error blocks (422 `qa_blocked`), warnings pass and are returned, a worker
  that is down answers 503 `qa_unavailable` (retryable), never a pass;
* the endpoint `POST /sites/{id}/publish` on a real bundle draft: the `quality_check` slot, tenant scoping.
"""

import json
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.core.config import settings
from app.db.models.site import Site, VersionAuthor, VersionSource
from app.schemas import site_chat as models
from app.site_builder import qa, qa_findings
from app.site_builder.errors import SiteError
from app.site_builder.qa import HttpQaGate
from app.site_builder.service import SiteService
from tests.site_builder.bundle_helpers import bundle
from tests.site_builder.conftest import URL, create_site, new_tenant

REPORTS = Path(__file__).parent / "fixtures" / "qa_worker"
TOKEN = "s3cr3t-" + "q" * 40
BASE = "https://qa.internal.example.test"


def real(name: str) -> dict:
    return json.loads((REPORTS / f"bundle-seeded-{name}.json").read_text())


@pytest.fixture(autouse=True)
def _gate_env(monkeypatch):
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    monkeypatch.setattr(settings, "SITE_PREVIEW_PRIVATE_KEY", pem)
    monkeypatch.setattr(settings, "SITE_PREVIEW_KEY_ID", "k-test")
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "luran.site")
    monkeypatch.setattr(settings, "SITE_QA_GATE", "enforce")
    qa.set_gate(None)
    yield
    qa.set_gate(None)


class Worker:
    def __init__(self, *script):
        self.script = list(script)
        self.requests: list[httpx.Request] = []

    def __call__(self, request):
        self.requests.append(request)
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, Exception):
            raise item
        status, body = item
        return httpx.Response(status, json=body)


def worker_gate(*script, **kw):
    w = Worker(*script)
    return w, HttpQaGate(
        base_url=BASE, token=TOKEN, transport=httpx.MockTransport(w), sleep=lambda s: None, **kw
    )


def refused(gate) -> SiteError:
    qa.set_gate(gate)
    with pytest.raises(SiteError) as err:
        qa.require_pass(site_id=uuid4(), slug="glow-salon", version_id=uuid4())
    return err.value


def passed(gate):
    qa.set_gate(gate)
    return qa.require_pass(site_id=uuid4(), slug="glow-salon", version_id=uuid4())


# --- the mapping: copy per code, never the worker's free text --------------------------------------


def test_a_csp_violation_blocks_and_says_why_in_plain_english():
    _, gate = worker_gate((200, real("csp")))
    err = refused(gate)
    assert err.status_code == 422 and err.code == "qa_blocked"
    codes = {f["code"] for f in err.extra["findings"]}
    assert "QA_CSP_VIOLATION" in codes
    csp = next(f for f in err.extra["findings"] if f["code"] == "QA_CSP_VIOLATION")
    assert csp["severity"] == "error"
    assert "blocked for your visitors' safety" in csp["message"]


def test_the_422_names_the_page_and_the_element_for_an_overflow():
    _, gate = worker_gate((200, real("overflow")))
    err = refused(gate)
    overflow = next(f for f in err.extra["findings"] if f["code"] == "QA_OVERFLOW_X")
    assert overflow["page"] == "/"  # the worker's "" is the home page; the owner sees a path
    assert overflow["section_id"] == "promo"
    assert overflow["element"] == "section#promo > div.wrap > div.promo-banner"
    assert "sideways" in overflow["message"]


def test_inner_pages_are_paths_and_the_same_problem_on_many_pages_is_listed_per_page():
    _, gate = worker_gate((200, real("csp")))
    err = refused(gate)
    pages = {f["page"] for f in err.extra["findings"] if f["code"] == "QA_CSP_VIOLATION"}
    assert pages == {"/", "/menu", "/visit"}
    # two blocked loads on the home page read the same to the owner: listed once
    home = [
        f for f in err.extra["findings"] if f["code"] == "QA_CSP_VIOLATION" and f["page"] == "/"
    ]
    assert len(home) == 1


def test_errors_come_before_warnings_in_the_422():
    findings = [
        {"code": "QA_TAP_TARGET_SMALL", "severity": "warning", "message": "m", "page": ""},
        {"code": "QA_LINK_BROKEN", "severity": "error", "message": "m", "page": ""},
    ]
    body = _report(findings, blocked=True)
    err = refused(worker_gate((200, body))[1])
    assert [f["severity"] for f in err.extra["findings"]] == ["error", "warning"]


def test_warnings_alone_do_not_block_and_are_returned_as_warnings():
    """The worker's real report for a site with an unfilled picture spot: blocked false, one warning."""
    report = real("unfilled-slot")
    assert report["blocked"] is False and report["summary"]["errors"] == 0
    verdict = passed(worker_gate((200, report))[1])
    assert verdict is not None and verdict.status == "passed" and verdict.errors == 0
    view = qa_findings.quality_check(verdict)
    assert view["status"] == "passed" and view["errors"] == 0 and view["warnings"] == 1
    assert [f["code"] for f in view["findings"]] == [
        "QA_UNFILLED_IMAGE_SLOT"
    ]  # the 2 axe infos are not listed
    slot = view["findings"][0]
    assert slot["severity"] == "warning" and slot["page"] == "/"
    assert slot["section_id"] == "chef"
    assert slot["element"] == "section#chef > div.wrap > div.chef-card > img"
    assert "photo" in slot["message"]
    assert "chef-portrait" not in json.dumps(
        view
    )  # the worker's text (it names the slot) is not echoed


def test_an_unknown_error_code_blocks_by_the_severity_the_worker_gave():
    findings = [{"code": "QA_BRAND_NEW_THING", "severity": "error", "message": "x", "page": "faq"}]
    err = refused(worker_gate((200, _report(findings, blocked=True)))[1])
    f = err.extra["findings"][0]
    assert f["code"] == "QA_BRAND_NEW_THING" and f["severity"] == "error" and f["page"] == "/faq"
    assert f["message"]  # a generic sentence, never empty and never the worker's text


def test_an_unknown_warning_code_does_not_block():
    findings = [{"code": "QA_BRAND_NEW_THING", "severity": "warning", "message": "x", "page": ""}]
    verdict = passed(worker_gate((200, _report(findings, blocked=False)))[1])
    view = qa_findings.quality_check(verdict)
    assert view["warnings"] == 1 and view["findings"][0]["code"] == "QA_BRAND_NEW_THING"


def test_a_severity_word_we_do_not_know_is_a_warning_and_never_blocks_by_itself():
    findings = [{"code": "QA_LINK_BROKEN", "severity": "critical", "message": "x", "page": ""}]
    view = qa_findings.quality_check(
        passed(worker_gate((200, _report(findings, blocked=False)))[1])
    )
    assert [f["severity"] for f in view["findings"]] == ["warning"]


def test_axe_rule_codes_have_their_own_sentence():
    findings = [{"code": "QA_A11Y_LABEL", "severity": "warning", "message": "x", "page": ""}]
    view = qa_findings.quality_check(
        passed(worker_gate((200, _report(findings, blocked=False)))[1])
    )
    assert "accessib" in view["findings"][0]["message"].lower()


def test_info_findings_are_not_listed_and_do_not_count():
    findings = [{"code": "QA_PERF_DOM", "severity": "info", "message": "x", "page": ""}]
    view = qa_findings.quality_check(
        passed(worker_gate((200, _report(findings, blocked=False)))[1])
    )
    assert view["findings"] == [] and view["warnings"] == 0


def test_a_worker_that_says_blocked_without_an_error_finding_still_blocks():
    err = refused(worker_gate((200, _report([], blocked=True)))[1])
    assert err.code == "qa_blocked"


def test_a_checked_page_cap_is_said_not_hidden():
    """A bundle can have 12 pages; the gate checks at most 6. A report that reached the cap says so."""
    body = _report([], blocked=False)
    body["viewports"] = [
        {"viewport": {"width": 360}, "pages": [{"slug": f"p{i}"} for i in range(qa.MAX_PAGES)]}
    ]
    view = qa_findings.quality_check(passed(worker_gate((200, body))[1]))
    assert any(str(qa.MAX_PAGES) in line and "page" in line for line in view["not_verified"])


# --- nothing the worker typed comes back to the owner ----------------------------------------------

HOSTILE = [
    {
        "code": "QA_TEXT_OFFSCREEN",
        "severity": "error",
        "message": 'Text runs past the edge: "call Ada on 08031234567 ada@example.com <b>x</b>".',
        "page": "",
        "sectionId": "promo",
        "selector": "section#promo > p",
        "detail": {"text": "ada@example.com 08031234567", "html": "<script>alert(1)</script>"},
    },
    {
        "code": "QA_LINK_BROKEN",
        "severity": "error",
        "message": 'A link to "https://example.com/?pt=eyJhbGciOiJFZERTQSJ9.abcdefghij.sig" returns 404.',
        "page": "<img src=x onerror=alert(1)>",
        "sectionId": "<script>",
        "selector": 'a[href="mailto:ada@example.com"]',
    },
    {
        "code": "QA_X_UNKNOWN",
        "severity": "error",
        "message": "<b>Dear Ada</b> 08031234567",
        "page": "",
    },
]


def test_no_worker_text_html_or_contact_detail_reaches_the_422():
    err = refused(worker_gate((200, _report(HOSTILE, blocked=True)))[1])
    text = json.dumps(err.body())
    for leak in (
        "ada@example.com",
        "08031234567",
        "<b>",
        "<script",
        "<img",
        "onerror",
        "eyJ",
        "Dear Ada",
    ):
        assert leak not in text, leak
    assert "detail" not in text and "selector" not in text.replace("element", "")


def test_a_selector_with_attribute_text_is_dropped_but_a_plain_one_is_kept():
    err = refused(worker_gate((200, _report(HOSTILE, blocked=True)))[1])
    by_code = {f["code"]: f for f in err.extra["findings"]}
    assert by_code["QA_TEXT_OFFSCREEN"]["element"] == "section#promo > p"
    assert "element" not in by_code["QA_LINK_BROKEN"]
    assert "section_id" not in by_code["QA_LINK_BROKEN"]  # `<script>` is not a section id
    assert by_code["QA_LINK_BROKEN"]["page"] == "/"  # an impossible page name falls back to home


# --- the worker is down: fail closed, retryable -----------------------------------------------------


@pytest.mark.parametrize(
    "script",
    [
        [httpx.ReadTimeout("slow")],
        [httpx.ConnectError("refused")],
        [(503, {"error": "busy"})],
        [(502, {"error": "preview_unavailable", "reason": "x"})],
        [(401, {"error": "unauthorized"})],
        [(200, {"not": "a report"})],
    ],
    ids=["timeout", "refused", "503", "preview_unavailable", "401", "garbage"],
)
def test_a_worker_that_cannot_answer_refuses_the_publish_retryably(script):
    err = refused(worker_gate(*script)[1])
    assert err.status_code == 503 and err.code == "qa_unavailable"
    assert err.extra["retryable"] is True
    assert err.extra["retry_after_seconds"] > 0
    assert err.headers and err.headers["Retry-After"] == str(err.extra["retry_after_seconds"])
    assert "not published" in err.message


def test_a_blocked_verdict_is_not_retryable():
    err = refused(worker_gate((200, real("csp")))[1])
    assert err.extra.get("retryable") is None or err.extra["retryable"] is False


# --- the gate off: nothing is consulted --------------------------------------------------------------


def test_gate_off_runs_no_check_and_the_slot_says_so(monkeypatch):
    monkeypatch.setattr(settings, "SITE_QA_GATE", "off")
    w, gate = worker_gate((200, real("csp")))
    qa.set_gate(gate)
    assert qa.require_pass(site_id=uuid4(), slug="s", version_id=uuid4()) is None
    assert w.requests == []
    assert qa_findings.quality_check(None) == {
        "status": "not_run",
        "errors": 0,
        "warnings": 0,
        "findings": [],
        "not_verified": [],
    }


# --- the endpoint on a real bundle draft ------------------------------------------------------------


def _report(findings, *, blocked):
    return {
        "id": "qa-test",
        "target": "https://glow.luran.site",
        "blocked": blocked,
        "summary": {
            "errors": sum(f["severity"] == "error" for f in findings),
            "warnings": sum(f["severity"] == "warning" for f in findings),
            "info": sum(f["severity"] == "info" for f in findings),
        },
        "findings": findings,
        "notVerified": ["External links were not probed (only internal links and anchors)."],
    }


def _bundle_site(pg_client, db_session, tenant_headers=None, name="Mama Nkechi Kitchen"):
    tenant, user, headers = tenant_headers or new_tenant(db_session)
    site = create_site(pg_client, headers, name=name)
    version = SiteService(db_session).save_bundle_version(
        tenant.id,
        UUID(site["id"]),
        bundle(),
        author_type=VersionAuthor.AI,
        source=VersionSource.GENERATE,
        base_version_id=None,
    )
    db_session.commit()
    return tenant, headers, site, version


def test_publishing_a_bundle_draft_asks_the_worker_for_that_exact_draft(pg_client, db_session):
    tenant, headers, site, version = _bundle_site(pg_client, db_session)
    w, gate = worker_gate((200, real("unfilled-slot")))
    qa.set_gate(gate)
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 200, r.text
    assert len(w.requests) == 1
    sent = json.loads(w.requests[0].content)
    assert f"{site['slug']}." in sent["renderUrl"] and "preview=1" in sent["renderUrl"]
    assert json.loads(w.requests[0].content)["maxPages"] == qa.MAX_PAGES
    claims = _claims(sent["renderUrl"])
    assert claims["sub"] == site["id"] and claims["ver"] == str(version.id)


def _claims(render_url):
    import jwt as pyjwt

    token = render_url.split("pt=")[1]
    return pyjwt.decode(token, options={"verify_signature": False})


def test_a_publish_with_warnings_goes_live_and_returns_them(pg_client, db_session):
    _, headers, site, _ = _bundle_site(pg_client, db_session)
    qa.set_gate(worker_gate((200, real("unfilled-slot")))[1])
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    models.PublishResult.model_validate(body)  # the shape the contract promises the dashboard
    assert body["data"]["status"] == "published"
    check = body["quality_check"]
    assert check["status"] == "passed" and check["errors"] == 0 and check["warnings"] == 1
    assert check["findings"][0]["code"] == "QA_UNFILLED_IMAGE_SLOT"
    assert check["findings"][0]["page"] == "/"
    assert "quality_check" not in body["data"]  # a sibling of `data`, not a field of the site


def test_a_publish_blocked_by_csp_publishes_nothing(pg_client, db_session):
    _, headers, site, _ = _bundle_site(pg_client, db_session)
    qa.set_gate(worker_gate((200, real("csp")))[1])
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 422, r.text
    body = r.json()
    models.QaBlockedBody.model_validate(body)
    assert body["code"] == "qa_blocked"
    assert "QA_CSP_VIOLATION" in {f["code"] for f in body["findings"]}
    row = db_session.get(Site, UUID(site["id"]))
    assert row.published_version_id is None and row.status.value == "draft"


def test_an_unreachable_worker_publishes_nothing_and_says_retry(pg_client, db_session):
    _, headers, site, _ = _bundle_site(pg_client, db_session)
    qa.set_gate(worker_gate(httpx.ConnectError("down"))[1])
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 503, r.text
    models.QaUnavailableBody.model_validate(r.json())
    assert r.json()["code"] == "qa_unavailable" and r.json()["retryable"] is True
    assert r.headers["Retry-After"] == str(r.json()["retry_after_seconds"])
    assert db_session.get(Site, UUID(site["id"])).published_version_id is None


def test_gate_off_publish_carries_a_not_run_slot(pg_client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "SITE_QA_GATE", "off")
    _, headers, site, _ = _bundle_site(pg_client, db_session)
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 200, r.text
    models.PublishResult.model_validate(r.json())
    assert r.json()["quality_check"]["status"] == "not_run"


def test_another_tenants_site_is_a_404_and_the_worker_is_never_called(pg_client, db_session):
    _, _, site, _ = _bundle_site(pg_client, db_session, name="Tenant A shop")
    _, _, other_headers = new_tenant(db_session)
    w, gate = worker_gate((200, real("csp")))
    qa.set_gate(gate)
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=other_headers)
    assert r.status_code == 404 and r.json()["code"] == "site_not_found"
    assert w.requests == []


def test_the_worker_is_only_ever_pointed_at_the_tenants_own_site(pg_client, db_session):
    """Two tenants, two sites: each publish renders its own slug and its own version."""
    _, headers_a, site_a, ver_a = _bundle_site(pg_client, db_session, name="Alpha shop")
    _, headers_b, site_b, ver_b = _bundle_site(pg_client, db_session, name="Beta shop")
    w, gate = worker_gate((200, real("unfilled-slot")))
    qa.set_gate(gate)
    assert pg_client.post(f"{URL}/{site_a['id']}/publish", headers=headers_a).status_code == 200
    assert pg_client.post(f"{URL}/{site_b['id']}/publish", headers=headers_b).status_code == 200
    seen = [_claims(json.loads(req.content)["renderUrl"]) for req in w.requests]
    assert [(c["sub"], c["ver"]) for c in seen] == [
        (site_a["id"], str(ver_a.id)),
        (site_b["id"], str(ver_b.id)),
    ]
