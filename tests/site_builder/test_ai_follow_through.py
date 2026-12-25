"""Stream Q11: the assistant follows through. Unit tests for the deterministic pieces, and a scripted multi-turn
replay of Adebayo's exchange (his photographer portfolio on staging) with a fake model, a fake stock provider
and a fake image provider: no network, no key."""

from __future__ import annotations

import json
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.db.models.site import AssetSource, SiteAsset, SiteJobKind, VersionAuthor, VersionSource
from app.db.models.site_chat import ChatRole, SiteMessage, SiteThread
from app.services.entitlements import get_entitlements
from app.site_builder import stock
from app.site_builder.bundle.model import Bundle, OpSetSlot, Patch, Slot, SlotFilled, SlotNone
from app.site_builder.bundle.patch import apply_patch
from app.site_builder.bundle.samples import (
    clear_photo_sample,
    describe,
    find_samples,
    mark_photo_samples,
    require_confirmed_samples,
)
from app.site_builder.chat import images
from app.site_builder.chat.images import GeneratedImage, ImageError
from app.site_builder.engine import follow_through as ft
from app.site_builder.engine import pictures, runner
from app.site_builder.engine.directives import parse_directives, plan_text
from app.site_builder.engine.edit import Finished, edit_bundle, edit_messages, reapply
from app.site_builder.engine.memory import load_recent_turns
from app.site_builder.engine.prompts import edit_guide, edit_system_prompt
from app.site_builder.errors import SiteError
from app.site_builder.service import SiteService
from app.utils.cloudinary_client import cloudinary_manager
from tests.entitlements.helpers import make_tenant
from tests.site_builder.engine_helpers import (
    MemoryStore,
    brief,
    corpus,
    edit_answer,
    run_with,
)
from tests.site_builder.test_engine_runner import MEMORY, queue, seed_head, versions

DRAFT = uuid4()

# Adebayo's two messages and the assistant's answer between them, as they were on his screen (2026-12-25).
FIRST_ASK = "add free images from Unsplash for all the image spaces of my wedding photography site"
ASSISTANT_TURN_ONE = (
    "I added 4 free stock photos from Unsplash (hero photo, home gallery 1, home gallery 3 and gallery "
    "wedding 2); the photographers are credited on the page. I could not add a stock photo for gallery "
    "wedding 1: no free photo matched those words. I left home gallery 2 empty on purpose: pictures of "
    "people should be your own real photos. One note: these pictures are stand-ins, so replace them with "
    "your own before you publish if visitors should see your real photos."
)
SECOND_ASK = (
    "just add image every image spaces, either the ones you sketch or from the stock. this is for "
    "practice, and not going public. I need all image spaces to be filled"
)

SLOTS = {
    "hero-photo": "Couple embracing at golden hour",
    "home-gallery-1": "Bride and groom at the altar",
    "home-gallery-2": "Portraits print of a smiling family",
    "home-gallery-3": "Wedding rings on a table",
    "gallery-wedding-1": "Bridesmaids laughing before the ceremony",
    "gallery-wedding-2": "Reception dance floor at night",
}


def photographer_site() -> Bundle:
    """A small wedding-photographer site: six picture spaces, two of them in a gallery page."""
    doc = corpus("portfolio-developer").model_dump(mode="json")

    def img(name: str) -> str:
        return f'<img data-slot="{name}" alt="{SLOTS[name]}">'

    home = doc["pages"][0]["sections"]
    home[0][
        "html"
    ] = f'<div class="wrap"><h1>Photographs to hold on to</h1>{img("hero-photo")}</div>'
    home[1]["html"] = (
        '<div class="wrap"><h2>Weddings and Portraits</h2>'
        f'{img("home-gallery-1")}{img("home-gallery-2")}{img("home-gallery-3")}</div>'
    )
    work = doc["pages"][1]["sections"]
    work[0]["html"] = '<div class="wrap"><h1>Gallery</h1><p>Recent weddings.</p></div>'
    work[1][
        "html"
    ] = f'<div class="wrap"><h2>Weddings</h2>{img("gallery-wedding-1")}{img("gallery-wedding-2")}</div>'
    doc["assets"] = [
        {"slot": name, "alt": alt, "source": {"kind": "none"}} for name, alt in SLOTS.items()
    ]
    bundle = Bundle.model_validate(doc)
    return bundle


# -- fakes -------------------------------------------------------------------------------------------------


class FakeImages:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate(self, prompt: str) -> GeneratedImage:
        self.prompts.append(prompt)
        return GeneratedImage(b"jpeg-bytes", Decimal("0.04"), "fake", "fake-image")


class FailingImages(FakeImages):
    def generate(self, prompt: str) -> GeneratedImage:
        self.prompts.append(prompt)
        raise ImageError("image_rate_limited", "http=429")


