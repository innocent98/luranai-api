"""Stream Q8: edits paint pictures, free stock photos, visible failures, and the stand-in note once per site
(a faked image provider, a faked stock client and a faked upload: no network)."""

from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.core.config import Settings, settings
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
    """A Pixabay-like provider: the photo comes as bytes that Luran stores itself."""

    def __init__(self, fail: str | None = None) -> None:
        self.queries: list[str] = []
        self.tracked: list[str] = []
        self.fail = fail

    def find(self, query: str, exclude: frozenset[str] = frozenset()) -> stock.StockPhoto:
        self.queries.append(query)
        if self.fail:
            raise stock.StockError(self.fail)
        n = len(self.queries)
        return stock.StockPhoto(
            data=b"stock-bytes",
            provider="pixabay",
            external_id=f"p{n}",
            photographer="Ada Lens",
            photographer_url="https://pixabay.com/users/ada-lens-1/",
            page_url=f"https://pixabay.com/photos/{n}/",
        )

    def track(self, photo: stock.StockPhoto) -> None:
        self.tracked.append(photo.external_id)


class FakeUnsplash(FakeStock):
    """An Unsplash-like provider: the photo is hotlinked, so no bytes and a download to track."""

    def find(self, query: str, exclude: frozenset[str] = frozenset()) -> stock.StockPhoto:
        self.queries.append(query)
        n = len(self.queries)
        return stock.StockPhoto(
            url=f"https://images.unsplash.com/photo-{n}?ixid=abc{n}&w=1600&q=80",
            provider="unsplash",
            external_id=f"u{n}",
            photographer="Ada Lens",
            photographer_url="https://unsplash.com/@ada?utm_source=luran&utm_medium=referral",
            page_url=f"https://unsplash.com/photos/u{n}?utm_source=luran&utm_medium=referral",
            width=4000,
            height=2500,
            track_url=f"https://api.unsplash.com/photos/u{n}/download",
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
        "provider": "pixabay",
        "photographer": "Ada Lens",
        "photographer_url": "https://pixabay.com/users/ada-lens-1/",
        "page_url": "https://pixabay.com/photos/1/",
    }
    assert uploads[0]["kind"] == "stock" and uploads[0]["data"] == b"stock-bytes"
    assert "I added 1 free stock photo from Pixabay (work one)" in sink.text()
    assert job.request["pictures"]["stock"] == ["work-one"]


def test_without_a_stock_key_the_reply_says_so_and_nothing_is_spent(
    db_session, world, ai, monkeypatch
):
    tenant, site = world
    seed_head(db_session, tenant, site)
    monkeypatch.setattr(settings, "SITE_STOCK_PHOTOS_ENABLED", True)
    monkeypatch.setattr(settings, "UNSPLASH_ACCESS_KEY", None)
    monkeypatch.setattr(settings, "PIXABAY_API_KEY", " ")
    stock.set_stock_client(None)
    assert stock.available() is False
    job, out, sink = do_edit(
        db_session,
        tenant,
        site,
        "add free unsplash or freepik images",
        '@@slot id=work-one alt="A desk"',
        reply="I can't use Unsplash.",
    )
    text = sink.text()
    assert out.status == "succeeded"
    assert "Pixabay are not switched on for Luran yet" in text
    assert "cannot browse Unsplash, Freepik or other sites" in text
    assert "you can still make" in text and "AI pictures" in text  # the count left on the plan
    assert "upload your own photos" in text and "designed artwork" in text
    assert (
        ai.prompts == [] and image_rows(db_session, tenant) == []
    )  # nothing spent on a wish for free photos
    assert job.request["pictures"]["stock_available"] is False


