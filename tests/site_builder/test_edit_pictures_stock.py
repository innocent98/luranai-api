"""Stream Q8: edits paint pictures, free stock photos, visible failures, and the stand-in note once per site
(a faked image provider, a faked stock client and a faked upload: no network)."""

from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.db.models.site import (
    AssetSource,
    SiteAsset,
    SiteGenerationJob,
    SiteJobKind,
    SiteJobStatus,
    VersionAuthor,
    VersionSource,
)
from app.services.entitlements import get_entitlements
from app.site_builder import public, stock
from app.site_builder.bundle.model import Bundle, Slot, SlotFilled
from app.site_builder.chat import images
from app.site_builder.chat.images import GeneratedImage, ImageError, classify_openai_error
from app.site_builder.engine import pictures, runner
from app.site_builder.engine.edit import edit_messages
from app.site_builder.engine.directives import keep_filled_slots, stock_requests
from app.site_builder.service import SiteService
from app.utils.cloudinary_client import cloudinary_manager
from tests.entitlements.helpers import make_tenant
from tests.site_builder.engine_helpers import brief, corpus, edit_answer, run_with
from tests.site_builder.test_engine_runner import MEMORY, queue, seed_head, versions


class FakeImages:
    def __init__(self, fail: str | None = None, detail: str = "") -> None:
        self.prompts: list[str] = []
        self.fail, self.detail = fail, detail

    def generate(self, prompt: str) -> GeneratedImage:
        self.prompts.append(prompt)
        if self.fail:
            raise ImageError(self.fail, self.detail)
        return GeneratedImage(b"jpeg-bytes", Decimal("0.04"), "fake", "fake-image")


class FakeStock:
    def __init__(self, fail: str | None = None) -> None:
        self.queries: list[str] = []
        self.fail = fail

    def find(self, query: str, exclude: frozenset[str] = frozenset()) -> stock.StockPhoto:
        self.queries.append(query)
        if self.fail:
            raise stock.StockError(self.fail)
        n = len(self.queries)
        return stock.StockPhoto(
            data=b"stock-bytes",
            provider="pexels",
            external_id=f"p{n}",
            photographer="Ada Lens",
            photographer_url="https://www.pexels.com/@ada-lens",
            page_url=f"https://www.pexels.com/photo/{n}/",
        )


@pytest.fixture
def uploads(monkeypatch):
    seen: list[dict] = []

    def upload(data, tenant_id, site_id, *, generated=False, kind=None):
        seen.append({"kind": kind or ("generated" if generated else "uploads"), "data": data})
        n = len(seen)
        return {
            "url": f"https://res.cloudinary.com/example/image/upload/{n}.jpg",
            "public_id": f"luran/sites/{n}",
            "width": 1536,
            "height": 1024,
            "bytes": 9000,
        }, None

    monkeypatch.setattr(cloudinary_manager, "upload_site_image", upload)
    return seen


@pytest.fixture
def ai(monkeypatch, uploads):
    monkeypatch.setattr(settings, "SITE_AI_IMAGES_ENABLED", True)
    fake = FakeImages()
    images.set_image_client(fake)
    yield fake
    images.set_image_client(None)


@pytest.fixture
def stock_on(monkeypatch):
    monkeypatch.setattr(settings, "SITE_STOCK_PHOTOS_ENABLED", True)
    fake = FakeStock()
    stock.set_stock_client(fake)
    yield fake
    stock.set_stock_client(None)


@pytest.fixture
def world(db_session):
    tenant = make_tenant(db_session, "professional")
    site = SiteService(db_session).create(
        tenant.id, None, get_entitlements(tenant, db_session), name="Tobi"
    )
    return tenant, site


def do_edit(db, tenant, site, text, *blocks, reply="Done."):
    job = queue(db, tenant, site, SiteJobKind.EDIT, text=text, project_brief="BUSINESS: portfolio")
    run, fake, sink = run_with(edit_answer(*blocks, reply=reply), MEMORY)
    out = runner.run_edit(db, job.id, sink=sink, run=run)
    db.refresh(job)
    return job, out, sink


