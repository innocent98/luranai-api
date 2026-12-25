"""Stream Q2: a build paints its key pictures (a faked provider and upload, no network)."""

import json
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.config import Settings, settings
from app.db.models.site import (
    AssetSource,
    SiteAsset,
    SiteGenerationJob,
    SiteJobKind,
    SiteJobStatus,
    SiteVersion,
)
from app.services.entitlements import get_entitlements
from app.site_builder import ledger, usage
from app.site_builder.bundle.model import Bundle, SlotFilled, SlotNone
from app.site_builder.chat import images
from app.site_builder.chat.images import GeneratedImage, ImageError
from app.site_builder.chat.service import image_credits
from app.site_builder.engine import credits, pictures, runner
from app.site_builder.service import SiteService
from app.utils.cloudinary_client import cloudinary_manager
from tests.entitlements.helpers import make_tenant
from tests.site_builder.engine_helpers import answer, brief, corpus, run_with

DIRECTION = json.dumps(
    {
        "palette": ["#fffaf5", "#1c1917", "#b4532a", "#f3e5d8"],
        "fonts": ["Lora", "Inter"],
        "pages": [{"path": "/", "title": "Home"}],
        "tone": "warm",
        "notes": "",
    }
)
MEMORY = "BUSINESS: a restaurant"


class FakeImages:
    def __init__(self, fail: str | None = None, fail_for: str | None = None) -> None:
        self.prompts: list[str] = []
        self.fail, self.fail_for = fail, fail_for

    def generate(self, prompt: str) -> GeneratedImage:
        self.prompts.append(prompt)
        if self.fail or (self.fail_for and self.fail_for in prompt):
            raise ImageError(self.fail or "image_failed")
        return GeneratedImage(b"jpeg-bytes", Decimal("0.04"), "fake", "fake-image")


@pytest.fixture
def ai(monkeypatch):
    monkeypatch.setattr(settings, "SITE_AI_IMAGES_ENABLED", True)
    fake = FakeImages()
    images.set_image_client(fake)
    uploads: list[str] = []

    def upload(data, tenant_id, site_id, *, generated=False):
        uploads.append(str(site_id))
        n = len(uploads)
        return {
            "url": f"https://res.cloudinary.com/example/image/upload/{n}.jpg",
            "public_id": f"luran/sites/{n}",
            "width": 1536,
            "height": 1024,
            "bytes": 9000,
        }, None

    monkeypatch.setattr(cloudinary_manager, "upload_site_image", upload)
    yield fake
    images.set_image_client(None)


def world(db, tier="professional"):
    tenant = make_tenant(db, tier)
    site = SiteService(db).create(
        tenant.id, None, get_entitlements(tenant, db), name="Mama Put Kitchen"
    )
    return tenant, site


def queue(db, tenant, site):
    job, _ = ledger.reserve_job(
        db,
        get_entitlements(tenant, db),
        SiteJobKind.GENERATE,
        site_id=site.id,
        user_id=None,
        idempotency_key=f"k-{site.id}",
        request={"prompt": "a site for my restaurant"},
    )
    db.commit()
    return job


def build(db, tenant, site, name="restaurant"):
    job = queue(db, tenant, site)
    run, _fake, sink = run_with(DIRECTION, answer(corpus(name)), MEMORY)
    out = runner.run_generate(db, job.id, sink=sink, run=run)
    return job, out, sink


def head_bundle(db, site):
    db.refresh(site)
    version = db.get(SiteVersion, site.draft_version_id)
    return Bundle.model_validate(version.bundle)


def image_jobs(db, tenant):
    return list(
        db.execute(
            select(SiteGenerationJob).where(
                SiteGenerationJob.tenant_id == tenant.id,
                SiteGenerationJob.kind == SiteJobKind.IMAGE,
            )
        ).scalars()
    )


# --- the defaults ------------------------------------------------------------------------------


def test_pictures_are_on_by_default_with_a_live_model():
    fields = Settings.model_fields
    assert fields["SITE_AI_IMAGES_ENABLED"].default is True
    assert fields["SITE_AI_IMAGE_MODEL"].default == "gpt-image-2.6-flare"
    assert images.DEFAULT_MODEL == "gpt-image-2.6-flare"  # gpt-image-1 was shut down upstream
    assert fields["SITE_AI_IMAGE_SIZE"].default == "1536x1024"
    assert image_credits() == 4  # USD 0.04 at USD 0.01 a credit


# --- choosing the slots -------------------------------------------------------------------------


def test_the_hero_is_painted_first_then_page_order_and_never_a_person_or_a_logo():
    bundle = corpus("portfolio-developer")
    chosen = pictures.pick_slots(bundle, 10)
    assert [s.slot for s in chosen] == ["work-one", "work-two", "work-three", "work-four"]
    assert [s.slot for s in pictures.pick_slots(bundle, 2)] == ["work-one", "work-two"]
    assert pictures.pick_slots(bundle, 0) == []


