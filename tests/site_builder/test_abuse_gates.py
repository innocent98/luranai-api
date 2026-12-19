"""B5 abuse gates: the brand/impersonation check, the account-state gate, the publish-time QA hook,
the publish caps and the "report this site" flow."""

from uuid import UUID

import pytest

from app.core.config import settings
from app.db.models.site import ReportReason, ReportStatus, Site, SiteReport
from app.db.models.tenant import TenantStatus
from app.db.models.user import DeletionStatus, User
from app.site_builder import brands, qa, slugs
from app.site_builder.qa import QaVerdict
from tests.site_builder.conftest import URL, create_site, new_tenant, spec
from tests.site_builder.public_helpers import (  # noqa: F401 - fixture
    add_draft,
    host_of,
    public_api_settings,
    published_site,
)
from tests.site_builder.sb_fixtures import raw_brief

ADMIN = "/api/v1/platform/site-builder"
REPORTS = "/api/v1/public/site-reports"


# --- the brand matcher ---------------------------------------------------------------------------

LOOKALIKES = [
    "mypaypal", "paypa1", "PayPal Login", "gtbankng", "GTBank Nigeria", "pаypal",  # Cyrillic а
    "P.a.y.p.a.l", "paystak", "Pay-Stack", "Zenith Bank Loans", "FIRS Tax Refund", "UBA Loans",
    "mtn promo", "Apple Support", "my-g00gle", "fl00tterwave", "firstbank-ng", "Access Bank",
    "w h a t s a p p", "gttbank", "MTN Nigeria", "Visa Verification",
]  # fmt: skip
HONEST = [
    "Mama Nkechi Kitchen", "Apple Tree Bakery", "Glow Beauty Lounge", "Visa Tours and Travel",
    "Sterling Silver Jewels", "Pineapple Farm", "Amina Hair & Nails", "First Choice Bakery",
    "Union Street Cafe", "Access Plumbing", "Zenith Photography", "Gloria Fashions",
    "Mtn Hiking Club Abuja", "Stripe Pattern Tailors", "Wisdom Tutors", "Carbonara House",
    "Paystation Games", "Paypoint Hardware", "Western Foods", "Lagos Braids Studio",
]  # fmt: skip


@pytest.mark.parametrize("text", LOOKALIKES)
def test_look_alikes_of_well_known_brands_are_found(text):
    assert brands.find(text, lead=True) or brands.unsafe_text(text), text


@pytest.mark.parametrize("text", HONEST)
def test_ordinary_business_names_pass(text):
    assert brands.find(text, lead=True) == [], (text, brands.find(text, lead=True))


def test_the_matcher_is_bounded_and_ignores_non_text():
    assert brands.find(None) == [] and brands.find("") == [] and brands.find(5) == []  # type: ignore[arg-type]
    assert brands.find("a" * 100_000) == []  # long input is cut, not scanned


def test_slugs_use_the_fuzzy_check_too():
    for slug in ("mypaypal", "paypa1-login", "gtbankng", "firs-tax-refund"):
        assert slugs.validate_slug(slug) == "reserved", slug
    for slug in ("mama-nkechi-kitchen", "pineapple-farm", "glow-beauty"):
        assert slugs.validate_slug(slug) is None, slug


def test_a_vetted_tenant_is_exempt(monkeypatch):
    tid = "11111111-1111-1111-1111-111111111111"
    assert brands.check_fields({"name": "Kuda Bank Online"}, tid)
    monkeypatch.setattr(settings, "SITE_BRAND_EXEMPT_TENANTS", f"x, {tid}")
    assert brands.check_fields({"name": "Kuda Bank Online"}, tid) == []
    assert brands.check_fields({"name": "Kuda Bank Online"}, "22222222-2222-2222-2222-222222222222")


# --- generation and publish ----------------------------------------------------------------------


