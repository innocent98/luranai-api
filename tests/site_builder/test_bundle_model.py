"""The bundle contract (plan 2.1) and patch ops (plan 2.2) as pydantic models."""

import copy
import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.site_builder.bundle.model import Bundle, Patch, bundle_size
from tests.site_builder.bundle_helpers import bundle, page, section


def rejects(doc: dict, needle: str = "") -> None:
    with pytest.raises(ValidationError) as err:
        Bundle.model_validate(doc)
    assert needle in str(err.value)


def test_a_small_bundle_parses_and_round_trips():
    doc = bundle()
    parsed = Bundle.model_validate(doc)
    assert parsed.pages[0].sections[1].id == "menu"
    assert parsed.meta.lang == "en"
    assert json.loads(parsed.model_dump_json(exclude_none=False)) == doc


def test_lang_defaults_to_en_and_theme_colour_is_optional():
    doc = bundle(meta={"title": "T", "description": "D"})
    parsed = Bundle.model_validate(doc)
    assert parsed.meta.lang == "en" and parsed.meta.themeColor is None


def test_theme_colour_must_be_a_six_digit_hex():
    rejects(bundle(meta={"title": "T", "description": "D", "themeColor": "red"}), "themeColor")
    Bundle.model_validate(bundle(meta={"title": "T", "description": "D", "themeColor": "#0a1B2c"}))


@pytest.mark.parametrize("field,limit", [("title", 70), ("description", 200)])
def test_meta_lengths(field, limit):
    meta = {"title": "T", "description": "D"}
    meta[field] = "x" * (limit + 1)
    rejects(bundle(meta=meta), field)
    meta[field] = "x" * limit
    Bundle.model_validate(bundle(meta=meta))


def test_unknown_keys_are_refused_everywhere():
    rejects(bundle(extra=1), "extra")
    doc = bundle()
    doc["pages"][0]["sections"][0]["onclick"] = "x"
    rejects(doc, "onclick")
    doc = bundle()
    doc["layout"]["sidebar"] = None
    rejects(doc, "sidebar")


def test_version_must_be_one():
    rejects(bundle(version=2), "version")


@pytest.mark.parametrize("sid", ["Hero", "1hero", "h", "a" * 42, "he ro", "he_ro", "hé"])
def test_bad_section_ids_are_refused(sid):
    rejects(bundle(pages=[page("/", [section(sid)])]), "id")


@pytest.mark.parametrize("sid", ["hi", "hero-1", "a" + "b" * 40])
def test_good_section_ids_are_accepted(sid):
    Bundle.model_validate(bundle(pages=[page("/", [section(sid)])]))


def test_section_ids_are_unique_across_layout_and_pages():
    doc = bundle(pages=[page("/", [section("site-header")])])
    rejects(doc, "duplicate section id")
    doc = bundle(pages=[page("/", [section("a1")]), page("/about", [section("a1")])])
    rejects(doc, "duplicate section id")


def test_first_page_must_be_home_and_paths_unique():
    rejects(bundle(pages=[page("/about")]), "first page")
    rejects(
        bundle(pages=[page("/"), page("/about"), page("/about", [section("other")])]),
        "duplicate page",
    )


@pytest.mark.parametrize(
    "path", ["/Admin", "/a b", "about", "/a/b/c", "/a//b", "/about/", "/" + "a" * 60, "/x_y"]
)
def test_bad_page_paths(path):
    rejects(bundle(pages=[page("/"), page(path, [section("other")])]), "path")


def test_nested_page_path_is_accepted():
    Bundle.model_validate(bundle(pages=[page("/"), page("/menu/lunch", [section("lunch")])]))


def test_page_and_section_counts():
    rejects(bundle(pages=[]), "pages")
    rejects(bundle(pages=[page("/", [])]), "sections")
    pages = [page("/")] + [page(f"/p{i}", [section(f"s-p{i}")]) for i in range(12)]
    rejects(bundle(pages=pages), "pages")
    many = [section(f"sec-{i:02d}") for i in range(61)]
    rejects(bundle(pages=[page("/", many)]), "sections")
    Bundle.model_validate(bundle(pages=[page("/", many[:60])]))


def test_size_limits_for_css_js_and_html():
    rejects(bundle(css="a" * (150 * 1024 + 1)), "css")
    rejects(bundle(js="a" * (100 * 1024 + 1)), "js")
    rejects(bundle(pages=[page("/", [section("hero", "a" * (40 * 1024 + 1))])]), "html")
    Bundle.model_validate(bundle(css="a" * (150 * 1024), js="a" * (100 * 1024)))


def test_601kb_bundle_is_rejected():
    # 16 sections of 39KB across 2 pages is over 600KB without any single field being over its own cap
    pages = [
        page("/", [section(f"a-{i:02d}", "x" * 39000) for i in range(8)]),
        page("/more", [section(f"b-{i:02d}", "x" * 39000) for i in range(8)]),
    ]
    rejects(bundle(pages=pages), "total size")


