"""The block format the model writes: it round-trips a bundle, parses as it streams, and becomes ops."""

import pytest

from app.site_builder.bundle.model import Bundle
from app.site_builder.bundle.patch import apply_patch
from app.site_builder.engine.directives import (
    DirectiveParser,
    assemble_bundle,
    build_patch,
    contract_problems,
    drop_known_slots,
    ops_from_blocks,
    parse_directives,
)
from tests.site_builder.engine_helpers import NAMES, answer, corpus, edit_answer


@pytest.mark.parametrize("name", NAMES)
def test_a_bundle_written_in_blocks_reads_back_as_the_same_bundle(name):
    original = corpus(name)
    parsed = parse_directives(answer(original))
    assert parsed.ended
    doc, problems = assemble_bundle(parsed.blocks)
    rebuilt, contract = contract_problems(doc)
    assert problems == [] and contract == []
    assert rebuilt == original


def test_the_parser_hands_over_a_block_as_soon_as_the_next_one_starts():
    seen: list[str] = []
    text = answer(corpus("portfolio-developer"))
    parser = DirectiveParser(on_block=lambda b: seen.append(b.kind))
    # five characters at a time, like a slow stream: lines are split in arbitrary places
    for start in range(0, len(text) // 2, 5):
        parser.feed(text[start : start + 5])
    assert seen and "reply" not in seen and "end" not in seen  # half way: the early blocks are out
    parser.feed(text[len(text) // 2 // 5 * 5 :])
    parser.finish()
    reference = parse_directives(text)
    assert [b.kind for b in parser.blocks] == [b.kind for b in reference.blocks]
    assert parser.ended


def test_an_answer_without_end_is_marked_as_cut_off():
    parsed = parse_directives(
        '@@meta\n{}\n@@page path=/ title="x" description="y"\n@@section id=hero\n<h1>'
    )
    assert not parsed.ended


def _base() -> Bundle:
    return corpus("portfolio-developer")


def _apply(*blocks: str) -> Bundle:
    base = _base()
    ops, problems = ops_from_blocks(parse_directives(edit_answer(*blocks)).blocks)
    assert problems == []
    patch, problems = build_patch(drop_known_slots(ops, {s.slot for s in base.assets}), None)
    assert patch is not None, problems
    return apply_patch(base, patch)


def test_replace_changes_only_that_section():
    base = _base()
    sec = base.pages[0].sections[0]
    out = _apply(f"@@replace id={sec.id}", "<h2>Fresh</h2>")
    assert out.pages[0].sections[0].html.strip() == "<h2>Fresh</h2>"
    assert out.pages[0].sections[1:] == base.pages[0].sections[1:]
    assert out.css == base.css and out.layout == base.layout


def test_remove_add_after_and_css_append():
    base = _base()
    first, second = base.pages[0].sections[0], base.pages[0].sections[1]
    out = _apply(
        f"@@remove id={second.id}",
        f"@@add_after after={first.id} id=extra-note",
        "<p>Extra</p>",
        "@@css_append",
        ".extra{color:red}",
    )
    ids = [s.id for s in out.pages[0].sections]
    assert second.id not in ids and ids[1] == "extra-note"
    assert out.css.endswith(".extra{color:red}") and out.css.startswith(base.css.rstrip()[:20])


def test_an_edit_that_names_nothing_it_can_do_is_reported_in_words_for_the_model():
    ops, problems = ops_from_blocks(
        parse_directives(edit_answer("@@frobnicate id=x", "<p>")).blocks
    )
    assert ops == [] and problems and "frobnicate" in problems[0].message
    ops, problems = ops_from_blocks(
        parse_directives(edit_answer("@@replace", "<p>no id</p>")).blocks
    )
    assert problems


def test_a_new_image_slot_is_declared_from_the_markup():
    base = _base()
    sec = base.pages[0].sections[0]
    out = _apply(f"@@replace id={sec.id}", '<img data-slot="team-photo" alt="The team">')
    assert any(s.slot == "team-photo" and s.alt == "The team" for s in out.assets)