def _brief_named(name: str) -> dict:
    brief = raw_brief("glow-salon")
    brief["business"]["name"] = name
    return brief


def test_generation_refuses_an_impersonating_business_name(pg_client, db_session, monkeypatch):
    from app.site_builder import jobs

    async def no_queue(job_id):  # pragma: no cover - must not be reached
        raise AssertionError("a refused brief must not be queued")

    monkeypatch.setattr(jobs, "enqueue_generation", no_queue)
    _, _, headers = new_tenant(db_session)
    site = create_site(pg_client, headers, name="Glow Beauty Lounge")
    r = pg_client.post(
        f"{URL}/{site['id']}/generate",
        json={"brief": _brief_named("PayPal Nigeria Support")},
        headers={**headers, "Idempotency-Key": "brand-0001"},
    )
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "brand_not_allowed" and body["where"] == ["business name"]
    assert "paypal" in body["message"]


def test_publish_refuses_a_site_that_poses_as_a_brand(pg_client, db_session):
    tenant, _, headers = new_tenant(db_session)
    site = create_site(pg_client, headers, name="My Shop")
    meta = {**spec()["meta"], "name": "GTBank Online Loans"}
    add_draft(db_session, tenant, site["id"], meta=meta)
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "brand_not_allowed" and r.json()["where"] == ["site name"]
    row = db_session.get(Site, UUID(site["id"]))
    assert row.published_version_id is None  # nothing went live


def test_publish_allows_a_brand_mentioned_in_the_body(pg_client, db_session):
    base = spec()
    meta = {
        **base["meta"],
        "description": "We accept Paystack and Flutterwave. Not affiliated with them.",
    }
    _, _, _, site = published_site(pg_client, db_session, meta=meta)
    assert site["status"] == "published"


def test_running_copy_needs_a_trust_word_beside_the_brand(pg_client, db_session):
    assert brands.find("Pay with Paystack") == []
    assert brands.find("Official Paystack Support") == ["paystack"]
    assert brands.find("Pay by bank transfer, Paystack or Flutterwave") == []
    tenant, _, headers = new_tenant(db_session)
    site = create_site(pg_client, headers, name="My Shop")
    meta = {**spec()["meta"], "tagline": "Official GTBank customer care line"}
    add_draft(db_session, tenant, site["id"], meta=meta)
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 422 and r.json()["where"] == ["tagline"], r.text


def test_publish_lets_a_vetted_tenant_use_a_brand_name(pg_client, db_session, monkeypatch):
    tenant, _, headers = new_tenant(db_session)
    monkeypatch.setattr(settings, "SITE_BRAND_EXEMPT_TENANTS", str(tenant.id))
    site = create_site(pg_client, headers, name="My Shop")
    meta = {**spec()["meta"], "name": "Kuda Agent Abuja"}
    add_draft(db_session, tenant, site["id"], meta=meta)
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200


# --- account state -------------------------------------------------------------------------------


def _ready(pg_client, db_session):
    tenant, user, headers = new_tenant(db_session)
    site = create_site(pg_client, headers, name="Mama Nkechi Kitchen")
    add_draft(db_session, tenant, site["id"])
    return tenant, user, headers, site


@pytest.mark.parametrize("state", [TenantStatus.SUSPENDED, TenantStatus.INACTIVE])
def test_a_tenant_that_is_not_active_cannot_publish(pg_client, db_session, state):
    tenant, _, headers, site = _ready(pg_client, db_session)
    tenant.status = state
    db_session.commit()
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 403 and r.json()["code"] == "account_not_active", r.text


def test_a_user_mid_deletion_or_deactivated_cannot_publish(pg_client, db_session):
    tenant, user, headers, site = _ready(pg_client, db_session)
    row = db_session.get(User, user.id)
    row.deletion_status = DeletionStatus.GRACE
    db_session.commit()
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 403
    row.deletion_status = DeletionStatus.ACTIVE
    row.is_active = False
    db_session.commit()
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 403
    row.is_active = True
    db_session.commit()
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200