class LadderStock:
    """A stock provider that only knows some subjects: a query without one of `hits` finds nothing."""

    def __init__(self, hits: tuple[str, ...], never: tuple[str, ...] = ()) -> None:
        self.hits, self.never = hits, never
        self.queries: list[str] = []

    def find(self, query: str, exclude: frozenset[str] = frozenset()) -> stock.StockPhoto:
        self.queries.append(query)
        if any(word in query for word in self.never) or not any(h in query for h in self.hits):
            raise stock.StockError(stock.NO_RESULTS)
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

    def track(self, photo: stock.StockPhoto) -> None:
        return None


@pytest.fixture
def uploads(monkeypatch):
    def upload(data, tenant_id, site_id, *, generated=False, kind=None):
        return {"url": "https://res.cloudinary.com/example/image/upload/x.jpg", "public_id": "p",
                "width": 1536, "height": 1024, "bytes": 9000}, None  # fmt: skip

    monkeypatch.setattr(cloudinary_manager, "upload_site_image", upload)


@pytest.fixture
def ai(monkeypatch, uploads):
    monkeypatch.setattr(settings, "SITE_AI_IMAGES_ENABLED", True)
    fake = FakeImages()
    images.set_image_client(fake)
    yield fake
    images.set_image_client(None)


@pytest.fixture
def world(db_session):
    tenant = make_tenant(db_session, "professional")
    site = SiteService(db_session).create(
        tenant.id, None, get_entitlements(tenant, db_session), name="Tobi"
    )
    return tenant, site


def use_stock(monkeypatch, client):
    monkeypatch.setattr(settings, "SITE_STOCK_PHOTOS_ENABLED", True)
    stock.set_stock_client(client)


@pytest.fixture(autouse=True)
def _reset_stock():
    yield
    stock.set_stock_client(None)


def seed_turn_one_state(db, tenant, site) -> Bundle:
    """The site as Adebayo's first request left it: four slots hold Unsplash photos, two are empty."""
    bundle = photographer_site()
    assets = []
    for name in ("hero-photo", "home-gallery-1", "home-gallery-3", "gallery-wedding-2"):
        asset = SiteAsset(
            id=uuid4(), site_id=site.id, tenant_id=tenant.id, source=AssetSource.STOCK,
            url="https://images.unsplash.com/photo-0?ixid=x", alt=SLOTS[name],
            credit={"provider": "unsplash", "photographer": "Ada Lens"},
        )  # fmt: skip
        db.add(asset)
        assets.append((name, asset))
    db.flush()
    by = dict(assets)
    bundle = bundle.model_copy(
        update={
            "assets": [
                (
                    s.model_copy(
                        update={"source": SlotFilled(kind="upload", ref=str(by[s.slot].id))}
                    )
                    if s.slot in by
                    else s
                )
                for s in bundle.assets
            ]
        }
    )
    seed_head(db, tenant, site, bundle)
    return bundle


def talk(db, tenant, site, turns):
    """A chat thread with `turns` ([(role, text)], oldest first); the id of its last message is returned
    with the thread id, as the chat API puts them on a job."""
    thread = SiteThread(id=uuid4(), site_id=site.id, tenant_id=tenant.id, title="Photographer")
    db.add(thread)
    db.flush()
    last = None
    for role, text in turns:
        last = SiteMessage(
            id=uuid4(), thread_id=thread.id, tenant_id=tenant.id,
            role=ChatRole.USER if role == "owner" else ChatRole.ASSISTANT, text=text,
        )  # fmt: skip
        db.add(last)
        db.flush()
    db.commit()
    return thread, last


def edit_job(db, tenant, site, thread, message, text):
    return queue(
        db, tenant, site, SiteJobKind.EDIT, text=text,
        thread_id=str(thread.id), message_id=str(message.id),
    )  # fmt: skip


def current(db, site) -> Bundle:
    db.refresh(site)
    return Bundle.model_validate(versions(db, site)[-1].bundle)


def states(bundle: Bundle) -> dict[str, str]:
    return {s.slot: s.source.kind for s in bundle.assets}


# -- the replay ------------------------------------------------------------------------------------------


def second_turn_answer(stock_words: bool = True) -> str:
    """What a model that follows the new prompt answers: a plan, a description for every empty space (people
    space included, the owner said practice), stock words for the ones it names, and a short reply.
    """
    blocks = [
        "@@plan\nFill every empty picture space with a free stock photo or a drawn picture.",
        '@@slot id=home-gallery-2 alt="Portrait of a smiling family" stock="family portrait"',
        '@@slot id=gallery-wedding-1 alt="Bridesmaids laughing before the ceremony" '
        'stock="bridesmaids champagne toast"',
    ]
    return edit_answer(
        *blocks,
        reply="I added 6 photos and they are all filled. Please replace them with your own before you "
        "publish.",
    )