def test_an_unsplash_photo_is_hotlinked_tracked_and_credited(db_session, world, ai, monkeypatch):
    tenant, site = world
    seed_head(db_session, tenant, site)
    monkeypatch.setattr(settings, "SITE_STOCK_PHOTOS_ENABLED", True)
    fake = FakeUnsplash()
    stock.set_stock_client(fake)
    try:
        job, out, sink = do_edit(
            db_session,
            tenant,
            site,
            "a free unsplash photo for the first work image",
            '@@slot id=work-one alt="A studio desk" stock="photographer studio desk"',
        )
    finally:
        stock.set_stock_client(None)
    assert out.status == "succeeded"
    assert fake.tracked == ["u1"]  # Unsplash's download tracking, once, when the photo was chosen
    slot = next(s for s in head(db_session, site).assets if s.slot == "work-one")
    asset = db_session.get(SiteAsset, slot.source.ref)
    assert asset.source == AssetSource.STOCK and asset.cloudinary_public_id is None
    assert asset.url.startswith("https://images.unsplash.com/") and "ixid=" in asset.url
    assert (
        asset.credit["provider"] == "unsplash"
        and "utm_source=luran" in asset.credit["photographer_url"]
    )
    assert "from Unsplash (work one); the photographers are credited on the page" in sink.text()
    assert ai.prompts == []
    # the visitor's page gets the credit line the provider requires, and the slot is an address
    body = public.build(db_session, site, "tobi.sites.test", version=versions(db_session, site)[-1])
    assert body["photoCredits"] == credits_expected(asset)
    shown = next(a for a in body["bundle"]["assets"] if a["slot"] == "work-one")
    assert shown["source"]["ref"] == asset.url
    plain = public.build(db_session, site, "tobi.sites.test", version=versions(db_session, site)[0])
    assert "photoCredits" not in plain  # a site without stock photos has the body it always had
    credits = public.photo_credits(db_session, site, head(db_session, site).model_dump(mode="json"))
    assert credits == [
        {
            "provider": "unsplash",
            "photographer": "Ada Lens",
            "photographerUrl": asset.credit["photographer_url"],
            "pageUrl": asset.credit["page_url"],
            "slots": ["work-one"],
        }
    ]


def credits_expected(asset):
    return [
        {
            "provider": "unsplash",
            "photographer": "Ada Lens",
            "photographerUrl": asset.credit["photographer_url"],
            "pageUrl": asset.credit["page_url"],
            "slots": ["work-one"],
        }
    ]


def test_every_picture_pass_logs_one_info_line_with_its_outcome(db_session, world, ai):
    from loguru import logger

    lines: list[str] = []
    sink_id = logger.add(lambda m: lines.append(str(m)), level="INFO", format="{message}")
    try:
        tenant, site = world
        seed_head(db_session, tenant, site)
        target = head(db_session, site).pages[0].sections[0].id
        do_edit(
            db_session,
            tenant,
            site,
            "make the headline friendlier",
            f"@@replace id={target}",
            "<h1>Hi</h1>",
        )
    finally:
        logger.remove(sink_id)
    picture_lines = [line for line in lines if " pictures: " in line]
    assert picture_lines and "mode" not in picture_lines[0]
    assert (
        "edit pictures: ai=[] stock=[] failed={}" in picture_lines[-1]
        and "skipped=" in picture_lines[-1]
    )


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


def test_the_edit_prompt_tells_the_model_whether_stock_is_available(stock_on, monkeypatch):
    bundle = corpus("portfolio-developer")
    text = edit_messages(brief(), bundle, "add photos", None)[-1]["content"]
    assert "Free stock photos: AVAILABLE" in text
    stock.set_stock_client(None)
    monkeypatch.setattr(settings, "UNSPLASH_ACCESS_KEY", None)
    monkeypatch.setattr(settings, "PIXABAY_API_KEY", None)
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


# --- the provider clients (no network: httpx's mock transport) ---------------------------------------------


REAL_CLIENT = httpx.Client


def mocked(monkeypatch, handler):
    monkeypatch.setattr(
        stock.httpx,
        "Client",
        lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw),
    )


def unsplash_result(n, *, width=4000, raw=None, user="Big One"):
    return {
        "id": f"u{n}",
        "width": width,
        "height": 2500,
        "alt_description": "A desk",
        "urls": {"raw": raw or f"https://images.unsplash.com/photo-{n}?ixid=abc{n}&ixlib=rb-4.1.0"},
        "links": {
            "html": f"https://unsplash.com/photos/u{n}",
            "download_location": f"https://api.unsplash.com/photos/u{n}/download?ixid=abc{n}",
        },
        "user": {"name": user, "links": {"html": "https://unsplash.com/@big"}},
    }


def test_unsplash_search_hotlink_credit_and_tracking(monkeypatch):
    seen: dict = {"calls": []}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["calls"].append(request.url.host)
        if request.url.path == "/search/photos":
            seen["auth"] = request.headers["authorization"]
            seen["params"] = dict(request.url.params)
            return httpx.Response(
                200, json={"results": [unsplash_result(1, width=600), unsplash_result(2)]}
            )
        seen["tracked"] = str(request.url)
        return httpx.Response(200, json={"url": "x"})

    mocked(monkeypatch, handler)
    client = stock.UnsplashClient("test-access-placeholder")
    photo = client.find("a desk")
    assert seen["auth"] == "Client-ID test-access-placeholder"
    assert seen["params"]["orientation"] == "landscape" and seen["params"]["query"] == "a desk"
    assert photo.external_id == "u2"  # the narrow one is tried last
    assert photo.data is None and photo.url.startswith("https://images.unsplash.com/photo-2?")
    assert "ixid=abc2" in photo.url and photo.url.endswith("&w=1600&q=80")
    assert photo.photographer == "Big One" and photo.provider == "unsplash"
    assert (
        photo.photographer_url == "https://unsplash.com/@big?utm_source=luran&utm_medium=referral"
    )
    assert photo.page_url == "https://unsplash.com/photos/u2?utm_source=luran&utm_medium=referral"
    assert seen["calls"] == [
        "api.unsplash.com"
    ]  # finding a photo copies nothing from images.unsplash.com
    client.track(photo)
    assert seen["tracked"] == "https://api.unsplash.com/photos/u2/download?ixid=abc2"
    again = client.find("a desk", frozenset({"u2"}))
    assert again.external_id == "u1"


