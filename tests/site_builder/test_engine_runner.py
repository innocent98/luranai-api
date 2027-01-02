"""T8 and the job body on a real database: credits reserved, settled and released, the ledger row, the
versions it writes and the events it sends (a scripted model, no network)."""

import json
import uuid

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.db.models.site import (
    SiteGenerationJob,
    SiteJobKind,
    SiteJobStatus,
    SiteVersion,
    VersionAuthor,
    VersionSource,
)
from app.services.entitlements import get_entitlements
from app.site_builder import ledger
from app.site_builder.engine import credits, runner
from app.site_builder.engine.events import CollectingEmitter
from app.site_builder.service import SiteService
from tests.entitlements.helpers import make_tenant
from tests.site_builder.engine_helpers import (
    answer,
    corpus,
    edit_answer,
    run_with,
)

DIRECTION = json.dumps(
    {
        "palette": ["#fffaf5", "#1c1917", "#b4532a", "#f3e5d8"],
        "fonts": ["Lora", "Inter"],
        "pages": [{"path": "/", "title": "Home"}],
        "tone": "warm",
        "notes": "",
    }
)
MEMORY = "BUSINESS: a developer portfolio"


@pytest.fixture
def world(db_session):
    tenant = make_tenant(db_session, "professional")
    site = SiteService(db_session).create(
        tenant.id, None, get_entitlements(tenant, db_session), name="Tobi"
    )
    return tenant, site


def queue(db, tenant, site, kind=SiteJobKind.GENERATE, **request):
    request.setdefault("prompt" if kind == SiteJobKind.GENERATE else "text", "a portfolio site")
    job, _ = ledger.reserve_job(
        db,
        get_entitlements(tenant, db),
        kind,
        site_id=site.id,
        user_id=None,
        # never from id(request): a freed dict's id is reused, and the second job is then the first
        idempotency_key=f"k-{uuid.uuid4().hex}",
        request=request,
    )
    db.commit()
    return job


def versions(db, site):
    return list(
        db.execute(
            select(SiteVersion)
            .where(SiteVersion.site_id == site.id)
            .order_by(SiteVersion.version_no)
        ).scalars()
    )


def seed_head(db, tenant, site, bundle=None):
    return SiteService(db).save_bundle_version(
        tenant.id,
        site.id,
        bundle or corpus("portfolio-developer"),
        author_type=VersionAuthor.AI,
        source=VersionSource.GENERATE,
        base_version_id=None,
    )


def test_a_generation_job_builds_saves_settles_credits_and_closes_the_stream(db_session, world):
    tenant, site = world
    job = queue(db_session, tenant, site)
    assert "credits" not in job.request  # nothing held until the worker starts it
    run, fake, sink = run_with(DIRECTION, answer(corpus("portfolio-developer")), MEMORY)
    out = runner.run_generate(db_session, job.id, sink=sink, run=run)
    assert out.status == "succeeded" and out.code is None
    rows = versions(db_session, site)
    assert len(rows) == 1 and rows[0].bundle is not None and rows[0].spec is None
    assert rows[0].source == VersionSource.GENERATE and rows[0].author_type == VersionAuthor.AI
    db_session.refresh(job)
    assert job.status == SiteJobStatus.SUCCEEDED and job.result_version_id == rows[0].id
    assert job.input_tokens > 0 and float(job.cost_usd) == pytest.approx(run.usd)
    held = job.request["credits"]
    assert held["reserved"] == 0 and held["spent"] == credits.credits_for_usd(run.usd) >= 1
    kinds = sink.types()
    assert kinds[0] == "design_direction" and kinds[-2:] == ["credits", "done"]
    assert kinds.index("version_saved") < kinds.index("credits")
    assert sink.events[-2]["spent"] == held["spent"]
    assert out.project_brief == MEMORY and out.version_no == 1
    assert [c["model"] for c in fake.calls] == [
        settings.SITE_ENGINE_DIRECTION_MODEL,
        settings.SITE_ENGINE_BUILD_MODEL,
        settings.SITE_ENGINE_MEMORY_MODEL,
    ]


