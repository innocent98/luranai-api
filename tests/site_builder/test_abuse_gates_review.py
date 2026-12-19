"""Review fixes for the abuse gates (#286): brand look-alikes that were slipping through, the QA gate
failing open or checking another draft, the report cap, and the staff queue."""

from uuid import UUID

import pytest

from app.core.config import settings
from app.db.models.audit import AuditLog
from app.db.models.site import ReportStatus, Site, SiteReport, SiteStatus
from app.site_builder import brands, qa, slugs
from app.site_builder.qa import QaVerdict
from tests.site_builder.conftest import URL, spec
from tests.site_builder.public_helpers import (  # noqa: F401 - fixture
    add_draft,
    add_offering,
    by_host,
    host_of,
    public_api_settings,
    published_site,
)
from tests.site_builder.test_abuse_gates import ADMIN, FakeGate, _ready, _report

# --- H1/M5: look-alikes -------------------------------------------------------------------------

JOINED = [
    "KudaBank Login", "OpayVerify", "UBAOnline", "FIRSRefund", "F.I.R.S Tax Refund", "E-F-C-C",
    "u\u200bba", "EFCC Nigeria", "efccng", "Opay-Support", "Wema Bank", "NNPCrewards",
]  # fmt: skip
LOOKALIKE_LETTERS = [
    "PaypaI",  # capital i for l
    "Paypa\u0049", "gtbank", "Googlе", "Amazon", "Airtel", "Gmail Support", "Remita", "Jumia",
    "FedEx Tracking", "DSTV Support", "tiktok", "\u0585pay",  # Armenian oh for o
    "Coinbaѕe", "paypa\u04cf",  # palochka for l
    "ϲoinbase",  # Greek lunate sigma
]  # fmt: skip
STILL_HONEST = [
    "Big Mail Services", "Magic Cloud Ventures", "Forgot Vendor Ltd", "Ubani Hair", "Kudalicious Foods",
    "Tuba Music School", "Amazing Grace Bakery", "Firstborn Kids", "Wemmy Fashion", "Goggles Optical",
    "Mama Nkechi Kitchen", "Apple Tree Bakery",
]  # fmt: skip


@pytest.mark.parametrize("text", JOINED + LOOKALIKE_LETTERS)
def test_a_brand_joined_to_another_word_or_disguised_is_found(text):
    assert brands.find(text), text


@pytest.mark.parametrize("text", STILL_HONEST)
def test_joined_matching_does_not_catch_honest_names(text):
    assert brands.find(text) == [], (text, brands.find(text))


def test_slugs_with_a_brand_joined_to_a_word_are_reserved():
    for slug in ("kudabank-login", "firsrefund", "efccng", "opayverify", "ubaonline"):
        assert slugs.validate_slug(slug) == "reserved", slug
    for slug in ("ubani-hair", "kudalicious", "tuba-music"):
        assert slugs.validate_slug(slug) is None, slug


def test_the_brief_description_is_not_checked():
    brief = {
        "business": {"name": "Amina Foods", "description": "We accept Paystack and Flutterwave"}
    }
    assert brands.check_fields(brands.identity_texts_of_brief(brief)) == []


# --- M3: the prominent fields are covered -------------------------------------------------------


def _hits(**changes):
    texts, soft = brands.identity_texts_of_spec(spec(**changes))
    return {h.where for h in brands.check_fields(texts, None, soft)}


def test_the_header_button_chat_greeting_footer_and_page_addresses_are_checked():
    base = spec()
    assert _hits(headerCta={**base["headerCta"], "label": "PayPal Login"}) == {"header button"}
    assert _hits(chat={"enabled": True, "greeting": "Official Paystack support here"}) == {
        "chat greeting"
    }
    assert _hits(footer={**base["footer"], "note": "Verify your GTBank account"}) == {"footer note"}
    pages = [{**base["pages"][0], "slug": "gtbank-login"}, *base["pages"][1:]]
    assert "page 1 address" in _hits(pages=pages)


def test_descriptions_logo_text_and_later_headings_are_checked_as_running_copy():
    base = spec()
    assert _hits(meta={**base["meta"], "description": "Official UBA support line"}) == {
        "description"
    }
    assert _hits(meta={**base["meta"], "description": "We accept Paystack"}) == set()
    pages = [dict(base["pages"][0])]
    pages[0]["sections"] = [
        {**base["pages"][0]["sections"][0]},
        {"id": "s2", "type": "text", "heading": "Official Paystack Support", "paragraphs": ["x"]},
    ]
    assert any("section 2 heading" in w for w in _hits(pages=pages))


# --- M4: offerings are checked when they are served ----------------------------------------------