def test_replay_the_exchange_fills_every_space_and_answers_truthfully(
    db_session, world, ai, monkeypatch
):
    tenant, site = world
    seed_turn_one_state(db_session, tenant, site)
    fake_stock = LadderStock(hits=("wedding", "family"))
    use_stock(monkeypatch, fake_stock)
    thread, last = talk(
        db_session, tenant, site,
        [("owner", FIRST_ASK), ("assistant", ASSISTANT_TURN_ONE), ("owner", SECOND_ASK)],
    )  # fmt: skip
    job = edit_job(db_session, tenant, site, thread, last, SECOND_ASK)
    run, model, sink = run_with(second_turn_answer(), MEMORY)

    out = runner.run_edit(db_session, job.id, sink=sink, run=run)

    assert out.status == "succeeded"
    bundle = current(db_session, site)
    assert all(kind != "none" for kind in states(bundle).values())  # every space is filled
    # what the model was shown: the earlier exchange (its own words included) and the list of spaces
    prompt = model.calls[0]["messages"][-1]["content"]
    assert "left home gallery 2 empty on purpose" in prompt
    assert f"Owner: {FIRST_ASK}" in prompt and SECOND_ASK in prompt
    assert "Picture spaces on this site (2 empty of 6)" in prompt
    assert "- home-gallery-2 (empty, people space)" in prompt
    assert "practice or not going public" in prompt
    # the owner said practice: the people space got a picture AND a sample mark (confirmed at publish)
    assert [s["kind"] for s in find_samples(bundle)] == ["photo"]
    with pytest.raises(
        SiteError
    ) as blocked:  # listed and confirmed at publish time, not refused for good
        require_confirmed_samples(bundle, DRAFT)
    assert blocked.value.code == "sample_content_confirmation_required"
    assert blocked.value.status_code == 409 and blocked.value.extra["counts"] == {"photo": 1}
    require_confirmed_samples(bundle, DRAFT, DRAFT)
    # the unlucky first words found nothing; broader words did
    assert fake_stock.queries[0] in ("family portrait", "bridesmaids champagne toast")
    assert any("weddings" in q or "wedding" in q for q in fake_stock.queries[2:])
    # the reply: the plan first, the model's claims about pictures gone, the verified line instead, no lecture
    text = sink.text()
    assert text.startswith("Fill every empty picture space")
    assert "I added 6 photos" not in text and "before you publish" not in text
    assert (
        "free stock photo" in text
        and "sample picture" in text
        and "cannot be published" not in text
    )
    assert "stand-ins" not in text and "Still empty" not in text
    assert ai.prompts == []  # stock found everything: nothing was spent on AI pictures


def test_replay_falls_back_to_ai_when_no_free_photo_exists_for_a_space(
    db_session, world, ai, monkeypatch
):
    tenant, site = world
    seed_turn_one_state(db_session, tenant, site)
    use_stock(monkeypatch, LadderStock(hits=("family",)))  # nothing in stock is about weddings
    thread, last = talk(
        db_session, tenant, site,
        [("owner", FIRST_ASK), ("assistant", ASSISTANT_TURN_ONE), ("owner", SECOND_ASK)],
    )  # fmt: skip
    job = edit_job(db_session, tenant, site, thread, last, SECOND_ASK)
    run, _, sink = run_with(second_turn_answer(), MEMORY)
    out = runner.run_edit(db_session, job.id, sink=sink, run=run)
    assert out.status == "succeeded"
    bundle = current(db_session, site)
    kinds = states(bundle)
    assert kinds["gallery-wedding-1"] == "generated"  # stock had nothing: an AI picture
    assert kinds["home-gallery-2"] == "upload"  # the family portrait was in stock
    assert all(kind != "none" for kind in kinds.values())
    text = sink.text()
    assert "Filled 2 of 2 empty picture spaces." in text
    assert "I made 1 AI picture (gallery wedding 1)" in text
    assert "I added 1 free stock photo from Unsplash (home gallery 2)" in text
    assert any("Bridesmaids" in p for p in ai.prompts)


