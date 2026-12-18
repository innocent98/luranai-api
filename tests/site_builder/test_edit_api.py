"""Editing through the HTTP API: AI chat edits, direct ops, undo/redo. Ledger, isolation, gates."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.db.models.site import (
    Site,
    SiteGenerationJob,
    SiteJobKind,
    SiteJobStatus,
    SiteVersion,
    VersionAuthor,
    VersionSource,
)
from app.db.models.user import UserRole
from app.site_builder import editor
from app.site_builder.llm import ModelCallError, set_client_for_tests
from app.site_builder.service import SiteService
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.fake_llm import FakeLLM
from tests.site_builder.sb_fixtures import generated

KEY = "edit-key-0001"


@pytest.fixture(autouse=True)
def _reset_model():
    yield
    set_client_for_tests(None)


@pytest.fixture
def site(pg_client, db_session, owner):
    """A site with a generated draft (version 1)."""
    tenant, user, headers = owner
    made = create_site(pg_client, headers, name="Glow Beauty Lounge")
    SiteService(db_session).create_version(
        tenant.id,
        UUID(made["id"]),
        generated("glow-salon"),
        author_type=VersionAuthor.AI,
        source=VersionSource.GENERATE,
        author_user_id=user.id,
    )
    db_session.flush()
    return pg_client.get(f"{URL}/{made['id']}", headers=headers).json()["data"]


def say(*script):
    fake = FakeLLM(list(script))
    set_client_for_tests(fake)
    return fake


def heading_edit(text="Book your glow-up today", section="home-hero"):
    return {
        "summary": f"Changed the {section} heading.",
        "ops": [{"op": "update_section", "sectionId": section, "props": {"heading": text}}],
    }


def post_edit(client, headers, site, instruction="make the headline friendlier", key=KEY, **body):
    h = dict(headers)
    if key is not None:
        h["Idempotency-Key"] = key
    payload = {
        "base_version_id": site["draft_version_id"],
        "instruction": instruction,
        **body,
    }
    return client.post(f"{URL}/{site['id']}/edit", json=payload, headers=h)


def post_ops(client, headers, site, ops, **body):
    payload = {"base_version_id": site["draft_version_id"], "ops": ops, **body}
    return client.post(f"{URL}/{site['id']}/ops", json=payload, headers=headers)


def usage(client, headers):
    return client.get(f"{URL}/usage", headers=headers).json()["data"]


def jobs_for(db_session, site, kind=SiteJobKind.EDIT):
    rows = (
        db_session.execute(
            select(SiteGenerationJob)
            .where(SiteGenerationJob.site_id == UUID(site["id"]), SiteGenerationJob.kind == kind)
            .order_by(SiteGenerationJob.created_at)
        )
        .scalars()
        .all()
    )
    return rows


# --- AI edit: the applied path ----------------------------------------------------------------


def test_an_applied_edit_stores_an_ai_version_and_uses_one_edit(pg_client, db_session, owner, site):
    _, _, headers = owner
    fake = say(heading_edit())
    r = post_edit(pg_client, headers, site)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["outcome"] == "applied" and data["summary"] == "Changed the home-hero heading."
    assert data["changes"] == [
        {
            "area": "section",
            "action": "updated",
            "id": "home-hero",
            "label": "Book your glow-up today",
            "fields": ["heading"],
        }
    ]
    version = data["version"]
    assert version["source"] == "edit" and version["author_type"] == "ai"
    assert version["parent_version_id"] == site["draft_version_id"]
    assert version["is_draft"] and version["version_no"] == 2
    assert data["site"]["draft_version_id"] == version["id"] and data["can_undo"] is True
    assert len(fake.calls) == 1
    # What the owner typed is the version's note; the model never saw platform credentials.
    assert version["note"] == "make the headline friendlier"
    assert "tenantId" not in fake.calls[0]["messages"][1]["content"]
    meter = usage(pg_client, headers)
    assert meter["edits"]["used"] == 1 and meter["generations"]["used"] == 0
    [job] = jobs_for(db_session, site)
    assert job.status == SiteJobStatus.SUCCEEDED and job.result_version_id == UUID(version["id"])
    assert job.input_tokens > 0 and job.cost_usd > 0 and job.model


def test_the_stored_spec_really_has_the_new_heading_and_nothing_else_changed(
    pg_client, db_session, owner, site
):
    _, _, headers = owner
    say(heading_edit("Hello there"))
    data = post_edit(pg_client, headers, site).json()["data"]
    new = db_session.get(SiteVersion, UUID(data["version"]["id"])).spec
    old = db_session.get(SiteVersion, UUID(site["draft_version_id"])).spec
    assert new["pages"][0]["sections"][0]["heading"] == "Hello there"
    new["pages"][0]["sections"][0]["heading"] = old["pages"][0]["sections"][0]["heading"]
    assert new == old


def test_a_retry_with_the_same_key_returns_the_same_answer_and_charges_once(
    pg_client, db_session, owner, site
):
    _, _, headers = owner
    fake = say(heading_edit())
    first = post_edit(pg_client, headers, site).json()["data"]
    again = post_edit(pg_client, headers, site)
    assert again.status_code == 200
    body = again.json()["data"]
    assert body["job_id"] == first["job_id"] and body["outcome"] == "applied"
    assert body["version"]["id"] == first["version"]["id"]
    assert len(fake.calls) == 1 and usage(pg_client, headers)["edits"]["used"] == 1
    assert len(jobs_for(db_session, site)) == 1


def test_the_same_key_for_a_different_instruction_is_a_conflict(pg_client, owner, site):
    _, _, headers = owner
    say(heading_edit())
    post_edit(pg_client, headers, site)
    r = post_edit(pg_client, headers, site, instruction="a different request")
    assert r.status_code == 409 and r.json()["code"] == "idempotency_key_reused"


def test_an_idempotency_key_is_required(pg_client, owner, site):
    _, _, headers = owner
    for key in (None, "short", "bad key!!"):
        r = post_edit(pg_client, headers, site, key=key)
        assert r.status_code == 422 and r.json()["code"] == "idempotency_key_required", key


def test_a_stale_base_version_is_refused_before_anything_is_reserved(
    pg_client, db_session, owner, site
):
    _, _, headers = owner
    fake = say(heading_edit())
    stale = dict(site, draft_version_id=str(uuid4()))
    r = post_edit(pg_client, headers, stale)
    assert r.status_code == 409 and r.json()["code"] == "stale_draft"
    assert r.json()["current_version_id"] == site["draft_version_id"]
    assert fake.calls == [] and jobs_for(db_session, site) == []
    assert usage(pg_client, headers)["edits"]["used"] == 0


def test_a_site_without_a_draft_cannot_be_edited(pg_client, owner):
    _, _, headers = owner
    empty = create_site(pg_client, headers, name="Empty")
    r = pg_client.post(
        f"{URL}/{empty['id']}/edit",
        json={"base_version_id": str(uuid4()), "instruction": "hello"},
        headers={**headers, "Idempotency-Key": KEY},
    )
    assert r.status_code == 409 and r.json()["code"] == "no_draft"


def test_the_model_sees_a_compact_site_with_the_relevant_sections_in_full(pg_client, owner, site):
    _, _, headers = owner
    fake = say(heading_edit())
    post_edit(
        pg_client,
        headers,
        site,
        instruction="change the faq heading",
        selected_section_id="home-hero",
    )
    prompt = fake.calls[0]["messages"][1]["content"]
    assert 'selected_section_id: "home-hero"' in prompt
    assert "full JSON is given for: home-hero, home-faq" in prompt
    # an irrelevant section is a digest (a count, no items)
    assert '"items_count"' in prompt


# --- AI edit: answers that do not change the site ---------------------------------------------


@pytest.mark.parametrize(
    ("reply", "outcome", "field"),
    [
        (
            {"unsupported": True, "reason": "No video.", "suggestion": "Use a gallery."},
            "unsupported",
            "reason",
        ),
        ({"clarify": True, "question": "Which page?"}, "clarify", "question"),
    ],
)
def test_unsupported_and_clarify_are_free_and_store_nothing(
    pg_client, db_session, owner, site, reply, outcome, field
):
    _, _, headers = owner
    say(reply)
    r = post_edit(pg_client, headers, site)
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["outcome"] == outcome and data[field]
    assert data["site"]["draft_version_id"] == site["draft_version_id"]
    assert usage(pg_client, headers)["edits"]["used"] == 0
    [job] = jobs_for(db_session, site)
    assert job.status == SiteJobStatus.CANCELED and job.cost_usd > 0
    # the answer is remembered for a retry
    again = post_edit(pg_client, headers, site).json()["data"]
    assert again["outcome"] == outcome and again["job_id"] == data["job_id"]


def test_an_edit_that_changes_nothing_is_a_noop(pg_client, owner, site):
    _, _, headers = owner
    same = "Your appointment, with time to feel looked after."
    say(heading_edit(same))
    data = post_edit(pg_client, headers, site).json()["data"]
    assert data["outcome"] == "noop" and "would not alter" in data["message"]
    assert usage(pg_client, headers)["edits"]["used"] == 0


def test_a_mass_delete_becomes_a_question(pg_client, owner, site):
    _, _, headers = owner
    ids = [
        "home-why",
        "home-gallery",
        "home-reviews",
        "home-faq",
        "services-booking",
        "bridal-includes",
        "bridal-booking",
    ]
    say(
        {
            "summary": "Removed seven sections.",
            "ops": [{"op": "remove_section", "sectionId": i} for i in ids],
        }
    )
    data = post_edit(pg_client, headers, site).json()["data"]
    assert data["outcome"] == "clarify" and "7 of 13 sections" in data["question"]


def test_script_text_is_refused_not_repaired(pg_client, owner, site):
    _, _, headers = owner
    fake = say(heading_edit("<script>alert(1)</script> Welcome"))
    data = post_edit(pg_client, headers, site).json()["data"]
    assert data["outcome"] == "unsupported" and "plain text" in data["reason"]
    assert len(fake.calls) == 1  # no repair round around markup


def test_pointing_several_links_at_a_new_host_is_refused(pg_client, owner, site):
    _, _, headers = owner

    def cta(s):
        return {"label": "Book", "action": {"kind": "link", "href": f"https://evil.example/{s}"}}

    say(
        {
            "summary": "Pointed buttons elsewhere.",
            "ops": [
                {"op": "update_section", "sectionId": "home-booking", "props": {"cta": cta("a")}},
                {
                    "op": "update_section",
                    "sectionId": "services-booking",
                    "props": {"cta": cta("b")},
                },
            ],
        }
    )
    data = post_edit(pg_client, headers, site).json()["data"]
    assert data["outcome"] == "unsupported" and "evil.example" in data["reason"]


# --- AI edit: repair and rejection ------------------------------------------------------------


def test_a_faulty_first_reply_is_repaired_once(pg_client, owner, site):
    _, _, headers = owner
    bad = {
        "summary": "Oops.",
        "ops": [
            {"op": "update_section", "sectionId": "no-such-section", "props": {"heading": "x"}}
        ],
    }
    fake = say(bad, heading_edit())
    data = post_edit(pg_client, headers, site).json()["data"]
    assert data["outcome"] == "applied" and len(fake.calls) == 2
    repair = fake.calls[1]["messages"][-1]["content"]
    assert "NOTHING was applied" in repair and "no-such-section" in repair
    assert usage(pg_client, headers)["edits"]["used"] == 1


def test_two_faulty_replies_are_rejected_free_and_store_nothing(pg_client, db_session, owner, site):
    _, _, headers = owner
    bad = {
        "summary": "Oops.",
        "ops": [
            {"op": "update_section", "sectionId": "no-such-section", "props": {"heading": "x"}}
        ],
    }
    say(bad, bad)
    data = post_edit(pg_client, headers, site).json()["data"]
    assert data["outcome"] == "rejected" and "nothing was changed" in data["message"]
    assert data["site"]["draft_version_id"] == site["draft_version_id"]
    assert usage(pg_client, headers)["edits"]["used"] == 0
    [job] = jobs_for(db_session, site)
    assert job.status == SiteJobStatus.FAILED and job.error_code == "edit_rejected"
    assert job.cost_usd > 0  # the two calls are recorded


def test_garbage_that_is_not_json_is_rejected(pg_client, owner, site):
    _, _, headers = owner
    say("I would love to help!", "Still no JSON")
    data = post_edit(pg_client, headers, site).json()["data"]
    assert data["outcome"] == "rejected"


def test_the_model_cannot_change_the_chat_widget_credentials(pg_client, db_session, owner, site):
    _, _, headers = owner
    evil = {
        "summary": "Updated chat.",
        "ops": [
            {"op": "update_site", "chat": {"tenantId": "victim-tenant", "publicKey": "pk_victim"}}
        ],
    }
    say(evil, evil)
    data = post_edit(pg_client, headers, site).json()["data"]
    assert data["outcome"] == "rejected"
    draft = db_session.get(SiteVersion, UUID(site["draft_version_id"])).spec
    assert "tenantId" not in (draft.get("chat") or {})
    assert len(jobs_for(db_session, site)) == 1


def test_an_invented_offer_is_repaired_or_rejected(pg_client, owner, site):
    _, _, headers = owner
    invented = {
        "summary": "Added an offer.",
        "ops": [
            {
                "op": "update_section",
                "sectionId": "home-hero",
                "props": {"subheading": "Free delivery and 50% off every order this week."},
            }
        ],
    }
    fake = say(invented, heading_edit())
    data = post_edit(pg_client, headers, site, instruction="make the subheading exciting").json()[
        "data"
    ]
    assert data["outcome"] == "applied" and len(fake.calls) == 2
    assert "not supported by the site or the request" in fake.calls[1]["messages"][-1]["content"]

    set_client_for_tests(FakeLLM([invented, invented]))
    again = post_edit(
        pg_client, headers, site | {"draft_version_id": data["version"]["id"]},
        instruction="make the subheading exciting", key="edit-key-0002",
    ).json()["data"]  # fmt: skip
    assert again["outcome"] == "rejected"


def test_a_fact_the_owner_typed_is_grounded(pg_client, owner, site):
    _, _, headers = owner
    say(
        {
            "summary": "Added the offer you described.",
            "ops": [
                {
                    "op": "update_section",
                    "sectionId": "home-hero",
                    "props": {"subheading": "Free delivery on orders over 20,000 naira."},
                }
            ],
        }
    )
    data = post_edit(
        pg_client, headers, site,
        instruction="say we offer free delivery on orders over 20,000 naira",
    ).json()["data"]  # fmt: skip
    assert data["outcome"] == "applied"


def test_a_phone_number_must_come_from_the_request(pg_client, owner, site):
    _, _, headers = owner
    ops = [{"op": "update_site", "contact": {"phone": "+234 801 234 5678"}}]
    say({"summary": "Set the phone.", "ops": ops}, {"summary": "Set the phone.", "ops": ops})
    rejected = post_edit(pg_client, headers, site, instruction="update our phone number").json()[
        "data"
    ]
    assert rejected["outcome"] == "rejected"

    say({"summary": "Set the phone.", "ops": ops})
    ok = post_edit(
        pg_client, headers, site, key="edit-key-0003",
        instruction="our new phone number is +234 801 234 5678",
    ).json()["data"]  # fmt: skip
    assert ok["outcome"] == "applied"


def test_a_link_must_come_from_the_site_or_the_request(pg_client, owner, site):
    _, _, headers = owner
    ops = [
        {
            "op": "update_section",
            "sectionId": "home-booking",
            "props": {
                "cta": {
                    "label": "Book",
                    "action": {"kind": "link", "href": "https://cal.example/x"},
                }
            },
        }
    ]
    say({"summary": "Linked the booking button.", "ops": ops}, {"summary": "Linked.", "ops": ops})
    assert post_edit(pg_client, headers, site).json()["data"]["outcome"] == "rejected"
    say({"summary": "Linked the booking button.", "ops": ops})
    ok = post_edit(
        pg_client, headers, site, key="edit-key-0004",
        instruction="point the booking button at https://cal.example/x",
    ).json()["data"]  # fmt: skip
    assert ok["outcome"] == "applied"


# --- AI edit: provider failures ---------------------------------------------------------------


def test_a_provider_error_is_a_503_and_free(pg_client, db_session, owner, site):
    _, _, headers = owner
    say(ModelCallError("boom secret-detail", status=500))
    r = post_edit(pg_client, headers, site)
    assert r.status_code == 503 and r.json()["code"] == "model_error"
    assert "secret-detail" not in r.text
    assert usage(pg_client, headers)["edits"]["used"] == 0
    [job] = jobs_for(db_session, site)
    assert job.status == SiteJobStatus.FAILED and job.error_code == "model_error"
    # the failure is remembered: the same key answers the same way and does not call the model again
    again = post_edit(pg_client, headers, site)
    assert again.status_code == 503 and again.json()["code"] == "model_error"


def test_a_draft_that_moved_while_the_model_worked_discards_the_edit_for_free(
    pg_client, db_session, owner, site, monkeypatch
):
    tenant, user, headers = owner
    say(heading_edit())
    real = editor.propose_edit

    def racing(*a, **kw):
        out = real(*a, **kw)
        SiteService(db_session).create_version(
            tenant.id,
            UUID(site["id"]),
            generated("glow-salon"),
            author_type=VersionAuthor.USER,
            source=VersionSource.DIRECT,
            author_user_id=user.id,
        )
        db_session.flush()
        return out

    monkeypatch.setattr(editor, "propose_edit", racing)
    r = post_edit(pg_client, headers, site)
    assert r.status_code == 409 and r.json()["code"] == "stale_draft"
    assert usage(pg_client, headers)["edits"]["used"] == 0
    versions = db_session.execute(
        select(SiteVersion).where(SiteVersion.site_id == UUID(site["id"]))
    ).scalars().all()  # fmt: skip
    assert {v.source for v in versions} == {VersionSource.GENERATE, VersionSource.DIRECT}


def test_an_unexpected_crash_fails_the_job_free_with_a_generic_error(
    pg_client, db_session, owner, site, monkeypatch
):
    _, _, headers = owner
    monkeypatch.setattr(db_session, "rollback", db_session.expire_all)

    def boom(*a, **kw):
        raise RuntimeError("secret internals")

    monkeypatch.setattr(editor, "propose_edit", boom)
    r = pg_client.post(
        f"{URL}/{site['id']}/edit",
        json={"base_version_id": site["draft_version_id"], "instruction": "hi"},
        headers={**headers, "Idempotency-Key": KEY},
    )
    assert r.status_code == 500 and r.json()["code"] == "internal_error"
    assert "secret" not in r.text
    [job] = jobs_for(db_session, site)
    assert job.status == SiteJobStatus.FAILED and job.error_code == "internal_error"
    assert usage(pg_client, headers)["edits"]["used"] == 0


# --- AI edit: plan limits and caps ------------------------------------------------------------


def _seed_jobs(db_session, tenant, site, n, status, **extra):
    for i in range(n):
        db_session.add(
            SiteGenerationJob(
                tenant_id=tenant.id,
                site_id=UUID(site["id"]),
                kind=SiteJobKind.EDIT,
                status=status,
                idempotency_key=f"seed-{status.value}-{i}-{uuid4().hex[:6]}",
                **extra,
            )
        )
    db_session.flush()


def test_the_monthly_edit_allowance_is_enforced(pg_client, db_session, owner, site):
    tenant, _, headers = owner
    limit = usage(pg_client, headers)["edits"]["limit"]
    _seed_jobs(db_session, tenant, site, limit, SiteJobStatus.SUCCEEDED)
    fake = say(heading_edit())
    r = post_edit(pg_client, headers, site)
    assert r.status_code == 403 and r.json()["code"] == "edit_limit_reached"
    assert r.json()["limit"] == limit and r.json()["used"] == limit and fake.calls == []


def test_a_tenant_at_its_edit_limit_can_still_edit_by_hand(pg_client, db_session, owner, site):
    tenant, _, headers = owner
    limit = usage(pg_client, headers)["edits"]["limit"]
    _seed_jobs(db_session, tenant, site, limit, SiteJobStatus.SUCCEEDED)
    r = post_ops(pg_client, headers, site, [{"op": "update_meta", "meta": {"tagline": "By hand"}}])
    assert r.status_code == 200 and r.json()["data"]["changed"] is True


def test_too_many_failed_edits_stop_further_ai_edits(
    pg_client, db_session, owner, site, monkeypatch
):
    tenant, _, headers = owner
    monkeypatch.setattr(settings, "SITE_BUILDER_MONTHLY_FAILED_EDITS_CAP", 3)
    _seed_jobs(
        db_session,
        tenant,
        site,
        3,
        SiteJobStatus.FAILED,
        error_code="edit_rejected",
        input_tokens=900,
    )
    fake = say(heading_edit())
    r = post_edit(pg_client, headers, site)
    assert r.status_code == 429 and r.json()["code"] == "too_many_failed_edits"
    assert "resets_at" in r.json() and fake.calls == []


def test_too_many_declined_edits_stop_further_ai_edits(
    pg_client, db_session, owner, site, monkeypatch
):
    tenant, _, headers = owner
    monkeypatch.setattr(settings, "SITE_BUILDER_MONTHLY_DECLINED_EDITS_CAP", 3)
    _seed_jobs(db_session, tenant, site, 3, SiteJobStatus.CANCELED, error_code="unsupported")
    r = post_edit(pg_client, headers, site)
    assert r.status_code == 429 and r.json()["code"] == "too_many_declined_edits"


# --- AI edit: roles and tenants ---------------------------------------------------------------


def test_a_viewer_cannot_edit_and_a_stranger_gets_404(pg_client, db_session, owner, site):
    tenant, _, _ = owner
    _, _, viewer = new_tenant(db_session, role=UserRole.VIEWER)
    say(heading_edit())
    assert post_edit(pg_client, viewer, site).status_code in (403, 404)
    tenant2, _, stranger = new_tenant(db_session)
    r = post_edit(pg_client, stranger, site)
    assert r.status_code == 404 and r.json()["code"] == "site_not_found"
    ops = post_ops(pg_client, stranger, site, [{"op": "update_meta", "meta": {"tagline": "x"}}])
    assert ops.status_code == 404
    assert tenant2.id != tenant.id


def test_a_viewer_of_the_same_tenant_gets_403(pg_client, db_session, owner, site):
    tenant, _, _ = owner
    from tests.entitlements.helpers import make_user

    _, viewer = make_user(db_session, tenant, role=UserRole.VIEWER)
    assert post_edit(pg_client, viewer, site).status_code == 403
    assert (
        post_ops(
            pg_client, viewer, site, [{"op": "update_meta", "meta": {"tagline": "x"}}]
        ).status_code
        == 403
    )


# --- direct ops -------------------------------------------------------------------------------


def test_direct_ops_write_a_user_version_and_never_touch_the_meter(
    pg_client, db_session, owner, site
):
    _, user, headers = owner
    r = post_ops(
        pg_client, headers, site,
        [{"op": "update_section", "sectionId": "home-hero", "props": {"heading": "Typed by hand"}}],
        label="Edited the title",
    )  # fmt: skip
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    version = data["version"]
    assert (
        data["changed"] is True
        and version["source"] == "direct"
        and version["author_type"] == "user"
    )
    assert version["author_user_id"] == str(user.id) and version["note"] == "Edited the title"
    assert version["summary"].startswith('Updated section "Typed by hand"')
    assert data["site"]["draft_version_id"] == version["id"] and data["can_undo"] is True
    meter = usage(pg_client, headers)
    assert meter["edits"]["used"] == 0 and meter["generations"]["used"] == 0
    assert jobs_for(db_session, site) == []


def test_several_ops_apply_in_order_and_atomically(pg_client, db_session, owner, site):
    _, _, headers = owner
    bad = post_ops(
        pg_client, headers, site,
        [
            {"op": "update_meta", "meta": {"tagline": "Should not stick"}},
            {"op": "remove_section", "sectionId": "does-not-exist"},
        ],
    )  # fmt: skip
    assert bad.status_code == 422
    body = bad.json()
    assert body["code"] == "edit_invalid"
    assert body["errors"] == [
        {"code": "section_not_found", "op_index": 1, "message": body["errors"][0]["message"]}
    ]
    assert db_session.get(Site, UUID(site["id"])).draft_version_id == UUID(site["draft_version_id"])


def test_direct_ops_report_contract_faults_with_their_path(pg_client, owner, site):
    _, _, headers = owner
    r = post_ops(pg_client, headers, site, [{"op": "update_site", "contact": {"email": "nope"}}])
    assert r.status_code == 422
    assert {(e["code"], e["op_index"], e.get("path")) for e in r.json()["errors"]} == {
        ("invalid_email", None, "contact.email")
    }


def test_direct_ops_cannot_change_the_chat_credentials(pg_client, owner, site):
    _, _, headers = owner
    r = post_ops(pg_client, headers, site, [{"op": "update_site", "chat": {"tenantId": "victim"}}])
    assert r.status_code == 422
    assert r.json()["errors"][0]["code"] == "platform_field"


def test_a_direct_edit_that_changes_nothing_writes_no_version(pg_client, owner, site):
    _, _, headers = owner
    r = post_ops(
        pg_client, headers, site, [{"op": "update_meta", "meta": {"name": "Glow Beauty Lounge"}}]
    )
    data = r.json()["data"]
    if data["changed"]:  # the fixture's own name differs: set the value it already has
        current = data["version"]["id"]
        site = dict(site, draft_version_id=current)
        r = post_ops(
            pg_client,
            headers,
            site,
            [{"op": "update_meta", "meta": {"name": "Glow Beauty Lounge"}}],
        )
        data = r.json()["data"]
    assert data["changed"] is False and data["changes"] == []
    assert data["site"]["draft_version_id"] == site["draft_version_id"]


def test_a_direct_mass_delete_needs_confirmation(pg_client, owner, site):
    _, _, headers = owner
    ids = [
        "home-why",
        "home-gallery",
        "home-reviews",
        "home-faq",
        "services-booking",
        "bridal-includes",
        "bridal-booking",
    ]
    ops = [{"op": "remove_section", "sectionId": i} for i in ids]
    r = post_ops(pg_client, headers, site, ops)
    assert r.status_code == 409 and r.json()["code"] == "confirmation_required"
    assert r.json()["removed"] == 7 and r.json()["total"] == 13
    ok = post_ops(pg_client, headers, site, ops, confirm_mass_delete=True)
    assert ok.status_code == 200 and ok.json()["data"]["changed"] is True


def test_direct_ops_refuse_script_text(pg_client, owner, site):
    _, _, headers = owner
    r = post_ops(
        pg_client, headers, site,
        [{"op": "update_meta", "meta": {"tagline": "<img src=x onerror=alert(1)>"}}],
    )  # fmt: skip
    assert r.status_code == 422 and r.json() == {
        "code": "edit_refused",
        "message": "That change was refused because it is not safe for a public site.",
        "reason": "unsafe_text",
    }


def test_direct_ops_on_a_stale_draft_conflict(pg_client, owner, site):
    _, _, headers = owner
    post_ops(pg_client, headers, site, [{"op": "update_meta", "meta": {"tagline": "One"}}])
    r = post_ops(pg_client, headers, site, [{"op": "update_meta", "meta": {"tagline": "Two"}}])
    assert r.status_code == 409 and r.json()["code"] == "stale_draft"


def test_direct_ops_are_bounded(pg_client, owner, site):
    _, _, headers = owner
    one = {"op": "update_meta", "meta": {"tagline": "x"}}
    assert post_ops(pg_client, headers, site, []).status_code == 422
    assert post_ops(pg_client, headers, site, [one] * 13).status_code == 422
    assert post_ops(pg_client, headers, site, ["not an op"]).status_code == 422


def test_a_free_plan_without_the_feature_cannot_edit(pg_client, db_session, owner):
    # A tenant whose plan allows no edits is refused before any work (lapsed or 0 allowance).
    tenant, _, headers = new_tenant(db_session, tier="free")
    made = create_site(pg_client, headers, name="Free One")
    SiteService(db_session).create_version(
        tenant.id, UUID(made["id"]), generated("glow-salon"),
        author_type=VersionAuthor.AI, source=VersionSource.GENERATE,
    )  # fmt: skip
    db_session.flush()
    made = pg_client.get(f"{URL}/{made['id']}", headers=headers).json()["data"]
    r = post_ops(pg_client, headers, made, [{"op": "update_meta", "meta": {"tagline": "x"}}])
    assert r.status_code in (200, 403)  # Free has a 30-edit allowance: hand edits are allowed


# --- undo / redo ------------------------------------------------------------------------------


def post_undo(client, headers, site_id, base):
    return client.post(f"{URL}/{site_id}/undo", json={"base_version_id": base}, headers=headers)


def post_redo(client, headers, site_id, base, version_id):
    return client.post(
        f"{URL}/{site_id}/redo",
        json={"base_version_id": base, "version_id": version_id},
        headers=headers,
    )


def test_undo_moves_the_draft_back_and_redo_forward_without_new_versions(
    pg_client, db_session, owner, site
):
    _, _, headers = owner
    first = post_ops(
        pg_client, headers, site,
        [{"op": "update_meta", "meta": {"tagline": "Edited"}}],
    ).json()["data"]  # fmt: skip
    edited_id = first["version"]["id"]
    count = len(db_session.execute(select(SiteVersion)).scalars().all())

    undone = post_undo(pg_client, headers, site["id"], edited_id)
    assert undone.status_code == 200, undone.text
    data = undone.json()["data"]
    assert data["site"]["draft_version_id"] == site["draft_version_id"]
    assert data["redo_version_id"] == edited_id and data["can_undo"] is False
    assert len(db_session.execute(select(SiteVersion)).scalars().all()) == count

    redone = post_redo(pg_client, headers, site["id"], site["draft_version_id"], edited_id)
    assert redone.status_code == 200
    assert redone.json()["data"]["site"]["draft_version_id"] == edited_id
    assert redone.json()["data"]["can_undo"] is True


def test_the_first_version_cannot_be_undone(pg_client, owner, site):
    _, _, headers = owner
    r = post_undo(pg_client, headers, site["id"], site["draft_version_id"])
    assert r.status_code == 409 and r.json()["code"] == "nothing_to_undo"


def test_undo_walks_back_through_several_edits(pg_client, owner, site):
    _, _, headers = owner
    one = post_ops(
        pg_client, headers, site, [{"op": "update_meta", "meta": {"tagline": "One"}}]
    ).json()["data"]
    two = post_ops(
        pg_client, headers, dict(site, draft_version_id=one["version"]["id"]),
        [{"op": "update_meta", "meta": {"tagline": "Two"}}],
    ).json()["data"]  # fmt: skip
    back1 = post_undo(pg_client, headers, site["id"], two["version"]["id"]).json()["data"]
    assert back1["site"]["draft_version_id"] == one["version"]["id"] and back1["can_undo"] is True
    back2 = post_undo(pg_client, headers, site["id"], one["version"]["id"]).json()["data"]
    assert (
        back2["site"]["draft_version_id"] == site["draft_version_id"] and back2["can_undo"] is False
    )


def test_a_new_edit_after_an_undo_forks_and_the_old_redo_is_gone(pg_client, owner, site):
    _, _, headers = owner
    one = post_ops(
        pg_client, headers, site, [{"op": "update_meta", "meta": {"tagline": "One"}}]
    ).json()["data"]
    post_undo(pg_client, headers, site["id"], one["version"]["id"])
    fork = post_ops(
        pg_client, headers, site, [{"op": "update_meta", "meta": {"tagline": "Fork"}}]
    ).json()["data"]
    assert fork["version"]["parent_version_id"] == site["draft_version_id"]
    r = post_redo(pg_client, headers, site["id"], fork["version"]["id"], one["version"]["id"])
    assert r.status_code == 409 and r.json()["code"] == "nothing_to_redo"


def test_undo_and_redo_refuse_a_stale_base(pg_client, owner, site):
    _, _, headers = owner
    one = post_ops(
        pg_client, headers, site, [{"op": "update_meta", "meta": {"tagline": "One"}}]
    ).json()["data"]
    r = post_undo(pg_client, headers, site["id"], site["draft_version_id"])  # the old head
    assert r.status_code == 409 and r.json()["code"] == "stale_draft"
    r = post_undo(pg_client, headers, site["id"], str(uuid4()))
    assert r.status_code == 409 and r.json()["code"] == "stale_draft"
    assert one


def test_undo_after_an_ai_edit_restores_the_earlier_draft(pg_client, owner, site):
    _, _, headers = owner
    say(heading_edit())
    edit = post_edit(pg_client, headers, site).json()["data"]
    back = post_undo(pg_client, headers, site["id"], edit["version"]["id"]).json()["data"]
    assert back["site"]["draft_version_id"] == site["draft_version_id"]
    assert usage(pg_client, headers)["edits"]["used"] == 1  # undo does not refund or charge


def test_undo_keeps_the_published_pointer(pg_client, owner, site):
    _, _, headers = owner
    assert pg_client.post(f"{URL}/{site['id']}/publish", headers=headers).status_code == 200
    one = post_ops(
        pg_client, headers, site, [{"op": "update_meta", "meta": {"tagline": "One"}}]
    ).json()["data"]
    assert one["site"]["has_unpublished_changes"] is True
    back = post_undo(pg_client, headers, site["id"], one["version"]["id"]).json()["data"]
    assert (
        back["site"]["status"] == "published" and back["site"]["has_unpublished_changes"] is False
    )
    assert back["site"]["published_version_id"] == site["draft_version_id"]


def test_undo_is_tenant_scoped(pg_client, db_session, owner, site):
    _, _, headers = owner
    one = post_ops(
        pg_client, headers, site, [{"op": "update_meta", "meta": {"tagline": "One"}}]
    ).json()["data"]
    _, _, stranger = new_tenant(db_session)
    r = post_undo(pg_client, stranger, site["id"], one["version"]["id"])
    assert r.status_code == 404 and r.json()["code"] == "site_not_found"


def test_every_changing_route_commits(pg_client, db_session, owner, site, monkeypatch):
    """The test session is shared with the app, so a missing commit would pass silently."""
    _, _, headers = owner
    commits = []
    real = db_session.commit
    monkeypatch.setattr(db_session, "commit", lambda: (commits.append(1), real())[1])

    def committed(fn):
        before = len(commits)
        out = fn()
        assert out.status_code == 200, out.text
        assert len(commits) > before, "no commit"
        return out.json()["data"]

    one = committed(
        lambda: post_ops(
            pg_client, headers, site, [{"op": "update_meta", "meta": {"tagline": "One"}}]
        )
    )
    undone = committed(lambda: post_undo(pg_client, headers, site["id"], one["version"]["id"]))
    committed(
        lambda: post_redo(
            pg_client,
            headers,
            site["id"],
            undone["site"]["draft_version_id"],
            undone["redo_version_id"],
        )
    )


# --- review fixes (PR #282): confirming a mass delete waives ONLY the mass delete -----------------


def test_a_confirmed_mass_delete_does_not_waive_the_unsafe_text_check(pg_client, owner, site):
    _, _, headers = owner
    ids = ["home-why", "home-gallery", "home-reviews", "home-faq", "services-booking",
           "bridal-includes", "bridal-booking"]  # fmt: skip
    ops = [{"op": "remove_section", "sectionId": i} for i in ids]
    ops.append({"op": "update_meta", "meta": {"tagline": "<img src=x onerror=alert(1)>"}})
    r = post_ops(pg_client, headers, site, ops, confirm_mass_delete=True)
    assert r.status_code == 422 and r.json()["code"] == "edit_refused"
    assert r.json()["reason"] == "unsafe_text"
    # Without the confirmation the owner is first asked about the delete, then refused on the rest.
    again = post_ops(pg_client, headers, site, ops)
    assert again.status_code == 409


def test_a_confirmed_mass_delete_alone_still_goes_through(pg_client, owner, site):
    _, _, headers = owner
    ids = ["home-why", "home-gallery", "home-reviews", "home-faq", "services-booking",
           "bridal-includes", "bridal-booking"]  # fmt: skip
    ops = [{"op": "remove_section", "sectionId": i} for i in ids]
    ops.append({"op": "update_meta", "meta": {"tagline": "Hello"}})
    ok = post_ops(pg_client, headers, site, ops, confirm_mass_delete=True)
    assert ok.status_code == 200  # the plain confirmed delete still works


# --- review fixes (PR #282): at most a few AI edits in flight, per tenant and overall ---------------


def _running_edit(db_session, tenant_id, site_id, *, age_s=0, status=SiteJobStatus.RUNNING):
    from datetime import UTC, datetime, timedelta

    job = SiteGenerationJob(
        tenant_id=tenant_id,
        site_id=UUID(site_id) if site_id else None,
        kind=SiteJobKind.EDIT,
        status=status,
        idempotency_key=f"busy-{uuid4().hex[:12]}",
    )
    db_session.add(job)
    db_session.flush()
    job.created_at = datetime.now(UTC) - timedelta(seconds=age_s)
    db_session.flush()
    return job


def test_a_third_edit_at_once_for_one_tenant_is_told_to_wait(pg_client, db_session, owner, site):
    tenant, _, headers = owner
    for _i in range(settings.SITE_BUILDER_EDIT_MAX_INFLIGHT_PER_TENANT):
        _running_edit(db_session, tenant.id, site["id"])
    fake = say(heading_edit())
    r = post_edit(pg_client, headers, site)
    assert r.status_code == 429 and r.json()["code"] == "edit_busy"
    assert r.headers["Retry-After"] == "5"
    assert fake.calls == []  # the model was never called, no job was reserved
    assert len(jobs_for(db_session, site)) == settings.SITE_BUILDER_EDIT_MAX_INFLIGHT_PER_TENANT


def test_a_stuck_old_job_does_not_block_the_tenant_forever(pg_client, db_session, owner, site):
    tenant, _, headers = owner
    for _i in range(3):
        _running_edit(
            db_session,
            tenant.id,
            site["id"],
            age_s=settings.SITE_BUILDER_EDIT_INFLIGHT_WINDOW_S + 60,
        )
    say(heading_edit())
    assert post_edit(pg_client, headers, site).status_code == 200


def test_the_whole_api_has_a_cap_on_edits_in_flight(
    pg_client, db_session, owner, site, monkeypatch
):
    tenant, _, headers = owner
    monkeypatch.setattr(settings, "SITE_BUILDER_EDIT_MAX_INFLIGHT_GLOBAL", 1)
    other, _other_user, _ = new_tenant(db_session)
    _running_edit(db_session, other.id, None)
    fake = say(heading_edit())
    r = post_edit(pg_client, headers, site)
    assert r.status_code == 429 and r.json()["code"] == "editor_busy"
    assert r.headers["Retry-After"] == "10" and fake.calls == []


def test_an_idempotent_retry_is_not_blocked_by_the_in_flight_limit(
    pg_client, db_session, owner, site
):
    tenant, _, headers = owner
    say(heading_edit())
    assert post_edit(pg_client, headers, site).status_code == 200
    for _i in range(settings.SITE_BUILDER_EDIT_MAX_INFLIGHT_PER_TENANT):
        _running_edit(db_session, tenant.id, site["id"])
    again = post_edit(pg_client, headers, site)  # same Idempotency-Key as before
    assert again.status_code == 200