def test_a_slot_the_owner_filled_is_never_repainted_and_people_are_skipped():
    bundle = corpus("portfolio-developer")
    doc = bundle.model_dump(mode="json")
    doc["assets"][0]["source"] = {"kind": "upload", "ref": "11111111-1111-1111-1111-111111111111"}
    doc["assets"][1]["slot"] = "team-photo"
    doc["pages"][0]["sections"][1]["html"] = doc["pages"][0]["sections"][1]["html"].replace(
        'data-slot="work-two"', 'data-slot="team-photo"'
    )
    doc["assets"][2]["alt"] = "Portrait of the founder"
    out = Bundle.model_validate(doc)
    assert [s.slot for s in pictures.pick_slots(out, 10)] == ["work-four"]


@pytest.mark.parametrize(
    ("plan_limit", "expected"),
    [(None, 6), (0, 0), (1, 1), (2, 1), (8, 4), (50, 6), (80, 6)],
)
def test_one_build_never_spends_more_than_half_a_months_pictures(plan_limit, expected):
    assert pictures.per_build_limit(plan_limit) == expected


def test_the_prompt_carries_the_slot_description_the_business_and_the_house_style():
    b = brief(business={"name": "Mama Put Kitchen", "industry": "Restaurant"})
    prompt = pictures.picture_prompt("A plate of jollof rice", b)
    assert prompt.startswith("A plate of jollof rice.")
    assert "Mama Put Kitchen, Restaurant" in prompt and "no text" in prompt


# --- a build paints, settles and records ----------------------------------------------------------


def test_a_build_fills_its_key_picture_and_the_ledger_charges_it_honestly(db_session, ai):
    tenant, site = world(db_session)
    job, out, sink = build(db_session, tenant, site)
    assert out.status == "succeeded"
    bundle = head_bundle(db_session, site)
    slot = next(s for s in bundle.assets if s.slot == "hero-plate")
    assert isinstance(slot.source, SlotFilled) and slot.source.kind == "generated"
    asset = db_session.get(SiteAsset, slot.source.ref)
    assert asset.source == AssetSource.GENERATED and asset.site_id == site.id
    assert asset.url.startswith("https://res.cloudinary.com/")
    assert "jollof rice" in ai.prompts[0] and "Mama Put Kitchen" in ai.prompts[0]
    # One version: the first save already holds the picture.
    assert (
        len(db_session.execute(select(SiteVersion).where(SiteVersion.site_id == site.id)).all())
        == 1
    )
    rows = image_jobs(db_session, tenant)
    assert len(rows) == 1 and rows[0].status == SiteJobStatus.SUCCEEDED
    assert rows[0].site_id == site.id and float(rows[0].cost_usd) == pytest.approx(0.04)
    assert rows[0].request["slot"] == "hero-plate" and rows[0].request["build_job_id"] == str(
        job.id
    )
    assert rows[0].request["credits"]["spent"] == 4
    # It counts against the plan's pictures and against the credits (build cost + 4), on both ledgers.
    assert usage.count_jobs(db_session, tenant.id, SiteJobKind.IMAGE) == 1
    db_session.refresh(job)
    build_credits = job.request["credits"]["spent"]
    assert usage.credits_spent(db_session, tenant.id) == build_credits + 4
    snap = credits.snapshot(db_session, tenant.id)
    assert snap.spent == build_credits + 4
    done = [e for e in sink.events if e["type"] == "credits"][-1]
    assert done["spent"] == build_credits + 4


def test_a_provider_failure_leaves_the_slots_empty_and_the_build_succeeds_free_of_picture_cost(
    db_session, ai, monkeypatch
):
    tenant, site = world(db_session)
    images.set_image_client(FakeImages(fail="image_failed"))
    job, out, _ = build(db_session, tenant, site)
    assert out.status == "succeeded"
    bundle = head_bundle(db_session, site)
    assert all(isinstance(s.source, SlotNone) for s in bundle.assets)
    # The provider made nothing: nothing is charged, but each try is a free failed row with its reason
    # (so a staging failure is visible on the ledger, not silent).
    rows = image_jobs(db_session, tenant)
    assert rows and all(r.status == SiteJobStatus.FAILED and float(r.cost_usd) == 0 for r in rows)
    assert {r.error_code for r in rows} == {"image_failed"}
    assert usage.count_jobs(db_session, tenant.id, SiteJobKind.IMAGE) == 0
    db_session.refresh(job)
    assert usage.credits_spent(db_session, tenant.id) == job.request["credits"]["spent"]
    assert job.request["pictures"]["failed"][0]["code"] == "image_failed"