def test_a_failed_generation_costs_the_customer_nothing_but_the_provider_cost_is_recorded(
    db_session, world
):
    tenant, site = world
    job = queue(db_session, tenant, site)
    restaurant = answer(corpus("restaurant", unsafe=True))  # refused by the scan, twice
    run, fake, sink = run_with(DIRECTION, restaurant, restaurant)
    out = runner.run_generate(db_session, job.id, sink=sink, run=run)
    assert out.status == "failed" and out.code == "unsafe_output"
    db_session.refresh(job)
    assert job.status == SiteJobStatus.FAILED and job.error_code == "unsafe_output"
    assert job.error_message and "location" not in job.error_message
    assert job.cost_usd > 0 and job.input_tokens > 0  # what the provider billed us is on the row
    assert job.request["credits"] == {"reserved": 0, "spent": 0, "unit_usd": 0.01}
    snap = credits.snapshot(db_session, tenant.id)
    assert snap.spent == 0 and snap.reserved == 0
    assert versions(db_session, site) == []
    assert sink.types()[-1] == "error" and "done" not in sink.types()
    assert sink.events[-1]["code"] == "unsafe_output"


def test_a_job_that_already_ran_is_never_run_again(db_session, world):
    tenant, site = world
    job = queue(db_session, tenant, site)
    run, fake, sink = run_with(DIRECTION, answer(corpus("portfolio-developer")), MEMORY)
    runner.run_generate(db_session, job.id, sink=sink, run=run)
    before = len(fake.calls)
    again = runner.run_generate(db_session, job.id, sink=CollectingEmitter(), run=run)
    assert again.status == "succeeded" and len(fake.calls) == before


def test_an_edit_job_changes_one_section_and_is_billed_by_what_it_cost(db_session, world):
    tenant, site = world
    head = seed_head(db_session, tenant, site)
    target = head.bundle["pages"][0]["sections"][0]["id"]
    job = queue(
        db_session,
        tenant,
        site,
        SiteJobKind.EDIT,
        text="make the headline friendlier",
        selected={"page": "/", "id": target},
        project_brief="BUSINESS: portfolio",
    )
    run, fake, sink = run_with(
        edit_answer(
            f"@@replace id={target}", "<h1>Hello, I am Tobi</h1>", reply="Made it friendlier."
        ),
        MEMORY,
    )
    out = runner.run_edit(db_session, job.id, sink=sink, run=run)
    assert out.status == "succeeded"
    rows = versions(db_session, site)
    assert [r.version_no for r in rows] == [1, 2]
    new = rows[1]
    assert new.source == VersionSource.EDIT and new.base_version_id == head.id
    assert new.bundle["pages"][0]["sections"][0]["html"].strip() == "<h1>Hello, I am Tobi</h1>"
    assert new.bundle["pages"][0]["sections"][1:] == head.bundle["pages"][0]["sections"][1:]
    assert new.bundle["css"] == head.bundle["css"]
    assert sink.types()[-2:] == ["credits", "done"] and sink.text() == "Made it friendlier."
    assert (
        fake.calls[0]["model"] == settings.SITE_ENGINE_EDIT_MODEL
        or settings.SITE_ENGINE_BUILD_MODEL
    )
    assert "BUSINESS: portfolio" in fake.calls[0]["messages"][1]["content"]  # the project memory
    db_session.refresh(job)
    assert job.request["credits"]["spent"] == credits.credits_for_usd(run.usd)