def head(db, site):
    db.refresh(site)
    return Bundle.model_validate(versions(db, site)[-1].bundle)


def kinds(bundle):
    return {s.slot: s.source.kind for s in bundle.assets}


def image_rows(db, tenant):
    return list(
        db.execute(
            select(SiteGenerationJob).where(
                SiteGenerationJob.tenant_id == tenant.id,
                SiteGenerationJob.kind == SiteJobKind.IMAGE,
            )
        ).scalars()
    )


# --- A: an edit paints the empty slots it describes ------------------------------------------------


def test_an_edit_that_redescribes_a_slot_paints_it_and_says_so(db_session, world, ai):
    tenant, site = world
    seed_head(db_session, tenant, site)
    job, out, sink = do_edit(
        db_session,
        tenant,
        site,
        "make the hero more artistic, with related images",
        '@@slot id=work-one alt="Tilted prints on a wooden desk"',
        reply="I redesigned it.",
    )
    assert out.status == "succeeded"
    bundle = head(db_session, site)
    assert kinds(bundle)["work-one"] == "generated"
    # Every empty slot is painted when the owner is asking about pictures (cap: SITE_AI_EDIT_IMAGES_MAX).
    assert sorted(k for k, v in kinds(bundle).items() if v == "generated") == [
        "work-four", "work-one", "work-three", "work-two",
    ]  # fmt: skip
    assert any("Tilted prints" in p for p in ai.prompts)
    rows = image_rows(db_session, tenant)
    assert len(rows) == 4 and all(r.request["auto"] == "edit" for r in rows)
    assert all(r.status == SiteJobStatus.SUCCEEDED for r in rows)
    assert "I made 4 AI pictures" in sink.text() and sink.text().startswith("I redesigned it.")
    assert job.request["pictures"]["generated"] == [
        "work-one",
        "work-two",
        "work-three",
        "work-four",
    ]
    assert job.request["pictures"]["notice"] is True
    assert "stand-ins" in sink.text()  # the once-per-site note


def test_an_edit_that_is_not_about_pictures_paints_nothing(db_session, world, ai):
    tenant, site = world
    seed_head(db_session, tenant, site)
    target = head(db_session, site).pages[0].sections[0].id
    _, out, sink = do_edit(
        db_session,
        tenant,
        site,
        "make the headline friendlier",
        f"@@replace id={target}",
        "<h1>Hi</h1>",
    )
    assert out.status == "succeeded" and ai.prompts == []
    assert "AI picture" not in sink.text()
    assert all(v == "none" for v in kinds(head(db_session, site)).values())


def test_a_new_slot_added_by_an_edit_is_painted_without_the_owner_asking(db_session, world, ai):
    tenant, site = world
    seed_head(db_session, tenant, site)
    page = head(db_session, site).pages[0]
    _, out, sink = do_edit(
        db_session,
        tenant,
        site,
        "add a gallery section",
        f"@@add_after page={page.path} after={page.sections[0].id} id=gallery-strip",
        '<section><img data-slot="gallery-one" alt="Rows of framed prints"></section>',
    )
    assert out.status == "succeeded"
    assert kinds(head(db_session, site))["gallery-one"] == "generated"
    assert [p for p in ai.prompts if "framed prints" in p]
    assert len(ai.prompts) == 1  # the old empty slots were not touched