def test_an_invited_team_member_cannot_publish(pg_client, db_session):
    from app.db.models.user import UserRole
    from tests.entitlements.helpers import make_user

    tenant, _, headers, site = _ready(pg_client, db_session)
    for role in (UserRole.SUPPORT_AGENT, UserRole.VIEWER):  # the only roles an invite can create
        _, invited = make_user(db_session, tenant, role)
        assert pg_client.post(f"{URL}/{site['id']}/publish", headers=invited).status_code == 403


# --- the QA gate ---------------------------------------------------------------------------------


class FakeGate:
    def __init__(self, verdict=None, boom=False):
        self.verdict = verdict or QaVerdict("passed")
        self.boom = boom
        self.calls = []

    def check(self, *, site_id, slug, version_id):
        self.calls.append((site_id, slug, version_id))
        if self.boom:
            raise RuntimeError("worker exploded")
        return self.verdict


@pytest.fixture
def gate(monkeypatch):
    monkeypatch.setattr(settings, "SITE_QA_GATE", "enforce")
    fake = FakeGate()
    qa.set_gate(fake)
    yield fake
    qa.set_gate(None)


def test_the_gate_is_off_by_default_and_publish_works(pg_client, db_session):
    assert settings.SITE_QA_GATE == "off"
    assert published_site(pg_client, db_session)[3]["status"] == "published"


def test_a_passing_verdict_lets_the_site_go_live_and_sees_the_draft(pg_client, db_session, gate):
    tenant, _, headers, site = _ready(pg_client, db_session)
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 200, r.text
    draft = db_session.get(Site, UUID(site["id"])).draft_version_id
    assert gate.calls == [(UUID(site["id"]), site["slug"], draft)]


def test_the_database_transaction_is_released_before_the_qa_call(pg_client, db_session, gate):
    """The check can take up to 100 s: the request must not sit idle in a transaction meanwhile."""
    seen = []
    original = gate.check

    def check(**kw):
        seen.append(db_session.in_transaction())
        return original(**kw)

    gate.check = check
    tenant, _, headers, site = _ready(pg_client, db_session)
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "published" and seen == [False]


def test_a_blocked_verdict_refuses_with_the_findings(pg_client, db_session, gate):
    gate.verdict = QaVerdict(
        "blocked",
        errors=1,
        warnings=2,
        findings=[
            {"code": "QA_OVERFLOW", "severity": "error", "message": "Text overflows", "page": ""}
        ],
        not_verified=["contrast over photos"],
    )
    _, _, headers, site = _ready(pg_client, db_session)
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "qa_blocked" and body["summary"] == {"errors": 1, "warnings": 2}
    assert body["findings"][0]["code"] == "QA_OVERFLOW" and body["not_verified"] == [
        "contrast over photos"
    ]
    assert db_session.get(Site, UUID(site["id"])).published_version_id is None


@pytest.mark.parametrize("how", ["unavailable", "crash", "unwired"])
def test_an_unavailable_gate_never_counts_as_passed(pg_client, db_session, monkeypatch, how):
    monkeypatch.setattr(settings, "SITE_QA_GATE", "enforce")
    qa.set_gate(
        {
            "unavailable": FakeGate(QaVerdict("unavailable")),
            "crash": FakeGate(boom=True),
            "unwired": None,
        }[how]
    )
    try:
        _, _, headers, site = _ready(pg_client, db_session)
        r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
        assert r.status_code == 503 and r.json()["code"] == "qa_unavailable", r.text
        assert db_session.get(Site, UUID(site["id"])).published_version_id is None
    finally:
        qa.set_gate(None)


def test_publishing_what_is_already_live_does_not_run_the_gate_again(pg_client, db_session, gate):
    _, _, headers, site = _ready(pg_client, db_session)
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200
    assert len(gate.calls) == 1
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200
    assert len(gate.calls) == 1