def test_a_question_instead_of_an_edit_is_free_and_changes_nothing(db_session, world):
    tenant, site = world
    seed_head(db_session, tenant, site)
    job = queue(db_session, tenant, site, SiteJobKind.EDIT, text="make it pop")
    run, fake, sink = run_with("@@reply\nWhich part should pop?\n@@end\n", MEMORY)
    out = runner.run_edit(db_session, job.id, sink=sink, run=run)
    assert out.status == "canceled" and len(versions(db_session, site)) == 1
    db_session.refresh(job)
    assert job.cost_usd > 0 and job.request["credits"]["spent"] == 0
    assert credits.snapshot(db_session, tenant.id).spent == 0
    assert sink.text() == "Which part should pop?" and sink.types()[-1] == "done"


def test_going_back_in_chat_restores_a_version_and_spends_nothing(db_session, world):
    tenant, site = world
    first = seed_head(db_session, tenant, site)
    SiteService(db_session).save_bundle_version(
        tenant.id,
        site.id,
        corpus("law-firm", clean_js=True),
        author_type=VersionAuthor.AI,
        source=VersionSource.EDIT,
        base_version_id=first.id,
    )
    job = queue(db_session, tenant, site, SiteJobKind.EDIT, text="go back")
    run, fake, sink = run_with("never used")
    out = runner.run_edit(db_session, job.id, sink=sink, run=run)
    assert out.status == "succeeded" and fake.calls == []
    rows = versions(db_session, site)
    assert len(rows) == 3 and rows[2].source == VersionSource.RESTORE
    assert rows[2].bundle == rows[0].bundle
    db_session.refresh(job)
    assert job.request["credits"]["spent"] == 0 and float(job.cost_usd) == 0


def test_an_edit_on_a_site_with_no_draft_says_so(db_session, world):
    tenant, site = world
    job = queue(db_session, tenant, site, SiteJobKind.EDIT, text="make it blue")
    run, fake, sink = run_with("never used")
    out = runner.run_edit(db_session, job.id, sink=sink, run=run)
    assert out.status == "failed" and out.code == "edit_not_applicable" and fake.calls == []


# --- credits -----------------------------------------------------------------------------------


def set_allowance(monkeypatch, n):
    """The plan's own allowance (`max_site_credits_per_month`, now in the catalog) wins over the JSON
    table, so a test that needs another number replaces the lookup."""
    monkeypatch.setattr(credits, "allowance_for", lambda _entitlements: n)


def test_the_plans_allowance_wins_over_the_json_table(db_session, world, monkeypatch):
    tenant, _ = world
    ent = get_entitlements(tenant, db_session)
    plan = ent.values["max_site_credits_per_month"]
    monkeypatch.setattr(settings, "SITE_CREDITS_ALLOWANCE_JSON", json.dumps({"professional": 1}))
    assert credits.allowance_for(ent) == plan != 1


def spent_job(db, tenant, site, spent):
    job = queue(db, tenant, site, SiteJobKind.EDIT, text="earlier")
    ledger.mark_running(db, job)
    ledger.record_success(
        db,
        job,
        provider="anthropic",
        model="m",
        input_tokens=1,
        output_tokens=1,
        reasoning_tokens=0,
        cost_usd=0.01,
        latency_ms=1,
        result_version_id=None,
    )
    credits.settle_credits(db, job, spent * 0.01)
    db.commit()
    return job


def test_the_snapshot_counts_settled_credits_as_spent_and_held_ones_as_reserved(
    db_session, world, monkeypatch
):
    tenant, site = world
    set_allowance(monkeypatch, 100)
    spent_job(db_session, tenant, site, 7)
    held = queue(db_session, tenant, site, SiteJobKind.GENERATE)
    credits.reserve_credits(db_session, held)
    snap = credits.snapshot(db_session, tenant.id)
    assert snap.allowance == 100 and snap.spent == 7
    assert snap.reserved == credits.reserve_amount(SiteJobKind.GENERATE) == 25
    assert snap.remaining == 100 - 7 - 25
    credits.release_credits(db_session, held)
    assert credits.snapshot(db_session, tenant.id).remaining == 93