def test_replay_names_exactly_what_is_still_empty_and_why(db_session, world, monkeypatch, uploads):
    tenant, site = world
    seed_turn_one_state(db_session, tenant, site)
    use_stock(monkeypatch, LadderStock(hits=("never-matches",)))
    monkeypatch.setattr(settings, "SITE_AI_IMAGES_ENABLED", True)
    broken = FailingImages()
    images.set_image_client(broken)
    try:
        thread, last = talk(
            db_session, tenant, site,
            [("owner", FIRST_ASK), ("assistant", ASSISTANT_TURN_ONE), ("owner", SECOND_ASK)],
        )  # fmt: skip
        job = edit_job(db_session, tenant, site, thread, last, SECOND_ASK)
        run, _, sink = run_with(second_turn_answer(), MEMORY)
        out = runner.run_edit(db_session, job.id, sink=sink, run=run)
    finally:
        images.set_image_client(None)
    assert out.status == "succeeded"  # a version is not lost to pictures that could not be made
    bundle = current(db_session, site)
    assert (
        states(bundle)["home-gallery-2"] == "none" and states(bundle)["gallery-wedding-1"] == "none"
    )
    text = sink.text()
    assert "Still empty: home gallery 2 and gallery wedding 1 (" in text
    assert "home gallery 2" in text and "gallery wedding 1" in text
    assert "no free photo matched those words" in text and "the picture service is busy" in text
    assert "designed artwork" in text
    assert (
        len(broken.prompts) == 4
    )  # two spaces, each tried once and once more (bounded: not a loop)
    assert (
        find_samples(bundle) == []
    )  # nothing was filled as a sample, so nothing is listed at publish
    detail = job.request["pictures"]
    assert sorted(u["slot"] for u in detail["unfilled"]) == ["gallery-wedding-1", "home-gallery-2"]


def test_a_request_to_fill_all_is_done_in_one_turn_from_the_start(
    db_session, world, ai, monkeypatch
):
    """The same wish asked in the FIRST message ends complete after ONE edit, not after two."""
    tenant, site = world
    seed_head(db_session, tenant, site, photographer_site())
    use_stock(monkeypatch, LadderStock(hits=("wedding", "bride", "couple", "ring", "reception")))
    thread, last = talk(db_session, tenant, site, [("owner", FIRST_ASK)])
    job = edit_job(db_session, tenant, site, thread, last, FIRST_ASK)
    answer = edit_answer("@@plan\nFill every picture space with free photos.", reply="Done.")
    run, _, sink = run_with(answer, MEMORY)
    out = runner.run_edit(db_session, job.id, sink=sink, run=run)
    assert out.status == "succeeded"
    kinds = states(current(db_session, site))
    assert all(k != "none" for k in kinds.values()), kinds
    # the model made NO slot block: the engine still filled the spaces (a reply-only answer used to end it)
    assert len(versions(db_session, site)) == 2
    assert sink.text().startswith("Fill every picture space with free photos.")  # the plan survives


def test_only_stock_named_for_one_space_stays_scoped_to_that_space(
    db_session, world, ai, monkeypatch
):
    tenant, site = world
    seed_head(db_session, tenant, site, photographer_site())
    fake = LadderStock(hits=("wedding", "bride", "couple"))
    use_stock(monkeypatch, fake)
    message = "use a free stock photo for the hero"
    thread, last = talk(db_session, tenant, site, [("owner", message)])
    job = edit_job(db_session, tenant, site, thread, last, message)
    run, _, sink = run_with(
        edit_answer('@@slot id=hero-photo alt="Couple" stock="wedding couple"', reply="Done."),
        MEMORY,
    )
    runner.run_edit(db_session, job.id, sink=sink, run=run)
    kinds = states(current(db_session, site))
    assert kinds["hero-photo"] == "upload" and kinds["gallery-wedding-1"] == "none"
    assert fake.queries == ["wedding couple"] and ai.prompts == []


# -- reference resolution: the prompt contract -----------------------------------------------------------------


def test_the_edit_request_carries_the_conversation_and_the_picture_spaces():
    b = brief(SECOND_ASK, recent_turns=[("owner", FIRST_ASK), ("assistant", ASSISTANT_TURN_ONE)])
    b.user_messages = [FIRST_ASK, SECOND_ASK]
    content = edit_messages(b, photographer_site(), SECOND_ASK, None)[-1]["content"]
    assert "<<<CONVERSATION-" in content and "Assistant: I added 4 free stock photos" in content
    assert content.index("CONVERSATION-") < content.index(
        "<<<REQUEST-"
    )  # context first, then the ask
    assert "Picture spaces on this site (6 empty of 6)" in content
    assert "(empty, people space)" in content
    assert (
        "practice or not going public" in content
    )  # the owner's purpose is passed on as an instruction
    plain = edit_messages(
        brief("make the logo bigger"), photographer_site(), "make it bigger", None
    )
    assert "CONVERSATION" not in plain[-1]["content"]  # nothing before the request: no empty block