def test_unsplash_searches_are_cached_and_a_spent_hour_pauses_calls(monkeypatch):
    calls: list[str] = []
    remaining = {"value": "7"}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["query"])
        return httpx.Response(
            200,
            json={"results": [unsplash_result(len(calls))]},
            headers={"X-Ratelimit-Remaining": remaining["value"]},
        )

    mocked(monkeypatch, handler)
    client = stock.UnsplashClient("k")
    client.find("A  Desk")
    client.find("a desk")  # same words (any case or spacing): no second request
    assert calls == ["a desk"]
    remaining["value"] = "0"  # this answer is good, but it was the last one of the hour
    assert client.find("a camera").external_id == "u2"
    with pytest.raises(stock.StockError) as err:
        client.find("a lens")  # paused: no request is made
    assert err.value.code == stock.RATE_LIMITED and calls == ["a desk", "a camera"]
    client.find("a desk")  # cached results are still served while paused
    assert "free photo allowance for this hour is used up" in stock.MESSAGES[stock.RATE_LIMITED]


def test_an_unsplash_403_rate_limit_is_named_and_pauses_calls(monkeypatch):
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(403, text="Rate Limit Exceeded")

    mocked(monkeypatch, handler)
    client = stock.UnsplashClient("k")
    for _ in range(2):
        with pytest.raises(stock.StockError) as err:
            client.find("x")
        assert err.value.code == stock.RATE_LIMITED
    assert len(calls) == 1


def test_the_unsplash_settings_default_to_empty_strings():
    from app.core.config import Settings

    for name in (
        "UNSPLASH_ACCESS_KEY",
        "UNSPLASH_SECRET_KEY",
        "UNSPLASH_APP_ID",
        "PIXABAY_API_KEY",
    ):
        assert Settings.model_fields[name].default == ""


def test_an_unsplash_address_that_does_not_fit_a_slot_drops_ixlib_or_is_skipped():
    raw = "https://images.unsplash.com/photo-1?ixid=" + "x" * 140 + "&ixlib=rb-4.1.0"
    url = stock.hotlink(raw)
    assert (
        url is not None
        and "ixlib" not in url
        and "ixid=" in url
        and len(url) <= stock.MAX_URL_CHARS
    )
    assert stock.hotlink("https://images.unsplash.com/photo-1?ixid=" + "x" * 300) is None
    assert (
        stock.hotlink("https://images.unsplash.com/photo-1?ixlib=rb-4.1.0") is None
    )  # no ixid: not ours to use


@pytest.mark.parametrize(
    ("status", "code"),
    [(429, stock.RATE_LIMITED), (401, stock.PROVIDER_AUTH), (500, stock.PROVIDER_ERROR)],
)
def test_provider_errors_are_told_apart(monkeypatch, status, code):
    mocked(monkeypatch, lambda r: httpx.Response(status))
    for client in (stock.UnsplashClient("k"), stock.PixabayClient("k")):
        with pytest.raises(stock.StockError) as err:
            client.find("x")
        assert err.value.code == code


def test_unsplash_no_results_and_untrusted_hosts(monkeypatch):
    mocked(monkeypatch, lambda r: httpx.Response(200, json={"results": []}))
    with pytest.raises(stock.StockError) as err:
        stock.UnsplashClient("k").find("x")
    assert err.value.code == stock.NO_RESULTS
    evil = unsplash_result(1, raw="https://evil.test/photo-1?ixid=a")
    mocked(monkeypatch, lambda r: httpx.Response(200, json={"results": [evil]}))
    with pytest.raises(stock.StockError) as err:
        stock.UnsplashClient("k").find("x")
    assert err.value.code == stock.NO_RESULTS  # an address off images.unsplash.com is never used