# --- publish caps --------------------------------------------------------------------------------


def test_publishing_is_capped_per_tenant_per_day(pg_client, db_session, monkeypatch):
    from app.utils.http_rate_limiter import site_publish_day_limiter

    monkeypatch.setattr(site_publish_day_limiter, "max_calls", 3)
    _, _, headers, site = _ready(pg_client, db_session)
    for _ in range(3):
        assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 429 and r.json()["code"] == "publish_limit_reached", r.text
    assert r.headers["Retry-After"] == "86400"


# --- reports -------------------------------------------------------------------------------------


def _report(client, target, reason="phishing", **extra):
    return client.post(REPORTS, json={"site": target, "reason": reason, **extra})


def test_a_report_is_stored_and_the_answer_does_not_depend_on_the_site(
    pg_client, db_session, public_api_settings
):
    tenant, _, _, site = published_site(pg_client, db_session)
    host = host_of(site)
    known = _report(pg_client, f"https://{host}/about", details="  Asks for my bank PIN  ")
    unknown = _report(pg_client, "https://nobody-here.sites.test/")
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()  # no hint whether the site exists
    assert known.headers["Cache-Control"] == "no-store"
    rows = db_session.query(SiteReport).all()
    assert len(rows) == 1
    r = rows[0]
    assert str(r.site_id) == site["id"] and r.tenant_id == tenant.id
    assert r.reason == ReportReason.PHISHING and r.details == "Asks for my bank PIN"
    assert r.status == ReportStatus.OPEN
    assert r.reporter_ip_hash and len(r.reporter_ip_hash) == 64  # a keyed hash, never the address
    assert "testclient" not in r.reporter_ip_hash


def test_a_report_can_name_the_site_by_its_address_name(pg_client, db_session, public_api_settings):
    _, _, _, site = published_site(pg_client, db_session)
    assert _report(pg_client, site["slug"], "impersonation").status_code == 202
    assert db_session.query(SiteReport).count() == 1


def test_the_honeypot_and_repeats_store_nothing_extra(pg_client, db_session, public_api_settings):
    _, _, _, site = published_site(pg_client, db_session)
    assert _report(pg_client, site["slug"], hp="http://spam").status_code == 202
    assert db_session.query(SiteReport).count() == 0
    assert _report(pg_client, site["slug"]).status_code == 202
    assert _report(pg_client, site["slug"], "spam").status_code == 202  # same visitor, same day
    assert db_session.query(SiteReport).count() == 1


def test_a_bad_report_is_refused(pg_client, public_api_settings):
    assert _report(pg_client, "x.sites.test", "not-a-reason").status_code == 422
    assert pg_client.post(REPORTS, json={"site": "x.sites.test"}).status_code == 422
    assert _report(pg_client, "x.sites.test", details="y" * 1001).status_code == 422
    assert (
        pg_client.post(
            REPORTS, json={"site": "x.sites.test", "reason": "spam", "email": "a@b.c"}
        ).status_code
        == 422
    )


def test_reports_are_capped_per_visitor(pg_client, db_session, monkeypatch, public_api_settings):
    from app.utils.http_rate_limiter import site_report_ip_limiter

    _, _, _, site = published_site(pg_client, db_session)
    monkeypatch.setattr(site_report_ip_limiter, "max_calls", 2)
    assert _report(pg_client, site["slug"]).status_code == 202
    assert _report(pg_client, site["slug"]).status_code == 202
    r = _report(pg_client, site["slug"])
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"
    assert r.headers["Retry-After"] == "3600"