def test_the_edit_system_prompt_is_one_coherent_set_of_rules():
    prompt = edit_system_prompt()
    # the reading rules and the plan-then-do step
    assert "Resolve" in prompt and "@@plan" in prompt and "all image spaces" in prompt
    assert "do ALL of it in this one answer" in prompt
    # no contradictory build-only instructions in an edit
    assert "Write the COMPLETE answer" not in prompt
    assert "# Output format" not in edit_guide() and "# Page depth" not in edit_guide()
    assert "Write the sections of the first page first" not in prompt
    # the old lecture and the old reflexive refusals are gone
    assert "Never tell the owner to replace pictures before publishing" in prompt
    assert "some may stay empty" not in prompt
    # claim grounding is intact
    assert "Never invent a phone number" in prompt and "Facts: never invent them" in prompt
    assert "data-luran-sample" in prompt  # the sample rule is still there


def test_the_plan_block_is_parsed_and_does_not_break_an_edit():
    blocks = parse_directives(
        '@@plan\nFill all\nthe spaces.\n@@slot id=a alt="x"\n@@reply\nok\n@@end\n'
    ).blocks
    assert plan_text(blocks) == "Fill all the spaces."
    assert plan_text(parse_directives("@@reply\nhi\n@@end\n").blocks) == ""


def test_recent_turns_load_the_assistants_own_words_and_skip_the_current_message(db_session, world):
    tenant, site = world
    thread, last = talk(
        db_session, tenant, site,
        [("owner", FIRST_ASK), ("assistant", ASSISTANT_TURN_ONE), ("owner", SECOND_ASK)],
    )  # fmt: skip
    turns = load_recent_turns(db_session, tenant.id, site.id, thread.id, skip_message=last.id)
    assert [role for role, _ in turns] == ["owner", "assistant"]
    assert "left home gallery 2 empty on purpose" in turns[1][1]
    # no thread given: the site's newest thread is used
    assert load_recent_turns(db_session, tenant.id, site.id, None, skip_message=last.id) == turns


# -- intent, queries, counts, replies -------------------------------------------------------------------------


def test_intent_reads_adebayos_message():
    intent = ft.read_intent(SECOND_ASK)
    assert intent.pictures and intent.stock and intent.ai and intent.all_spaces and intent.practice
    assert intent.people_ok and intent.ai_allowed and intent.stock_first
    assert ft.is_multi_part(SECOND_ASK)


@pytest.mark.parametrize(
    "message,people_ok,ai_allowed",
    [
        (
            "use free stock photos for the hero",
            False,
            False,
        ),  # the free route only: no AI picture spent
        ("add pictures", False, True),
        (
            "add a team section with pictures",
            False,
            True,
        ),  # a team SECTION is not a request for faces
        ("add photos of the team", True, True),  # people pictures named by the owner
        ("fill every picture space", True, True),
        ("just a demo, add images", True, True),
    ],
)
def test_intent_cases(message, people_ok, ai_allowed):
    intent = ft.read_intent(message)
    assert intent.people_ok is people_ok and intent.ai_allowed is ai_allowed


def test_practice_is_a_standing_statement_across_messages():
    assert ft.read_intent("fill the pictures", ["this site is just for practice"]).practice
    assert not ft.read_intent("fill the pictures", ["hello"]).practice


def test_stock_queries_go_from_specific_to_broad_and_never_repeat():
    slot = photographer_site().assets[4]  # gallery-wedding-1
    ladder = ft.stock_queries(
        slot, model_query="bridesmaids champagne toast", heading="Weddings",
        business={"industry": "Wedding photography"}, prompt="x",
    )  # fmt: skip
    assert ladder[0] == "bridesmaids champagne toast"
    assert ladder[1] == "bridesmaids laughing before ceremony"
    assert ladder[-1] == "bridesmaids wedding photography"
    assert len(ladder) == len(set(ladder)) <= 4
    assert (
        ft.stock_queries(slot)[0] == "bridesmaids laughing before ceremony"
    )  # no model words: its own


def test_diff_summary_counts_come_from_the_bundles():
    before = photographer_site()
    doc = before.model_dump(mode="json")
    doc["pages"][0]["sections"][0]["html"] += "<p>new</p>"
    doc["pages"][0]["sections"][1]["html"] += "<p>new</p>"
    doc["pages"][0]["sections"].append({"id": "extra-band", "html": "<p>x</p>"})
    doc["css"] += "\n.x{color:red}"
    doc["assets"][0]["source"] = {"kind": "generated", "ref": "r1"}
    after = Bundle.model_validate(doc)
    diff = ft.diff_summary(before, after)
    assert (diff.sections_changed, diff.sections_added, diff.sections_removed) == (2, 1, 0)
    assert diff.css_changed and diff.slots_filled == ["hero-photo"]
    assert diff.sentence() == "Changed: 2 sections rewritten, 1 section added, the styles."
    assert (
        ft.diff_summary(before, before).sentence() == ""
        and not ft.diff_summary(before, before).anything
    )