def test_an_offering_that_poses_as_a_brand_is_not_served_to_the_renderer(
    pg_client, db_session, public_api_settings
):
    tenant, _, _, site = published_site(pg_client, db_session)
    add_offering(db_session, tenant, "Party jollof")
    add_offering(db_session, tenant, "Official Paystack Refund Desk", description="Claim now")
    body = by_host(pg_client, host_of(site)).json()
    assert [o["name"] for o in body["bound"]["offerings"]] == ["Party jollof"]
    # an honest mention is fine
    add_offering(db_session, tenant, "Pay with Paystack hamper")
    names = [o["name"] for o in by_host(pg_client, host_of(site)).json()["bound"]["offerings"]]
    assert "Pay with Paystack hamper" in names


# --- M6: the QA gate cannot be switched off by a typo --------------------------------------------


@pytest.mark.parametrize("value", ["enforce", "enforced", "on", "true", "ENFORCE", " enforce "])
def test_anything_but_off_means_enforce(monkeypatch, value):
    monkeypatch.setattr(settings, "SITE_QA_GATE", value)
    assert qa.mode() == "enforce"


@pytest.mark.parametrize("value", ["off", "OFF", " off "])
def test_off_is_exactly_off(monkeypatch, value):
    monkeypatch.setattr(settings, "SITE_QA_GATE", value)
    assert qa.mode() == "off"


def _production(**over):
    from app.core.config import Settings

    base = settings.model_dump()
    base.update(
        ENVIRONMENT="production",
        SITE_RENDERER_KEYS="k" * 40,
        CARD_FINGERPRINT_KEY="f" * 40,
        **over,
    )
    return Settings(**base)


def test_production_refuses_the_site_builder_with_the_qa_gate_off():
    with pytest.raises(ValueError, match="SITE_QA_GATE"):
        _production(SITE_BUILDER_ENABLED=True, SITE_QA_GATE="off")
    assert _production(SITE_BUILDER_ENABLED=True, SITE_QA_GATE="enforce")
    assert _production(SITE_BUILDER_ENABLED=False, SITE_QA_GATE="off")


# --- M7: the verdict is for the draft that goes live ---------------------------------------------


@pytest.fixture
def gate(monkeypatch):
    monkeypatch.setattr(settings, "SITE_QA_GATE", "enforce")
    fake = FakeGate()
    qa.set_gate(fake)
    yield fake
    qa.set_gate(None)


def test_a_draft_that_changes_during_the_check_is_not_published(pg_client, db_session, gate):
    tenant, _, headers, site = _ready(pg_client, db_session)

    class Racer(FakeGate):
        def check(self, **kw):  # a newer draft lands while the QA worker is running
            out = super().check(**kw)
            add_draft(db_session, tenant, site["id"], meta={**spec()["meta"], "name": "Edited"})
            return out

    qa.set_gate(Racer())
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 409 and r.json()["code"] == "draft_changed", r.text
    db_session.expire_all()
    assert db_session.get(Site, UUID(site["id"])).published_version_id is None


def test_going_live_again_after_an_unpublish_runs_the_gate(pg_client, db_session, gate):
    _, _, headers, site = _ready(pg_client, db_session)
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200
    assert len(gate.calls) == 1
    assert pg_client.post(f"{URL}/{site['id']}/unpublish", headers=headers).status_code == 200
    row = db_session.get(Site, UUID(site["id"]))
    db_session.refresh(row)
    assert row.status == SiteStatus.DRAFT
    gate.verdict = QaVerdict("blocked", errors=1, findings=[{"code": "X"}])
    r = pg_client.post(f"{URL}/{site['id']}/publish", headers=headers)
    assert r.status_code == 422 and r.json()["code"] == "qa_blocked", r.text
    assert len(gate.calls) == 2


# --- H2: the report allowance ------------------------------------------------------------------


def test_ipv6_reporters_are_one_visitor_per_64():
    from app.site_builder import reports

    a = reports.reporter_hash("2001:db8:1:2:aaaa:bbbb:cccc:dddd")
    b = reports.reporter_hash("2001:db8:1:2:1111:2222:3333:4444")
    c = reports.reporter_hash("2001:db8:1:3::1")
    assert a == b and a != c
    assert reports.reporter_hash("::ffff:203.0.113.9") == reports.reporter_hash("203.0.113.9")