PIXABAY_HITS = {
    "hits": [
        {"id": 7, "pageURL": "https://pixabay.com/photos/desk-7/", "tags": "desk, office",
         "largeImageURL": "https://pixabay.com/get/abc_1280.jpg", "user": "Pix Er", "user_id": 99,
         "imageWidth": 4000, "imageHeight": 2500},
        {"id": 8, "pageURL": "https://pixabay.com/photos/desk-8/", "tags": "desk",
         "largeImageURL": "https://cdn.pixabay.com/photo/8_1280.jpg", "user": "Two", "user_id": 5,
         "imageWidth": 3000, "imageHeight": 2000},
    ]
}  # fmt: skip


def test_pixabay_search_is_cached_for_a_day_and_the_photo_is_downloaded(monkeypatch):
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.host, request.url.path))
        if request.url.path == "/api/":
            assert request.url.params["key"] == "test-pixabay-placeholder"
            assert request.url.params["orientation"] == "horizontal"
            return httpx.Response(200, json=PIXABAY_HITS)
        return httpx.Response(200, content=b"photo-bytes")

    mocked(monkeypatch, handler)
    client = stock.PixabayClient("test-pixabay-placeholder")
    photo = client.find("A  Desk")
    assert photo.external_id == "7" and photo.data == b"photo-bytes" and photo.url is None
    assert photo.photographer == "Pix Er" and photo.page_url == "https://pixabay.com/photos/desk-7/"
    assert photo.photographer_url == "https://pixabay.com/users/Pix%20Er-99/"
    again = client.find("a desk", frozenset({"7"}))  # the same words: the search is not repeated
    assert again.external_id == "8"
    assert calls.count(("pixabay.com", "/api/")) == 1
    assert calls.count(("pixabay.com", "/get/abc_1280.jpg")) == 1
    assert calls.count(("cdn.pixabay.com", "/photo/8_1280.jpg")) == 1


def test_pixabay_never_downloads_from_another_host(monkeypatch):
    evil = {"hits": [{**PIXABAY_HITS["hits"][0], "largeImageURL": "https://evil.test/x.jpg"}]}
    mocked(monkeypatch, lambda r: httpx.Response(200, json=evil))
    with pytest.raises(stock.StockError) as err:
        stock.PixabayClient("k").find("x")
    assert err.value.code == stock.PROVIDER_ERROR


def _keys(monkeypatch, *, unsplash="u-placeholder", pixabay="p-placeholder", flag=None):
    monkeypatch.setattr(settings, "SITE_STOCK_PHOTOS_ENABLED", True)
    monkeypatch.setattr(settings, "UNSPLASH_ACCESS_KEY", unsplash)
    monkeypatch.setattr(settings, "PIXABAY_API_KEY", pixabay)
    if flag is not None:
        monkeypatch.setattr(settings, "SITE_STOCK_UNSPLASH_ENABLED", flag)
    stock.set_stock_client(None)


def test_unsplash_is_off_by_default_and_never_used_even_with_a_key(monkeypatch):
    assert Settings.model_fields["SITE_STOCK_UNSPLASH_ENABLED"].default is False
    _keys(monkeypatch, flag=False)
    assert list(stock.configured()) == [
        "pixabay"
    ]  # the Unsplash key is ignored while the flag is off
    _keys(monkeypatch, pixabay="", flag=False)
    assert (
        stock.configured() == {} and stock.available() is False
    )  # an Unsplash key alone does nothing
    with pytest.raises(stock.StockError) as err:
        stock.get_stock_client()
    assert err.value.code == stock.NOT_CONFIGURED
    _keys(monkeypatch, pixabay="", flag=True)
    assert list(stock.configured()) == ["unsplash"] and stock.available() is True