def test_an_owner_upload_is_never_replaced_by_a_redescription(db_session, world, ai):
    tenant, site = world
    seed_head(db_session, tenant, site)
    asset = SiteAsset(
        site_id=site.id,
        tenant_id=tenant.id,
        source=AssetSource.UPLOAD,
        url="https://res.cloudinary.com/example/image/upload/mine.jpg",
    )
    db_session.add(asset)
    db_session.flush()
    current = head(db_session, site)
    mine = current.model_copy(
        update={
            "assets": [
                (
                    Slot(
                        slot="work-one",
                        alt="Mine",
                        source=SlotFilled(kind="upload", ref=str(asset.id)),
                    )
                    if s.slot == "work-one"
                    else s
                )
                for s in current.assets
            ]
        }
    )
    SiteService(db_session).save_bundle_version(
        tenant.id, site.id, mine, author_type=VersionAuthor.USER, source=VersionSource.DIRECT,
        base_version_id=versions(db_session, site)[-1].id,
    )  # fmt: skip
    _, out, _ = do_edit(
        db_session, tenant, site, "describe the images better", '@@slot id=work-one alt="New words"'
    )
    assert out.status == "succeeded"
    slot = next(s for s in head(db_session, site).assets if s.slot == "work-one")
    assert slot.source.kind == "upload" and slot.source.ref == str(asset.id)
    assert slot.alt == "New words"  # the description changed, the picture stayed
    assert not any("New words" in p for p in ai.prompts)


def test_people_slots_are_left_empty_and_the_reply_says_why(db_session, world, ai):
    tenant, site = world
    seed_head(db_session, tenant, site)
    page = head(db_session, site).pages[0]
    _, _, sink = do_edit(
        db_session,
        tenant,
        site,
        "add a team section with pictures",
        f"@@add_after page={page.path} after={page.sections[0].id} id=team-band",
        '<section><img data-slot="team-photo" alt="The founder smiling"></section>',
    )
    assert kinds(head(db_session, site))["team-photo"] == "none"
    assert "left team photo empty on purpose" in sink.text()
    assert not any("founder" in p for p in ai.prompts)


# --- A: failures are visible --------------------------------------------------------------------


def test_a_provider_refusal_never_fails_the_edit_and_names_its_cause(
    db_session, world, monkeypatch, uploads
):
    tenant, site = world
    seed_head(db_session, tenant, site)
    monkeypatch.setattr(settings, "SITE_AI_IMAGES_ENABLED", True)
    images.set_image_client(
        FakeImages("image_org_unverified", "PermissionDeniedError http=403 code=-")
    )
    try:
        job, out, sink = do_edit(
            db_session,
            tenant,
            site,
            "add pictures to the work section",
            '@@slot id=work-one alt="A desk"',
        )
    finally:
        images.set_image_client(None)
    assert out.status == "succeeded"  # the edit stands
    assert "still has to be approved" in sink.text()
    assert "stand-ins" not in sink.text()  # nothing was made, so no stand-in note
    failed = job.request["pictures"]["failed"]
    assert {f["code"] for f in failed} == {"image_org_unverified"}
    rows = image_rows(db_session, tenant)
    assert rows and {r.error_code for r in rows} == {"image_org_unverified"}
    assert rows[0].request["detail"].startswith("PermissionDeniedError http=403")
    assert all(float(r.cost_usd) == 0 and r.status == SiteJobStatus.FAILED for r in rows)


def test_a_spent_picture_allowance_is_named_in_the_reply(db_session, world, ai, monkeypatch):
    tenant, site = world
    seed_head(db_session, tenant, site)
    monkeypatch.setattr(
        pictures.Entitlements, "limit", lambda self, key: 0 if key == "site_ai_images" else None
    )
    _, out, sink = do_edit(
        db_session, tenant, site, "add pictures", '@@slot id=work-one alt="A desk"'
    )
    assert out.status == "succeeded" and ai.prompts == []
    assert "your plan does not include AI pictures" in sink.text()


def test_the_stand_in_note_is_said_once_per_site(db_session, world, ai):
    tenant, site = world
    seed_head(db_session, tenant, site)
    _, _, first = do_edit(
        db_session, tenant, site, "add pictures to the work area", '@@slot id=work-one alt="One"'
    )
    assert first.text().count("stand-ins") == 1
    assert "portfolio" not in first.text()  # not a portfolio industry in this brief: the plain note
    _, _, second = do_edit(
        db_session, tenant, site, "more pictures please", '@@slot id=work-two alt="Two"'
    )
    assert "stand-ins" not in second.text()