def test_clean_reply_drops_what_the_model_cannot_know_and_the_lecture():
    diff = ft.EditDiff(sections_changed=2)
    reply = (
        "I made the heading larger. I added 6 photos. All picture spaces are filled now. "
        "Please replace them with your own before you publish. I rewrote 5 sections. "
        "I left the prices out because you did not give any."
    )
    cleaned = ft.clean_reply(reply, pictures_ran=True, diff=diff)
    assert (
        cleaned == "I made the heading larger. I left the prices out because you did not give any."
    )
    # with no picture step, the model's own sentences about pictures are left alone (but the lecture goes)
    kept = ft.clean_reply(
        "I described the pictures. Replace them before you publish.", pictures_ran=False
    )
    assert kept == "I described the pictures."


def test_no_lecture_survives_in_any_note(db_session):
    report = pictures.PictureReport(mode="edit", slots=["hero-photo"], first_pictures=True)
    report.intent = ft.read_intent("this is for practice, add images")
    assert "stand-ins" not in report.note(
        brief(), asked=True
    )  # said it is practice: no warning at all
    report.sample_slots = ["home-gallery-2"]
    assert "stand-ins" not in report.note(brief(), asked=True)


def test_finalize_lists_only_the_spaces_that_are_still_empty():
    bundle = photographer_site()
    report = pictures.PictureReport(mode="edit")
    report.targets = list(SLOTS)
    report.stock_failed = {"gallery-wedding-1": stock.NO_RESULTS}
    report.failed = {"gallery-wedding-1": "image_rate_limited"}
    report.finalize(bundle)
    assert set(report.unfilled) == set(SLOTS)  # nothing is filled in this bundle
    assert report.unfilled["gallery-wedding-1"] == (
        "no free photo matched those words; the picture service is busy"
    )
    filled = bundle.model_copy(
        update={
            "assets": [
                s.model_copy(update={"source": SlotFilled(kind="generated", ref="r")})
                for s in bundle.assets
            ]
        }
    )
    report.finalize(filled)
    assert report.unfilled == {} and "Still empty" not in report.note(brief(), asked=True)


# -- the sample mark ----------------------------------------------------------------------------------------


def test_a_marked_picture_is_listed_at_publish_until_the_owner_replaces_it():
    bundle = photographer_site()
    marked = mark_photo_samples(bundle, ["home-gallery-2"])
    found = find_samples(marked)
    assert found == [
        {
            "page": "/",
            "section_id": "selected",
            "kind": "photo",
            "count": 1,
            "slots": ["home-gallery-2"],
        }
    ]
    assert describe(found) == "1 sample picture"
    assert marked.pages[0].sections[1].html.count("data-luran-sample") == 1
    assert (
        'data-slot="home-gallery-1" alt="Bride and groom at the altar">'
        in marked.pages[0].sections[1].html
    )
    assert (
        find_samples(mark_photo_samples(marked, ["home-gallery-2"])) == found
    )  # marking twice is one mark
    cleared = clear_photo_sample(marked, "home-gallery-2")
    assert find_samples(cleared) == [] and cleared.pages == bundle.pages
    assert mark_photo_samples(bundle, []) is bundle


def test_a_picture_shown_in_two_sections_is_one_sample_picture():
    doc = photographer_site().model_dump(mode="json")
    doc["pages"][1]["sections"][1]["html"] += '<img data-slot="home-gallery-2" alt="again">'
    marked = mark_photo_samples(Bundle.model_validate(doc), ["home-gallery-2"])
    assert len(find_samples(marked)) == 2  # two sections hold it ...
    assert describe(find_samples(marked)) == "1 sample picture"  # ... one picture space
    with pytest.raises(SiteError) as err:
        require_confirmed_samples(marked, DRAFT)
    assert err.value.extra["counts"] == {"photo": 1}


def test_the_marks_survive_when_the_head_moved_during_the_edit():
    bundle = photographer_site()
    ops = [
        OpSetSlot(
            op="set_slot",
            slot=Slot(slot="home-gallery-2", alt="x", source=SlotFilled(kind="generated", ref="r")),
        )
    ]
    merged = reapply(bundle, ops, ["home-gallery-2"])
    assert isinstance(
        next(s for s in merged.assets if s.slot == "home-gallery-2").source, SlotFilled
    )
    assert [s["kind"] for s in find_samples(merged)] == ["photo"]
    assert isinstance(next(s for s in bundle.assets if s.slot == "home-gallery-2").source, SlotNone)