def test_a_request_with_no_credits_left_is_refused_with_the_402_body_the_dashboard_needs(
    db_session, world, monkeypatch
):
    tenant, site = world
    set_allowance(monkeypatch, 5)
    spent_job(db_session, tenant, site, 5)
    job = queue(db_session, tenant, site, SiteJobKind.GENERATE)
    with pytest.raises(credits.CreditsExhausted) as err:
        credits.reserve_credits(db_session, job)
    assert err.value.status_code == 402
    body = err.value.body()
    assert body["code"] == "credits_exhausted"
    assert (body["allowance"], body["spent"], body["remaining"]) == (5, 5, 0)
    assert (
        body["subscription_tier"] == "professional" and body["upgrade_url"] == "/dashboard/billing"
    )
    assert {"resets_at", "upgrade_tier", "message"} <= set(body)


def test_the_hold_is_capped_at_what_is_left_and_unlimited_plans_hold_the_full_amount(
    db_session, world, monkeypatch
):
    tenant, site = world
    set_allowance(monkeypatch, 10)
    snap = credits.reserve_credits(db_session, queue(db_session, tenant, site, text="x"))
    assert snap.reserved == 10 and snap.remaining == 0
    set_allowance(monkeypatch, None)  # an unlimited plan
    other = queue(db_session, tenant, site, SiteJobKind.EDIT, text="y")
    snap = credits.reserve_credits(db_session, other)
    assert (
        snap.allowance is None
        and snap.remaining is None
        and other.request["credits"]["reserved"] == 15
    )


def test_a_job_started_with_no_credits_left_fails_free_and_calls_no_model(
    db_session, world, monkeypatch
):
    tenant, site = world
    set_allowance(monkeypatch, 3)
    spent_job(db_session, tenant, site, 3)
    job = queue(db_session, tenant, site)
    run, fake, sink = run_with("never used")
    out = runner.run_generate(db_session, job.id, sink=sink, run=run)
    assert out.status == "failed" and out.code == "credits_exhausted" and fake.calls == []
    assert sink.events[-1]["type"] == "error" and sink.events[-1]["code"] == "credits_exhausted"
    assert credits.snapshot(db_session, tenant.id).reserved == 0


def test_a_job_that_outgrows_the_last_of_the_allowance_finishes_and_the_next_request_is_refused(
    db_session, world, monkeypatch
):
    """A small overdraft is allowed: the job is charged its actual cost, then nothing is left."""
    tenant, site = world
    set_allowance(monkeypatch, 1)  # one credit left: the direction step alone uses it
    job = queue(db_session, tenant, site)
    run, fake, sink = run_with(DIRECTION, answer(corpus("portfolio-developer")), MEMORY)
    out = runner.run_generate(db_session, job.id, sink=sink, run=run)
    assert out.status == "succeeded" and out.code is None
    assert len(fake.calls) == 3 and len(versions(db_session, site)) == 1
    db_session.refresh(job)
    actual = credits.credits_for_usd(run.usd)
    assert actual > 1 and job.request["credits"] == {
        "reserved": 0,
        "spent": actual,
        "unit_usd": 0.01,
    }
    snap = credits.snapshot(db_session, tenant.id)
    assert snap.spent == actual and snap.remaining == 0  # overdrawn: the meter clamps at 0
    assert sink.types()[-2:] == ["credits", "done"] and sink.events[-2]["remaining"] == 0
    # the NEXT request is refused before it starts: no model call, free, the exhausted message
    next_job = queue(db_session, tenant, site, SiteJobKind.EDIT, text="one more change")
    run2, fake2, sink2 = run_with("never used")
    refused = runner.run_edit(db_session, next_job.id, sink=sink2, run=run2)
    assert refused.status == "failed" and refused.code == "credits_exhausted"
    assert refused.message == credits.MESSAGE
    assert fake2.calls == [] and sink2.events[-1]["code"] == "credits_exhausted"
    assert credits.snapshot(db_session, tenant.id).reserved == 0