def test_a_portfolio_site_gets_the_one_honest_note(db_session, world, ai):
    note = pictures.PictureReport(slots=["hero-photo"], first_pictures=True).note(
        brief(business={"industry": "Photography portfolio"}), asked=True
    )
    assert "portfolio site" in note and "your own work" in note
    again = pictures.PictureReport(slots=["hero-photo"], first_pictures=False).note(
        brief(), asked=True
    )
    assert "stand-ins" not in again and "I made 1 AI picture (hero photo)" in again


# --- B: free stock photos ---------------------------------------------------------------------------


def test_a_stock_photo_fills_the_slot_and_costs_nothing(db_session, world, ai, stock_on, uploads):
    tenant, site = world
    seed_head(db_session, tenant, site)
    job, out, sink = do_edit(
        db_session,
        tenant,
        site,
        "use free stock photos for the first work image",
        '@@slot id=work-one alt="A studio desk" stock="photographer studio desk"',
    )
    assert out.status == "succeeded"
    assert stock_on.queries == ["photographer studio desk"]
    assert ai.prompts == []  # the owner chose the free route: no AI picture, no credits
    assert image_rows(db_session, tenant) == []
    slot = next(s for s in head(db_session, site).assets if s.slot == "work-one")
    assert slot.source.kind == "upload"  # the bundle contract has no `stock` kind
    asset = db_session.get(SiteAsset, slot.source.ref)
    assert asset.source == AssetSource.STOCK
    assert asset.credit == {
        "provider": "pexels",
        "photographer": "Ada Lens",
        "photographer_url": "https://www.pexels.com/@ada-lens",
        "page_url": "https://www.pexels.com/photo/1/",
    }
    assert uploads[0]["kind"] == "stock" and uploads[0]["data"] == b"stock-bytes"
    assert "I added 1 free stock photo from Pexels (work one)" in sink.text()
    assert job.request["pictures"]["stock"] == ["work-one"]


def test_without_a_pexels_key_the_reply_says_so_and_nothing_is_spent(
    db_session, world, ai, monkeypatch
):
    tenant, site = world
    seed_head(db_session, tenant, site)
    monkeypatch.setattr(settings, "SITE_STOCK_PHOTOS_ENABLED", True)
    monkeypatch.setattr(settings, "PEXELS_API_KEY", None)
    stock.set_stock_client(None)
    assert stock.available() is False
    job, out, sink = do_edit(
        db_session,
        tenant,
        site,
        "add free unsplash images",
        '@@slot id=work-one alt="A desk"',
        reply="I can't use Unsplash.",
    )
    assert out.status == "succeeded"
    assert "need a Pexels key that the Luran team has to add" in sink.text()
    assert "upload your own" in sink.text()
    assert ai.prompts == [] and image_rows(db_session, tenant) == []
    assert job.request["pictures"]["stock_available"] is False


def test_stock_photos_never_replace_an_owner_photo_or_fill_a_person_slot(
    db_session, world, stock_on, uploads
):
    tenant, site = world
    seed_head(db_session, tenant, site)
    page = head(db_session, site).pages[0]
    _, _, sink = do_edit(
        db_session,
        tenant,
        site,
        "free stock photos please",
        f"@@add_after page={page.path} after={page.sections[0].id} id=team-band",
        '<section><img data-slot="team-photo" alt="Our founder"></section>',
        '@@slot id=team-photo alt="Our founder" stock="smiling founder"',
    )
    assert stock_on.queries == [] and kinds(head(db_session, site))["team-photo"] == "none"
    assert "left team photo empty on purpose" in sink.text()


def test_a_stock_failure_is_named_and_the_edit_stands(db_session, world, stock_on, uploads):
    tenant, site = world
    seed_head(db_session, tenant, site)
    stock_on.fail = stock.NO_RESULTS
    job, out, sink = do_edit(
        db_session, tenant, site, "stock photos", '@@slot id=work-one alt="x" stock="zzzz"'
    )
    assert out.status == "succeeded"
    assert "no free photo matched those words" in sink.text()
    assert job.request["pictures"]["failed"][0]["code"] == "no_results"