def test_the_slot_api_clears_the_mark_when_the_owner_uploads_a_photo(db_session, world):
    from app.site_builder.chat.slots import write_slot

    tenant, site = world
    seed_head(db_session, tenant, site, mark_photo_samples(photographer_site(), ["home-gallery-2"]))
    db_session.refresh(site)
    version = versions(db_session, site)[-1]
    sites = SiteService(db_session)
    bundle = Bundle.model_validate(version.bundle)
    assert find_samples(bundle)
    patched, saved = write_slot(
        sites, site, version, bundle, "home-gallery-2", "upload", str(uuid4()), "Mine",
        user_id=None, author=VersionAuthor.USER,
    )  # fmt: skip
    assert find_samples(patched) == [] and find_samples(saved.bundle) == []
    assert json.dumps(saved.bundle).count("data-luran-sample") == 0


def test_the_ledger_rows_of_the_replay_are_all_free_failures_or_real_pictures(
    db_session, world, ai, monkeypatch
):
    tenant, site = world
    seed_head(db_session, tenant, site, photographer_site())
    use_stock(monkeypatch, LadderStock(hits=("zzz",)))
    thread, last = talk(db_session, tenant, site, [("owner", SECOND_ASK)])
    job = edit_job(db_session, tenant, site, thread, last, SECOND_ASK)
    run, _, sink = run_with(edit_answer(reply="ok"), MEMORY)
    runner.run_edit(db_session, job.id, sink=sink, run=run)
    from app.db.models.site import SiteGenerationJob

    rows = list(
        db_session.execute(
            select(SiteGenerationJob).where(
                SiteGenerationJob.tenant_id == tenant.id,
                SiteGenerationJob.kind == SiteJobKind.IMAGE,
            )
        ).scalars()
    )
    # stock found nothing for any space, so every space was painted: six AI pictures, six ledger rows
    assert len(rows) == len(ai.prompts) == 6
    assert VersionSource.EDIT.value == "edit"


# -- the sample marks follow what was written (hardening of the publish confirmation) -------------------------


def _fill(name: str) -> OpSetSlot:
    return OpSetSlot(
        op="set_slot",
        slot=Slot(slot=name, alt=SLOTS[name], source=SlotFilled(kind="generated", ref=f"r-{name}")),
    )


def _filling_hook(names: list[str], sampled: list[str]):
    """A picture step that fills `names` and says `sampled` of them are stand-in pictures of people."""

    def finish(before: Bundle, after: Bundle, stock_words: dict[str, str]) -> Finished:
        ops = [_fill(n) for n in names]
        filled = apply_patch(after, Patch(base_version=UUID(int=0), ops=ops))
        return Finished(mark_photo_samples(filled, sampled), "", ops, ran=True, sampled=sampled)

    return finish


PRACTICE_ASK = "fill every picture space, this is for practice"


def _head_moved_elsewhere(store: MemoryStore) -> None:
    """Someone else edits the second section of the home page while the first edit is in flight."""
    other = store.head()[1].model_copy(deep=True)
    other.pages[0].sections[1].html = other.pages[0].sections[1].html + "<p>Their change</p>"
    store.moves.append(other)


def test_a_picture_only_answer_keeps_its_sample_mark_when_the_head_moved():
    """The answer made no change of its own; the picture step's fills are carried as the patch. Applied to
    the newer head they must still be marked: the mark is HTML, a slot write does not carry it."""
    st = MemoryStore(photographer_site())
    _head_moved_elsewhere(st)
    run, fake, _ = run_with("@@reply\nDone.\n@@end\n")
    hook = _filling_hook(["home-gallery-2", "hero-photo"], ["home-gallery-2"])
    out = edit_bundle(brief(PRACTICE_ASK), st, run, PRACTICE_ASK, None, finish=hook)
    assert out.kind == "edited" and len(fake.calls) == 1
    head = st.head()[1]
    assert "Their change" in head.pages[0].sections[1].html  # the other edit survived
    assert (
        states(head)["home-gallery-2"] == "generated" and states(head)["hero-photo"] == "generated"
    )
    assert find_samples(head)[0]["slots"] == ["home-gallery-2"]  # the person space is a sample ...
    assert [s["kind"] for s in find_samples(head)] == ["photo"]  # ... the hero photo is not