def test_the_site_allowance_is_spent_only_by_stored_reports_and_staff_are_told(
    pg_client, db_session, monkeypatch, public_api_settings
):
    """Review finding: repeats and bots must not be able to burn a site's daily allowance, and a
    flood that does use it up must be visible to staff instead of silently dropping reports."""
    from app.db.models.audit import AuditLog
    from app.site_builder import reports
    from app.utils.http_rate_limiter import site_report_ip_limiter, site_report_site_limiter

    tenant, _, _, site = published_site(pg_client, db_session)
    monkeypatch.setattr(site_report_site_limiter, "max_calls", 2)
    monkeypatch.setattr(
        site_report_ip_limiter, "max_calls", 100
    )  # one test client, many "visitors"
    # one visitor sending the same report many times: repeats are not charged
    monkeypatch.setattr(reports, "reporter_hash", lambda ip: "a" * 64)
    for _ in range(5):
        assert _report(pg_client, site["slug"]).status_code == 202
    assert db_session.query(SiteReport).count() == 1
    assert (
        _report(pg_client, site["slug"], hp="bot").status_code == 202
    )  # a bot costs nothing either
    # two more distinct visitors: the second one fits (1 + 1 = 2 allowed), the third is dropped
    monkeypatch.setattr(reports, "reporter_hash", lambda ip: "b" * 64)
    assert _report(pg_client, site["slug"]).status_code == 202
    monkeypatch.setattr(reports, "reporter_hash", lambda ip: "c" * 64)
    assert _report(pg_client, site["slug"]).json()["data"]["status"] == "received"
    monkeypatch.setattr(reports, "reporter_hash", lambda ip: "d" * 64)
    assert _report(pg_client, site["slug"]).status_code == 202
    assert db_session.query(SiteReport).count() == 2  # the allowance, no more
    notes = db_session.query(AuditLog).filter(AuditLog.action == "site_reports_capped").all()
    assert len(notes) == 1 and notes[0].tenant_id == tenant.id  # once a day, not per dropped report


def test_staff_list_and_resolve_reports(
    pg_client, db_session, super_admin_token, public_api_settings, owner
):
    _, _, _, site = published_site(pg_client, db_session)
    _report(pg_client, site["slug"], "illegal", details="Sells forged documents")
    headers = {"Authorization": f"Bearer {super_admin_token}"}
    listed = pg_client.get(f"{ADMIN}/reports", headers=headers)
    assert listed.status_code == 200, listed.text
    rows = listed.json()["data"]
    assert len(rows) == 1 and listed.json()["meta"]["total"] == 1
    assert rows[0]["slug"] == site["slug"] and rows[0]["reason"] == "illegal"
    assert rows[0]["details"] == "Sells forged documents" and rows[0]["status"] == "open"
    assert "reporter_ip_hash" not in rows[0]

    path = f"{ADMIN}/reports/{rows[0]['id']}/resolve"
    done = pg_client.post(
        path, json={"action": "actioned", "note": " suspended  the site "}, headers=headers
    )
    assert done.status_code == 200, done.text
    assert (
        done.json()["data"]["status"] == "actioned"
        and done.json()["data"]["resolution_note"] == "suspended the site"
    )
    assert pg_client.post(path, json={"action": "dismissed"}, headers=headers).status_code == 409
    assert pg_client.get(f"{ADMIN}/reports", headers=headers).json()["data"] == []
    assert (
        len(pg_client.get(f"{ADMIN}/reports?status=actioned", headers=headers).json()["data"]) == 1
    )
    bad = pg_client.post(
        path.replace(rows[0]["id"], str(UUID(int=1))), json={"action": "dismissed"}, headers=headers
    )
    assert bad.status_code == 404
    again = pg_client.post(
        f"{ADMIN}/reports/{rows[0]['id']}/resolve", json={"action": "open"}, headers=headers
    )
    assert again.status_code in (409, 422)


def test_reports_are_for_platform_admins_only(pg_client, owner, regular_user_token):
    _, _, headers = owner
    assert pg_client.get(f"{ADMIN}/reports", headers=headers).status_code in (401, 403)
    assert pg_client.get(f"{ADMIN}/reports").status_code in (401, 403)