def test_a_crash_inside_the_picture_step_never_fails_the_build(db_session, ai, monkeypatch):
    tenant, site = world(db_session)

    def boom(*_a, **_k):
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(pictures, "_generate_all", boom)
    _, out, _ = build(db_session, tenant, site)
    assert out.status == "succeeded"
    assert all(isinstance(s.source, SlotNone) for s in head_bundle(db_session, site).assets)


def test_one_failed_picture_does_not_stop_the_others(db_session, ai):
    tenant, site = world(db_session)
    images.set_image_client(FakeImages(fail_for="Ledgerly"))
    _, out, _ = build(db_session, tenant, site, name="portfolio-developer")
    assert out.status == "succeeded"
    got = {s.slot: s.source.kind for s in head_bundle(db_session, site).assets}
    assert got == {
        "work-one": "none",
        "work-two": "generated",
        "work-three": "generated",
        "work-four": "generated",
    }
    rows = image_jobs(db_session, tenant)
    assert len([r for r in rows if r.status == SiteJobStatus.SUCCEEDED]) == 3
    assert [r.error_code for r in rows if r.status == SiteJobStatus.FAILED] == ["image_failed"]


# --- plan and allowance --------------------------------------------------------------------------


def test_a_plan_with_no_pictures_asks_the_provider_for_nothing(db_session, ai, monkeypatch):
    tenant, site = world(db_session, "professional")
    monkeypatch.setattr(
        pictures.Entitlements, "limit", lambda self, key: 0 if key == "site_ai_images" else None
    )
    _, out, _ = build(db_session, tenant, site)
    assert out.status == "succeeded" and ai.prompts == []
    assert all(isinstance(s.source, SlotNone) for s in head_bundle(db_session, site).assets)


def test_a_build_stops_at_what_is_left_of_the_months_pictures(db_session, ai, monkeypatch):
    tenant, site = world(db_session)
    ent = get_entitlements(tenant, db_session)
    plan_limit = ent.limit("site_ai_images")
    for _ in range(plan_limit - 1):  # one picture left this month
        db_session.add(
            SiteGenerationJob(
                tenant_id=tenant.id,
                site_id=site.id,
                kind=SiteJobKind.IMAGE,
                status=SiteJobStatus.SUCCEEDED,
                cost_usd=Decimal("0.04"),
            )
        )
    db_session.commit()
    assert pictures.affordable(db_session, tenant.id, ent, 0.0, 6) == 1
    _, out, _ = build(db_session, tenant, site, name="portfolio-developer")
    assert out.status == "succeeded" and len(ai.prompts) == 1


def test_a_build_does_not_start_pictures_the_credit_allowance_cannot_pay_for(
    db_session, ai, monkeypatch
):
    tenant, site = world(db_session)
    ent = get_entitlements(tenant, db_session)
    allowance = ent.limit("site_credits")
    monkeypatch.setattr(usage, "credits_spent", lambda *_a, **_k: allowance - 9)
    # 9 credits left after the build's own cost (0.0 here): two pictures at 4 credits, not three.
    assert pictures.affordable(db_session, tenant.id, ent, 0.0, 6) == 2
    # With the build's own 3 credits counted too, only 6 are left: one picture.
    assert pictures.affordable(db_session, tenant.id, ent, 0.03, 6) == 1
    monkeypatch.setattr(usage, "credits_spent", lambda *_a, **_k: allowance)
    assert pictures.affordable(db_session, tenant.id, ent, 0.0, 6) == 0


def test_the_switch_off_means_no_provider_call_and_no_rows(db_session, ai, monkeypatch):
    tenant, site = world(db_session)
    monkeypatch.setattr(settings, "SITE_AI_IMAGES_ENABLED", False)
    _, out, _ = build(db_session, tenant, site)
    assert out.status == "succeeded" and ai.prompts == []
    assert image_jobs(db_session, tenant) == []


def test_a_build_short_of_time_skips_the_pictures(db_session, ai, monkeypatch):
    tenant, site = world(db_session)
    monkeypatch.setattr(pictures, "PICTURE_SECONDS", 10**6)
    _, out, _ = build(db_session, tenant, site)
    assert out.status == "succeeded" and ai.prompts == []


# --- pictures that were paid for but not delivered ----------------------------------------------------