def test_the_chain_tries_pixabay_first_then_unsplash_when_it_is_switched_on(monkeypatch):
    _keys(monkeypatch, flag=True)
    assert list(stock.configured()) == ["pixabay", "unsplash"]
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if request.url.host == "api.unsplash.com":
            return httpx.Response(200, json={"results": [unsplash_result(1)]})
        if request.url.path == "/api/":
            return httpx.Response(
                200, json={"hits": []}
            )  # Pixabay has nothing: the next provider is tried
        return httpx.Response(200, content=b"photo-bytes")

    mocked(monkeypatch, handler)
    photo = stock.get_stock_client().find("a desk")
    assert photo.provider == "unsplash" and seen == ["pixabay.com", "api.unsplash.com"]

    seen.clear()

    def pixabay_has_it(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if request.url.path == "/api/":
            return httpx.Response(200, json=PIXABAY_HITS)
        return httpx.Response(200, content=b"photo-bytes")

    mocked(monkeypatch, pixabay_has_it)
    stock._chain = None  # a fresh chain: the first one cached its Pixabay search
    photo = stock.get_stock_client().find("another desk")
    assert photo.provider == "pixabay" and photo.data == b"photo-bytes"
    assert "api.unsplash.com" not in seen  # Unsplash is not even asked when Pixabay answers
    stock.get_stock_client().track(photo)  # a no-op for Pixabay, never an error


def test_with_the_default_flag_the_chain_is_pixabay_only(monkeypatch):
    _keys(monkeypatch, flag=False)
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        if request.url.path == "/api/":
            return httpx.Response(200, json={"hits": []})
        return httpx.Response(200, content=b"x")

    mocked(monkeypatch, handler)
    stock._chain = None
    with pytest.raises(stock.StockError) as err:
        stock.get_stock_client().find("nothing matches")
    assert err.value.code == stock.NO_RESULTS and hosts == ["pixabay.com"]


@pytest.mark.parametrize(
    "download",
    [
        lambda r: httpx.Response(500),
        lambda r: httpx.Response(200, content=b""),
        lambda r: httpx.Response(200, content=b"x" * (stock.MAX_DOWNLOAD_BYTES + 1)),
        lambda r: httpx.Response(
            200, headers={"content-length": str(stock.MAX_DOWNLOAD_BYTES + 1)}, content=b"x"
        ),
    ],
    ids=["http-500", "empty", "over-the-cap", "declared-over-the-cap"],
)
def test_a_pixabay_download_that_fails_is_a_soft_stock_error(monkeypatch, download):
    def handler(request: httpx.Request) -> httpx.Response:
        return (
            httpx.Response(200, json=PIXABAY_HITS)
            if request.url.path == "/api/"
            else download(request)
        )

    mocked(monkeypatch, handler)
    with pytest.raises(stock.StockError) as err:
        stock.PixabayClient("k").find("a desk")
    assert err.value.code == stock.DOWNLOAD_FAILED


def test_a_pixabay_download_that_takes_too_long_is_given_up_on(monkeypatch):
    mocked(
        monkeypatch,
        lambda r: (
            httpx.Response(200, json=PIXABAY_HITS)
            if r.url.path == "/api/"
            else httpx.Response(200, content=b"x")
        ),
    )
    monkeypatch.setattr(stock, "DOWNLOAD_DEADLINE_S", -1)
    with pytest.raises(stock.StockError) as err:
        stock.PixabayClient("k").find("a desk")
    assert err.value.code == stock.DOWNLOAD_FAILED


def test_a_download_or_upload_failure_leaves_the_slot_empty_and_the_edit_succeeds(
    db_session, world, stock_on, uploads, monkeypatch
):
    tenant, site = world
    seed_head(db_session, tenant, site)
    stock_on.fail = stock.DOWNLOAD_FAILED  # Pixabay's file could not be fetched
    job, out, sink = do_edit(
        db_session, tenant, site, "stock photos", '@@slot id=work-one alt="x" stock="a desk"'
    )
    assert out.status == "succeeded"
    assert "the photo could not be downloaded" in sink.text()
    assert job.request["pictures"]["failed"][0]["code"] == "download_failed"
    assert kinds(head(db_session, site)).get("work-one") != "upload"  # nothing was put in the slot
    stock_on.fail = None
    monkeypatch.setattr(cloudinary_manager, "upload_site_image", lambda *a, **k: (None, "boom"))
    job, out, sink = do_edit(
        db_session, tenant, site, "stock photos", '@@slot id=work-one alt="x" stock="a desk"'
    )
    assert out.status == "succeeded"
    assert job.request["pictures"]["failed"][0]["code"] == "upload_failed"


def test_no_key_means_not_available_and_the_switch_turns_stock_off(monkeypatch):
    monkeypatch.setattr(settings, "SITE_STOCK_UNSPLASH_ENABLED", True)
    monkeypatch.setattr(settings, "UNSPLASH_ACCESS_KEY", "  ")
    monkeypatch.setattr(settings, "PIXABAY_API_KEY", None)
    stock.set_stock_client(None)
    assert stock.available() is False
    with pytest.raises(stock.StockError) as err:
        stock.get_stock_client()
    assert err.value.code == stock.NOT_CONFIGURED
    monkeypatch.setattr(settings, "PIXABAY_API_KEY", "p-placeholder")
    assert stock.available() is True
    monkeypatch.setattr(settings, "SITE_STOCK_PHOTOS_ENABLED", False)
    assert stock.available() is False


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
        credit={"provider": "unsplash", "photographer": "Ada"},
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