def test_the_edit_prompt_tells_the_model_whether_stock_is_available(stock_on):
    bundle = corpus("portfolio-developer")
    text = edit_messages(brief(), bundle, "add photos", None)[-1]["content"]
    assert "Free stock photos: AVAILABLE" in text
    stock.set_stock_client(None)
    settings.PEXELS_API_KEY = None
    assert (
        "Free stock photos: NOT available"
        in edit_messages(brief(), bundle, "x", None)[-1]["content"]
    )


def test_the_directive_helpers():
    from app.site_builder.engine.directives import parse_directives

    blocks = parse_directives(
        '@@slot id=hero-photo alt="A" stock="  wedding   photographer "\n@@end\n'
    ).blocks
    assert stock_requests(blocks) == {"hero-photo": "wedding photographer"}
    ops = [{"op": "set_slot", "slot": {"slot": "a", "alt": "n", "source": {"kind": "none"}}}]
    kept = keep_filled_slots(ops, {"a": {"kind": "generated", "ref": "r"}})
    assert (
        kept[0]["slot"]["source"] == {"kind": "generated", "ref": "r"}
        and kept[0]["slot"]["alt"] == "n"
    )


# --- the Pexels client (no network: httpx's mock transport) --------------------------------------------


REAL_CLIENT = httpx.Client


REAL_CLIENT = httpx.Client


def pexels_client(monkeypatch, handler):
    monkeypatch.setattr(settings, "PEXELS_API_KEY", "test-key-placeholder")
    monkeypatch.setattr(
        stock.httpx,
        "Client",
        lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw),
    )
    return stock.PexelsClient()


PHOTOS = {
    "photos": [
        {"id": 1, "width": 600, "height": 400, "url": "https://www.pexels.com/photo/1/",
         "photographer": "Small", "photographer_url": "https://www.pexels.com/@small",
         "src": {"large2x": "https://images.pexels.com/photos/1/small.jpg"}},
        {"id": 2, "width": 4000, "height": 2500, "url": "https://www.pexels.com/photo/2/",
         "photographer": "Big One", "photographer_url": "https://www.pexels.com/@big",
         "alt": "A desk", "src": {"large2x": "https://images.pexels.com/photos/2/big.jpg"}},
    ]
}  # fmt: skip