def test_a_picture_made_but_not_stored_is_a_free_failed_row_that_keeps_its_cost(
    db_session, ai, monkeypatch
):
    tenant, site = world(db_session)
    monkeypatch.setattr(
        cloudinary_manager, "upload_site_image", lambda *a, **k: (None, "storage down")
    )
    job, out, _ = build(db_session, tenant, site)
    assert out.status == "succeeded"
    assert all(isinstance(s.source, SlotNone) for s in head_bundle(db_session, site).assets)
    rows = image_jobs(db_session, tenant)
    assert len(rows) == 1 and rows[0].status == SiteJobStatus.FAILED
    assert rows[0].error_code == "upload_failed" and float(rows[0].cost_usd) == pytest.approx(0.04)
    assert usage.count_jobs(db_session, tenant.id, SiteJobKind.IMAGE) == 0  # not against the cap
    db_session.refresh(job)
    assert usage.credits_spent(db_session, tenant.id) == job.request["credits"]["spent"]  # free


def test_a_picture_that_comes_too_late_is_recorded_at_the_configured_price(
    db_session, ai, monkeypatch
):
    tenant, site = world(db_session)
    monkeypatch.setattr(settings, "SITE_AI_BUILD_IMAGES_TIME_BUDGET_S", 0)
    import threading

    gate = threading.Event()

    class Slow(FakeImages):
        def generate(self, prompt):
            gate.wait(5)
            return super().generate(prompt)

    images.set_image_client(Slow())
    _, out, _ = build(db_session, tenant, site)
    gate.set()
    assert out.status == "succeeded"
    assert all(isinstance(s.source, SlotNone) for s in head_bundle(db_session, site).assets)
    rows = image_jobs(db_session, tenant)
    assert [(r.status, r.error_code) for r in rows] == [(SiteJobStatus.FAILED, "timed_out")]
    assert float(rows[0].cost_usd) == pytest.approx(0.04)


def test_the_allowance_is_checked_again_before_the_rows_are_written(db_session, ai, monkeypatch):
    tenant, site = world(db_session)
    real = pictures.affordable
    calls = []

    def affordable(db, tenant_id, ent, usd, wanted, own=0):
        calls.append(wanted)
        return real(db, tenant_id, ent, usd, wanted, own) if len(calls) == 1 else 1

    monkeypatch.setattr(pictures, "affordable", affordable)  # a concurrent build took the rest
    _, out, _ = build(db_session, tenant, site, name="portfolio-developer")
    assert out.status == "succeeded" and calls == [4, 4]
    got = [s.source.kind for s in head_bundle(db_session, site).assets]
    assert got.count("generated") == 1
    rows = image_jobs(db_session, tenant)
    states = sorted((r.status.value, r.error_code or "") for r in rows)
    assert states == [("failed", "over_allowance")] * 3 + [("succeeded", "")]
    assert usage.count_jobs(db_session, tenant.id, SiteJobKind.IMAGE) == 1


def test_a_build_that_fails_after_its_pictures_keeps_their_cost_and_charges_nothing(
    db_session, ai, monkeypatch
):
    tenant, site = world(db_session)

    def die(*_a, **_k):
        raise credits.CreditsRanOut(1)

    monkeypatch.setattr(runner, "update_project_brief", die)
    job, out, _ = build(db_session, tenant, site)
    assert out.status == "failed"
    db_session.refresh(job)
    assert image_jobs(db_session, tenant) == []  # rolled back with the build
    assert float(job.cost_usd) >= 0.04 + 0.0001  # the picture's USD 0.04 is on the failed build row
    assert usage.credits_spent(db_session, tenant.id) == 0


def test_credits_other_running_jobs_hold_are_not_given_to_pictures(db_session, ai):
    tenant, site = world(db_session)
    ent = get_entitlements(tenant, db_session)
    allowance = ent.limit("site_credits")
    other = SiteGenerationJob(
        tenant_id=tenant.id,
        site_id=site.id,
        kind=SiteJobKind.EDIT,
        status=SiteJobStatus.RUNNING,
        request={"credits": {"reserved": allowance - 8, "spent": 0}},
    )
    db_session.add(other)
    db_session.commit()
    # 8 credits are free once the other job's hold is counted: two pictures at 4.
    assert pictures.affordable(db_session, tenant.id, ent, 0.0, 6) == 2
    # This build's own hold is replaced by its real cost, not counted twice.
    assert pictures.affordable(db_session, tenant.id, ent, 0.0, 6, own_reserved=allowance - 8) == 6


def test_undelivered_build_pictures_never_count_toward_the_failed_job_cap(db_session):
    tenant, site = world(db_session)
    for auto in ("build", None):
        db_session.add(
            SiteGenerationJob(
                tenant_id=tenant.id,
                site_id=site.id,
                kind=SiteJobKind.IMAGE,
                status=SiteJobStatus.FAILED,
                cost_usd=Decimal("0.04"),
                request={"auto": auto} if auto else None,
            )
        )
    db_session.commit()
    assert (
        usage.count_failed_jobs(db_session, tenant.id, SiteJobKind.IMAGE) == 1
    )  # the editor's one