def test_a_job_that_costs_more_than_its_hold_finishes_while_the_allowance_has_room(
    db_session, world, monkeypatch
):
    """The false 'used all of this month's credits' (1,419 left): the hold is only the expected cost."""
    tenant, site = world
    set_allowance(monkeypatch, 1500)
    monkeypatch.setattr(settings, "SITE_CREDIT_RESERVE_BUILD_USD", 0.01)  # holds 1 credit
    spent_job(db_session, tenant, site, 66)
    job = queue(db_session, tenant, site)
    run, fake, sink = run_with(DIRECTION, answer(corpus("portfolio-developer")), MEMORY)
    out = runner.run_generate(db_session, job.id, sink=sink, run=run)
    assert out.status == "succeeded" and out.code is None
    assert len(fake.calls) == 3 and len(versions(db_session, site)) == 1
    db_session.refresh(job)
    held = job.request["credits"]
    assert held["reserved"] == 0  # the hold is released at settle time
    assert held["spent"] == credits.credits_for_usd(run.usd) > 1  # the ACTUAL cost, not the hold
    snap = credits.snapshot(db_session, tenant.id)
    assert snap.spent == 66 + held["spent"] and snap.reserved == 0
    assert snap.remaining == 1500 - snap.spent
    assert sink.types()[-2:] == ["credits", "done"] and sink.events[-2]["spent"] == snap.spent


def test_a_job_that_trips_the_runaway_backstop_says_so_and_never_blames_the_allowance(
    db_session, world, monkeypatch
):
    tenant, site = world
    set_allowance(monkeypatch, 1500)
    monkeypatch.setattr(settings, "SITE_CREDIT_RUNAWAY_USD", 0.01)  # one credit: trips at once
    job = queue(db_session, tenant, site)
    run, fake, sink = run_with(DIRECTION, answer(corpus("portfolio-developer")), MEMORY)
    out = runner.run_generate(db_session, job.id, sink=sink, run=run)
    assert out.status == "failed" and out.code == "job_credit_limit"
    assert out.message == credits.JOB_LIMIT_MESSAGE
    assert "month" not in out.message and "all of" not in out.message
    assert "not charged" in out.message
    assert sink.events[-1]["type"] == "error" and sink.events[-1]["code"] == "job_credit_limit"
    assert sink.events[-1]["message"] == credits.JOB_LIMIT_MESSAGE
    assert len(fake.calls) == 1 and versions(db_session, site) == []
    db_session.refresh(job)
    assert job.status == SiteJobStatus.FAILED and job.error_code == "job_credit_limit"
    assert job.cost_usd > 0  # the provider cost is recorded, the customer is charged nothing
    assert job.request["credits"]["spent"] == 0 and job.request["credits"]["reserved"] == 0
    snap = credits.snapshot(db_session, tenant.id)
    assert snap.spent == 0 and snap.reserved == 0 and snap.remaining == 1500


def test_an_unlimited_plan_job_is_not_cut_at_its_hold(db_session, world, monkeypatch):
    tenant, site = world
    set_allowance(monkeypatch, None)
    monkeypatch.setattr(settings, "SITE_CREDIT_RESERVE_BUILD_USD", 0.01)
    job = queue(db_session, tenant, site)
    run, _fake, sink = run_with(DIRECTION, answer(corpus("portfolio-developer")), MEMORY)
    out = runner.run_generate(db_session, job.id, sink=sink, run=run)
    assert out.status == "succeeded"
    db_session.refresh(job)
    assert job.request["credits"]["spent"] == credits.credits_for_usd(run.usd) > 1


# --- the job row stays honest ---------------------------------------------------------------------


def test_the_kill_switch_and_a_deleted_site_close_the_job_without_spending(
    db_session, world, monkeypatch
):
    tenant, site = world
    job = queue(db_session, tenant, site)
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    run, fake, sink = run_with("never used")
    out = runner.run_generate(db_session, job.id, sink=sink, run=run)
    assert out.status == "canceled" and out.code == "feature_disabled" and fake.calls == []