def test_the_answer_asked_again_on_the_new_head_keeps_its_sample_mark():
    st = MemoryStore(photographer_site())
    first = st.head()[1].pages[0].sections[0]
    other = st.head()[1].model_copy(deep=True)
    other.pages[0].sections[0].html = "<h1>Their headline</h1>"
    st.moves.append(other)
    run, fake, _ = run_with(
        edit_answer(f"@@replace id={first.id}", "<h1>Mine</h1>"),
        edit_answer(f"@@replace id={first.id}", "<h1>Mine, after theirs</h1>"),
    )
    hook = _filling_hook(["home-gallery-2"], ["home-gallery-2"])
    out = edit_bundle(brief(PRACTICE_ASK), st, run, PRACTICE_ASK, None, finish=hook)
    assert out.kind == "edited" and len(fake.calls) == 2
    head = st.head()[1]
    assert "Mine, after theirs" in head.pages[0].sections[0].html
    assert states(head)["home-gallery-2"] == "generated"
    assert find_samples(head)[0]["slots"] == ["home-gallery-2"]


def test_reapply_marks_only_what_luran_wrote_never_the_owners_own_pictures():
    bundle = photographer_site()
    ops = [
        _fill("home-gallery-2"),
        _fill("home-gallery-1"),
    ]  # 1: placed from the owner's own picture
    merged = reapply(bundle, ops, ["home-gallery-2"])
    assert [i["slots"] for i in find_samples(merged)] == [["home-gallery-2"]]
    # a space the owner filled on the newer head is theirs: our write is dropped and nothing is marked
    taken = bundle.model_copy(
        update={
            "assets": [
                (
                    s.model_copy(update={"source": SlotFilled(kind="upload", ref="mine")})
                    if s.slot == "home-gallery-2"
                    else s
                )
                for s in bundle.assets
            ]
        }
    )
    kept = reapply(taken, ops, ["home-gallery-2"])
    assert find_samples(kept) == []
    assert next(s for s in kept.assets if s.slot == "home-gallery-2").source.ref == "mine"
    # a patch that filled a space (nothing left for reapply to write) is marked only when it is a sample
    filled = apply_patch(bundle, Patch(base_version=UUID(int=0), ops=[_fill("home-gallery-2")]))
    assert find_samples(reapply(filled, [], ["home-gallery-2"], {"home-gallery-2"}))
    assert find_samples(reapply(filled, [], [], {"home-gallery-2"})) == []
    assert find_samples(reapply(filled, [], ["home-gallery-2"], set())) == []


def test_the_sample_set_is_what_the_pass_wrote_and_nothing_else():
    bundle = photographer_site()
    done = apply_patch(
        bundle,
        Patch(
            base_version=UUID(int=0),
            ops=[_fill("home-gallery-2"), _fill("hero-photo")],
        ),
    )
    # written: a person space and a hero photo; the first is a stand-in of a person, the second is not
    assert pictures.written_samples(done, [_fill("home-gallery-2"), _fill("hero-photo")]) == [
        "home-gallery-2"
    ]
    # a person space the pass did not write (the owner's own picture) is never a sample
    assert pictures.written_samples(done, [_fill("hero-photo")]) == []
    # a person space it tried to write but that is still empty is not one either
    assert pictures.written_samples(bundle, [_fill("home-gallery-2")]) == []


def test_a_person_space_filled_because_it_was_named_is_marked_though_it_was_not_a_target(
    db_session, world, ai, monkeypatch
):
    """The family portrait already holds an AI picture, so it is not an empty target. The owner asks to
    swap it for a stock photo (practice site): it is written by the pass, so it is a sample."""
    tenant, site = world
    bundle = photographer_site()
    asset = SiteAsset(
        id=uuid4(), site_id=site.id, tenant_id=tenant.id, source=AssetSource.GENERATED,
        url="https://res.cloudinary.com/example/image/upload/x.jpg", alt=SLOTS["home-gallery-2"],
    )  # fmt: skip
    db_session.add(asset)
    db_session.flush()
    held = bundle.model_copy(
        update={
            "assets": [
                (
                    s.model_copy(update={"source": SlotFilled(kind="generated", ref=str(asset.id))})
                    if s.slot == "home-gallery-2"
                    else s
                )
                for s in bundle.assets
            ]
        }
    )
    seed_head(db_session, tenant, site, held)
    use_stock(monkeypatch, LadderStock(hits=("family",)))
    message = "swap the family portrait for a free stock photo, this is for practice"
    thread, last = talk(db_session, tenant, site, [("owner", message)])
    job = edit_job(db_session, tenant, site, thread, last, message)
    answer = edit_answer(
        '@@slot id=home-gallery-2 alt="Family portrait" stock="family portrait"', reply="Done."
    )
    run, _, sink = run_with(answer, MEMORY)
    out = runner.run_edit(db_session, job.id, sink=sink, run=run)
    assert out.status == "succeeded"
    after = current(db_session, site)
    assert states(after)["home-gallery-2"] == "upload"  # the stock photo replaced the AI picture
    assert [i["slots"] for i in find_samples(after)] == [["home-gallery-2"]]
    assert job.request["pictures"]["samples"] == ["home-gallery-2"]