def test_reports_past_the_allowance_are_counted_on_the_newest_open_report(
    pg_client, db_session, monkeypatch, public_api_settings, super_admin_token
):
    from app.site_builder import reports
    from app.utils.http_rate_limiter import site_report_ip_limiter, site_report_site_limiter

    _, _, _, site = published_site(pg_client, db_session)
    monkeypatch.setattr(site_report_site_limiter, "max_calls", 1)
    monkeypatch.setattr(site_report_ip_limiter, "max_calls", 100)
    for who in "abcd":
        monkeypatch.setattr(reports, "reporter_hash", lambda ip, who=who: who * 64)
        assert _report(pg_client, site["slug"]).status_code == 202
    db_session.expire_all()
    rows = db_session.query(SiteReport).all()
    assert len(rows) == 1 and rows[0].overflow_count == 3
    headers = {"Authorization": f"Bearer {super_admin_token}"}
    listed = pg_client.get(f"{ADMIN}/reports", headers=headers).json()["data"]
    assert listed[0]["overflow_count"] == 3


def test_overflow_after_every_report_is_handled_opens_one_to_carry_the_count(
    pg_client, db_session, monkeypatch, public_api_settings
):
    from app.site_builder import reports
    from app.utils.http_rate_limiter import site_report_ip_limiter, site_report_site_limiter

    _, _, _, site = published_site(pg_client, db_session)
    monkeypatch.setattr(site_report_site_limiter, "max_calls", 1)
    monkeypatch.setattr(site_report_ip_limiter, "max_calls", 100)
    monkeypatch.setattr(reports, "reporter_hash", lambda ip: "a" * 64)
    _report(pg_client, site["slug"])
    first = db_session.query(SiteReport).one()
    first.status = ReportStatus.DISMISSED
    db_session.commit()
    monkeypatch.setattr(reports, "reporter_hash", lambda ip: "b" * 64)
    _report(pg_client, site["slug"])
    db_session.expire_all()
    open_rows = db_session.query(SiteReport).filter_by(status=ReportStatus.OPEN).all()
    assert len(open_rows) == 1 and open_rows[0].overflow_count == 1


def test_the_report_route_is_a_plain_def_so_its_database_work_runs_off_the_event_loop():
    import inspect

    from app.api.v1.endpoints import site_reports

    assert not inspect.iscoroutinefunction(site_reports.report_site)


# --- L10: resolving a report is audited and actioned means dealt with ---------------------------


def test_resolving_a_report_is_audited_and_actioned_needs_a_suspended_site_or_a_note(
    pg_client, db_session, public_api_settings, super_admin_token
):
    tenant, _, _, site = published_site(pg_client, db_session)
    _report(pg_client, site["slug"], "illegal")
    headers = {"Authorization": f"Bearer {super_admin_token}"}
    rid = pg_client.get(f"{ADMIN}/reports", headers=headers).json()["data"][0]["id"]
    path = f"{ADMIN}/reports/{rid}/resolve"
    r = pg_client.post(path, json={"action": "actioned"}, headers=headers)  # live site, no note
    assert r.status_code == 409 and r.json()["code"] == "site_not_suspended", r.text
    assert db_session.query(AuditLog).filter_by(action="site_report_resolved").count() == 0
    done = pg_client.post(path, json={"action": "dismissed", "note": "not abuse"}, headers=headers)
    assert done.status_code == 200, done.text
    audit = db_session.query(AuditLog).filter_by(action="site_report_resolved").all()
    assert len(audit) == 1 and audit[0].tenant_id == tenant.id


def test_actioned_is_accepted_once_the_site_is_suspended(
    pg_client, db_session, public_api_settings, super_admin_token
):
    _, _, _, site = published_site(pg_client, db_session)
    _report(pg_client, site["slug"], "phishing")
    headers = {"Authorization": f"Bearer {super_admin_token}"}
    s = pg_client.post(
        f"{ADMIN}/sites/{site['id']}/suspend", json={"reason": "phishing"}, headers=headers
    )
    assert s.status_code == 200, s.text
    rid = pg_client.get(f"{ADMIN}/reports", headers=headers).json()["data"][0]["id"]
    r = pg_client.post(
        f"{ADMIN}/reports/{rid}/resolve", json={"action": "actioned"}, headers=headers
    )
    assert r.status_code == 200 and r.json()["data"]["status"] == "actioned", r.text


# --- automated security review of the matcher rewrite -------------------------------------------


def test_a_brand_after_the_first_300_characters_is_still_found():
    assert brands.find("x " * 400 + "PayPal Login")  # far past one chunk
    assert brands.find(("x " * 148) + "Pay Pal")  # spread across words at a chunk edge
    assert brands.find("a" * 100_000) == []  # the scan is bounded


def test_repeated_words_do_not_hide_a_name_spread_across_words():
    assert brands.find("pay pay pal")  # "paypal" still sits in the joined words
    assert brands.find("pa pa pa ypal x pay x pay pal")


def test_the_cache_is_keyed_on_a_chunk_not_the_whole_text():
    brands._find.cache_clear()
    brands.find("y" * 5000)
    assert brands._find.cache_info().currsize <= 5000 // 200 + 1  # chunks, not one 5000-char key