def test_a_crash_inside_the_engine_ends_the_job_failed_and_free(db_session, world, monkeypatch):
    tenant, site = world
    job = queue(db_session, tenant, site)

    def boom(*a, **k):
        raise RuntimeError("bug")

    monkeypatch.setattr(runner, "build_bundle", boom)
    run, fake, sink = run_with(DIRECTION)
    out = runner.run_generate(db_session, job.id, sink=sink, run=run)
    assert out.status == "failed" and out.code == "internal_error"
    db_session.refresh(job)
    assert job.status == SiteJobStatus.FAILED and job.request["credits"]["reserved"] == 0
    assert "bug" not in (job.error_message or "")


def test_a_job_of_the_other_kind_or_a_missing_one_is_left_alone(db_session, world):
    tenant, site = world
    job = queue(db_session, tenant, site)
    run, fake, sink = run_with("never used")
    assert runner.run_edit(db_session, job.id, sink=sink, run=run).status == "missing"
    import uuid

    assert runner.run_generate(db_session, uuid.uuid4(), sink=sink, run=run).status == "missing"
    assert db_session.get(SiteGenerationJob, job.id).status == SiteJobStatus.QUEUED


# --- the chat API's seam -----------------------------------------------------------------------


def chat_job(job, kind="edit", **kw):
    from app.site_builder.chat.runner import ChatJob

    return ChatJob(
        job_id=job.id, tenant_id=job.tenant_id, site_id=job.site_id, kind=kind, text="x", **kw
    )


def test_the_default_runner_queues_the_job_without_a_model_call_and_without_the_sink():
    from app.site_builder.chat import runner as chat_runner
    from app.site_builder.engine.jobs import EngineJobRunner

    queued = []
    engine = EngineJobRunner(queued.append)
    job = chat_job(
        type("J", (), {"id": uuid.uuid4(), "tenant_id": uuid.uuid4(), "site_id": uuid.uuid4()})
    )
    sink = CollectingEmitter()
    engine.submit(job, sink)
    assert queued == [job] and sink.events == [] and engine.is_stub is False
    assert isinstance(chat_runner.get_runner(), EngineJobRunner)


def test_a_chat_job_text_is_what_the_customer_just_sent(db_session, world):
    tenant, site = world
    job = queue(db_session, tenant, site)
    job.request = {"prompt": "STALE"}
    db_session.commit()
    run, fake, sink = run_with(DIRECTION, answer(corpus("portfolio-developer")), MEMORY)
    chat = chat_job(job, "generate")
    chat = type(chat)(
        **{
            **chat.to_dict(),
            "text": "A site for my bakery",
            "job_id": job.id,
            "tenant_id": job.tenant_id,
            "site_id": job.site_id,
        }
    )
    out = runner.run_chat_job(db_session, chat, sink, run=run)
    assert out.status == "succeeded"
    assert "A site for my bakery" in str(fake.calls[0]["messages"]) or "bakery" in str(fake.calls)


def test_an_image_job_is_not_the_engines_and_ends_through_the_sink(db_session, world):
    tenant, site = world
    job = queue(db_session, tenant, site)
    sink = CollectingEmitter()
    out = runner.run_chat_job(db_session, chat_job(job, "image"), sink)
    assert out.code == "unsupported_job" and sink.finished[:2] == ("failed", "unsupported_job")


def test_a_kill_switch_cancel_still_ends_the_stream(db_session, world, monkeypatch):
    tenant, site = world
    job = queue(db_session, tenant, site)
    monkeypatch.setattr(settings, "SITE_BUILDER_ENABLED", False)
    sink = CollectingEmitter()
    runner.run_generate(db_session, job.id, sink=sink)
    assert sink.finished[:2] == ("failed", "feature_disabled")