def test_pexels_search_download_and_credit(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.pexels.com":
            seen["auth"] = request.headers["authorization"]
            seen["params"] = dict(request.url.params)
            return httpx.Response(200, json=PHOTOS)
        assert request.url.host == "images.pexels.com"
        return httpx.Response(200, content=b"photo-bytes")

    photo = pexels_client(monkeypatch, handler).find("a desk")
    assert seen["auth"] == "test-key-placeholder" and seen["params"]["orientation"] == "landscape"
    assert photo.external_id == "2"  # the narrow one is skipped
    assert photo.data == b"photo-bytes" and photo.photographer == "Big One"
    assert photo.page_url == "https://www.pexels.com/photo/2/" and photo.provider == "pexels"
    again = pexels_client(monkeypatch, handler).find("a desk", frozenset({"2"}))
    assert again.external_id == "1"


@pytest.mark.parametrize(
    ("status", "code"),
    [(429, stock.RATE_LIMITED), (401, stock.PROVIDER_AUTH), (500, stock.PROVIDER_ERROR)],
)
def test_pexels_errors_are_told_apart(monkeypatch, status, code):
    with pytest.raises(stock.StockError) as err:
        pexels_client(monkeypatch, lambda r: httpx.Response(status)).find("x")
    assert err.value.code == code


def test_pexels_no_results_and_untrusted_hosts(monkeypatch):
    with pytest.raises(stock.StockError) as err:
        pexels_client(monkeypatch, lambda r: httpx.Response(200, json={"photos": []})).find("x")
    assert err.value.code == stock.NO_RESULTS
    evil = {"photos": [{**PHOTOS["photos"][1], "src": {"large2x": "https://evil.test/x.jpg"}}]}
    with pytest.raises(stock.StockError) as err:
        pexels_client(monkeypatch, lambda r: httpx.Response(200, json=evil)).find("x")
    assert err.value.code == stock.PROVIDER_ERROR


def test_no_key_is_not_configured(monkeypatch):
    monkeypatch.setattr(settings, "PEXELS_API_KEY", " ")
    with pytest.raises(stock.StockError) as err:
        stock.PexelsClient().find("x")
    assert err.value.code == stock.NOT_CONFIGURED


# --- OpenAI errors name their cause ---------------------------------------------------------------------


def _err(name, status, code="", message=""):
    cls = type(name, (Exception,), {})
    exc = cls("x")
    exc.status_code = status
    exc.body = {"error": {"code": code, "message": message}}
    return exc


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (_err("AuthenticationError", 401), "image_auth"),
        (
            _err("PermissionDeniedError", 403, message="Your organization must be verified"),
            "image_org_unverified",
        ),
        (_err("NotFoundError", 404, "model_not_found"), "image_model_unavailable"),
        (_err("BadRequestError", 400, "invalid_value", "Invalid size"), "image_bad_request"),
        (_err("BadRequestError", 400, "moderation_blocked"), "image_refused"),
        (_err("RateLimitError", 429, "insufficient_quota"), "image_quota"),
        (_err("RateLimitError", 429, "rate_limit_exceeded"), "image_rate_limited"),
        (_err("APITimeoutError", None), "image_timeout"),
        (_err("InternalServerError", 500), "image_failed"),
    ],
)
def test_openai_errors_are_classified(exc, code):
    err = classify_openai_error(exc)
    assert err.code == code and "http=" in err.detail and "prompt" not in err.detail


def test_a_missing_key_or_provider_is_not_configured(monkeypatch):
    images.set_image_client(None)
    monkeypatch.setattr(images, "_client", None)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", " ")
    with pytest.raises(ImageError) as err:
        images.get_image_client()
    assert err.value.code == "image_not_configured"


# --- the renderer reads addresses, not asset ids --------------------------------------------------------------


def test_the_public_bundle_carries_picture_addresses_not_asset_ids(db_session, world):
    tenant, site = world
    asset = SiteAsset(
        site_id=site.id,
        tenant_id=tenant.id,
        source=AssetSource.STOCK,
        url="https://res.cloudinary.com/example/image/upload/s.jpg",
        credit={"provider": "pexels"},
    )
    db_session.add(asset)
    db_session.flush()
    raw = {
        "assets": [
            {"slot": "a", "alt": "", "source": {"kind": "upload", "ref": str(asset.id)}},
            {"slot": "b", "alt": "", "source": {"kind": "generated", "ref": str(asset.id)}},
            {
                "slot": "c",
                "alt": "",
                "source": {"kind": "upload", "ref": "https://res.cloudinary.com/x/y.jpg"},
            },
            {"slot": "d", "alt": "", "source": {"kind": "offering", "ref": str(asset.id)}},
            {"slot": "e", "alt": "", "source": {"kind": "none"}},
        ]
    }
    out = public.resolve_slot_urls(db_session, site, raw)
    refs = [a["source"].get("ref") for a in out["assets"]]
    assert refs == [asset.url, asset.url, "https://res.cloudinary.com/x/y.jpg", str(asset.id), None]
    assert raw["assets"][0]["source"]["ref"] == str(asset.id)  # the stored bundle is not changed
    other = SimpleNamespace(id=site.id, tenant_id=make_tenant(db_session, "professional").id)
    assert public.resolve_slot_urls(db_session, other, raw)["assets"][0]["source"]["ref"] == str(
        asset.id
    )