def test_size_counts_bytes_not_characters():
    # 40K two-byte characters is 80KB: over the html cap even though it is "40000 characters"
    rejects(bundle(pages=[page("/", [section("hero", "é" * 40000)])]), "html")


def test_bundle_size_is_the_compact_utf8_json_length():
    doc = bundle()
    assert bundle_size(Bundle.model_validate(doc)) == len(
        json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode()
    )


def test_layout_parts_may_be_null():
    parsed = Bundle.model_validate(bundle(layout={"header": None, "footer": None}))
    assert parsed.layout.header is None


def test_slots():
    slot = {"slot": "hero-image", "alt": "A bowl of jollof rice", "source": {"kind": "none"}}
    parsed = Bundle.model_validate(bundle(assets=[slot]))
    assert parsed.assets[0].source.kind == "none"
    for kind in ("upload", "offering", "generated"):
        Bundle.model_validate(bundle(assets=[{**slot, "source": {"kind": kind, "ref": "abc"}}]))
    rejects(bundle(assets=[{**slot, "source": {"kind": "upload"}}]), "ref")
    rejects(bundle(assets=[{**slot, "source": {"kind": "none", "ref": "x"}}]), "ref")
    rejects(bundle(assets=[{**slot, "source": {"kind": "url", "ref": "x"}}]), "source")
    rejects(bundle(assets=[{**slot, "alt": "a" * 161}]), "alt")
    rejects(bundle(assets=[{**slot, "slot": "Hero"}]), "slot")
    rejects(bundle(assets=[slot, slot]), "duplicate slot")
    rejects(bundle(assets=[{**slot, "slot": f"s-{i:02d}"} for i in range(41)]), "assets")


# --- patches ------------------------------------------------------------------------------------


def patch(*ops: dict) -> dict:
    return {"base_version": str(uuid4()), "ops": list(ops)}


def test_every_op_kind_parses():
    ops = [
        {"op": "replace", "id": "hero", "html": "<p>x</p>"},
        {"op": "add_after", "page": "/about", "after_id": None, "id": "intro", "html": "<p>x</p>"},
        {"op": "add_after", "after_id": "hero", "id": "intro2", "html": "<p>x</p>"},
        {"op": "remove", "id": "hero"},
        {"op": "reorder", "ids": ["a1", "b2"]},
        {"op": "add_page", "page": page("/faq", [section("faq-1")])},
        {"op": "remove_page", "path": "/faq"},
        {"op": "set_layout", "header": section("hdr"), "footer": None},
        {"op": "css_append", "css": "a{}"},
        {"op": "css_replace", "css": "a{}"},
        {"op": "js_replace", "js": ""},
        {"op": "set_meta", "meta": {"title": "New"}},
        {"op": "set_slot", "slot": {"slot": "hero", "alt": "x", "source": {"kind": "none"}}},
    ]
    parsed = Patch.model_validate(patch(*ops))
    assert [o.op for o in parsed.ops] == [o["op"] for o in ops]
    assert parsed.ops[0].page == "/"  # page defaults to "/"


def test_set_layout_distinguishes_absent_from_null():
    parsed = Patch.model_validate(patch({"op": "set_layout", "header": None}))
    op = parsed.ops[0]
    assert "header" in op.model_fields_set and "footer" not in op.model_fields_set


def test_patch_op_count_and_unknown_ops():
    one = {"op": "remove", "id": "hero"}
    with pytest.raises(ValidationError):
        Patch.model_validate(patch())
    with pytest.raises(ValidationError):
        Patch.model_validate(patch(*[one] * 41))
    Patch.model_validate(patch(*[one] * 40))
    with pytest.raises(ValidationError):
        Patch.model_validate(patch({"op": "drop_table"}))
    with pytest.raises(ValidationError):
        Patch.model_validate(patch({**one, "extra": 1}))
    with pytest.raises(ValidationError):
        Patch.model_validate({"base_version": "not-a-uuid", "ops": [one]})


def test_patch_fields_are_bounded():
    with pytest.raises(ValidationError):
        Patch.model_validate(patch({"op": "replace", "id": "Bad Id", "html": ""}))
    with pytest.raises(ValidationError):
        Patch.model_validate(patch({"op": "replace", "id": "hero", "html": "a" * (40 * 1024 + 1)}))
    with pytest.raises(ValidationError):
        Patch.model_validate(patch({"op": "css_append", "css": "a" * (150 * 1024 + 1)}))
    with pytest.raises(ValidationError):
        Patch.model_validate(patch({"op": "set_meta", "meta": {"title": "x" * 71}}))
    with pytest.raises(ValidationError):
        Patch.model_validate(patch({"op": "remove", "page": "/Admin", "id": "hero"}))


def test_models_do_not_share_state_with_the_input():
    doc = bundle()
    before = copy.deepcopy(doc)
    Bundle.model_validate(doc)
    assert doc == before
