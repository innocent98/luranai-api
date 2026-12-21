"""Patch application (plan 2.2): pure, atomic, and the result is re-validated and re-scanned."""

from uuid import uuid4

import pytest

from app.site_builder.bundle.model import Bundle, Patch
from app.site_builder.bundle.patch import PatchError, apply_patch
from tests.site_builder.bundle_helpers import bundle, page, section


def base() -> Bundle:
    return Bundle.model_validate(
        bundle(
            pages=[
                page(
                    "/",
                    [
                        section("hero"),
                        section("menu", "<h2>Menu</h2>"),
                        section("cta", "<p>Call</p>"),
                    ],
                ),
                page("/about", [section("bio", "<p>Bio</p>")]),
            ],
            assets=[{"slot": "hero-image", "alt": "x", "source": {"kind": "none"}}],
        )
    )


def make(*ops: dict) -> Patch:
    return Patch.model_validate({"base_version": str(uuid4()), "ops": list(ops)})


def apply(*ops: dict) -> Bundle:
    return apply_patch(base(), make(*ops))


def fails(*ops: dict) -> PatchError:
    with pytest.raises(PatchError) as err:
        apply(*ops)
    return err.value


def ids(b: Bundle, path: str = "/") -> list[str]:
    return [s.id for s in next(p for p in b.pages if p.path == path).sections]


# --- each op -------------------------------------------------------------------------------------


def test_replace_changes_only_the_named_section():
    before = base()
    after = apply({"op": "replace", "id": "menu", "html": "<h2>New menu</h2>"})
    assert after.pages[0].sections[1].html == "<h2>New menu</h2>"
    assert ids(after) == ids(before)
    assert after.pages[0].sections[0] == before.pages[0].sections[0]
    assert after.pages[1] == before.pages[1] and after.css == before.css


def test_replace_on_another_page():
    after = apply({"op": "replace", "page": "/about", "id": "bio", "html": "<p>New</p>"})
    assert after.pages[1].sections[0].html == "<p>New</p>"


def test_add_after_inserts_in_place_and_at_the_start():
    assert ids(
        apply({"op": "add_after", "after_id": "hero", "id": "gallery", "html": "<p>g</p>"})
    ) == [
        "hero",
        "gallery",
        "menu",
        "cta",
    ]
    assert ids(
        apply({"op": "add_after", "after_id": None, "id": "banner", "html": "<p>b</p>"})
    ) == [
        "banner",
        "hero",
        "menu",
        "cta",
    ]
    assert (
        ids(apply({"op": "add_after", "after_id": "cta", "id": "last-one", "html": "<p>l</p>"}))[-1]
        == "last-one"
    )


def test_remove_a_section():
    assert ids(apply({"op": "remove", "id": "menu"})) == ["hero", "cta"]


def test_reorder_a_permutation():
    assert ids(apply({"op": "reorder", "ids": ["cta", "hero", "menu"]})) == ["cta", "hero", "menu"]


def test_add_page_and_remove_page():
    added = apply({"op": "add_page", "page": page("/faq", [section("faq-list")])})
    assert [p.path for p in added.pages] == ["/", "/about", "/faq"]
    removed = apply({"op": "remove_page", "path": "/about"})
    assert [p.path for p in removed.pages] == ["/"]


def test_set_layout_replaces_removes_and_leaves_alone():
    before = base()
    after = apply({"op": "set_layout", "header": section("new-header", "<nav>x</nav>")})
    assert after.layout.header.id == "new-header" and after.layout.footer == before.layout.footer
    after = apply({"op": "set_layout", "footer": None})
    assert after.layout.footer is None and after.layout.header == before.layout.header
    after = apply({"op": "set_layout", "header": None, "footer": section("foot", "<p>f</p>")})
    assert after.layout.header is None and after.layout.footer.id == "foot"


def test_set_layout_may_reuse_its_own_id():
    after = apply({"op": "set_layout", "header": section("site-header", "<nav>new</nav>")})
    assert after.layout.header.html == "<nav>new</nav>"


def test_css_and_js_ops():
    assert apply({"op": "css_append", "css": "a{color:red}"}).css == "body{margin:0}\na{color:red}"
    assert apply({"op": "css_replace", "css": "p{margin:0}"}).css == "p{margin:0}"
    assert apply({"op": "js_replace", "js": "var a = 1;"}).js == "var a = 1;"


def test_set_meta_changes_only_what_is_named():
    after = apply({"op": "set_meta", "meta": {"title": "New title", "themeColor": "#112233"}})
    assert after.meta.title == "New title" and after.meta.themeColor == "#112233"
    assert after.meta.description == base().meta.description and after.meta.lang == "en"


def test_set_slot_replaces_or_adds():
    filled = {"slot": "hero-image", "alt": "A dish", "source": {"kind": "upload", "ref": "abc"}}
    after = apply({"op": "set_slot", "slot": filled})
    assert len(after.assets) == 1 and after.assets[0].source.kind == "upload"
    other = {"slot": "gallery-one", "alt": "g", "source": {"kind": "none"}}
    assert [a.slot for a in apply({"op": "set_slot", "slot": other}).assets] == [
        "hero-image",
        "gallery-one",
    ]


def test_later_ops_see_earlier_ones():
    after = apply(
        {"op": "add_page", "page": page("/faq", [section("faq-list")])},
        {
            "op": "add_after",
            "page": "/faq",
            "after_id": "faq-list",
            "id": "faq-more",
            "html": "<p>m</p>",
        },
        {"op": "remove", "id": "hero"},
        {
            "op": "add_after",
            "after_id": None,
            "id": "hero",
            "html": "<h1>again</h1>",
        },  # the id is free again
    )
    assert ids(after, "/faq") == ["faq-list", "faq-more"] and ids(after)[0] == "hero"


# --- each error ----------------------------------------------------------------------------------


def test_missing_section_and_page():
    assert fails({"op": "replace", "id": "nope", "html": "x"}).code == "missing_section"
    assert (
        fails({"op": "replace", "page": "/about", "id": "hero", "html": "x"}).code
        == "missing_section"
    )
    assert fails({"op": "remove", "id": "nope"}).code == "missing_section"
    assert (
        fails({"op": "add_after", "after_id": "nope", "id": "new-one", "html": "x"}).code
        == "missing_section"
    )
    assert (
        fails({"op": "replace", "page": "/ghost", "id": "hero", "html": "x"}).code == "missing_page"
    )
    assert fails({"op": "remove_page", "path": "/ghost"}).code == "missing_page"
    assert fails({"op": "reorder", "page": "/ghost", "ids": ["aa"]}).code == "missing_page"


def test_duplicate_ids_across_the_whole_bundle():
    assert (
        fails({"op": "add_after", "after_id": None, "id": "bio", "html": "x"}).code
        == "duplicate_id"
    )
    assert (
        fails({"op": "add_after", "after_id": None, "id": "site-footer", "html": "x"}).code
        == "duplicate_id"
    )
    assert fails({"op": "add_page", "page": page("/faq", [section("hero")])}).code == "duplicate_id"
    assert (
        fails({"op": "add_page", "page": page("/faq", [section("dup-id"), section("dup-id")])}).code
        == "duplicate_id"
    )
    assert fails({"op": "set_layout", "header": section("hero")}).code == "duplicate_id"


def test_duplicate_page_path():
    assert (
        fails({"op": "add_page", "page": page("/about", [section("another")])}).code
        == "duplicate_page"
    )
    assert (
        fails({"op": "add_page", "page": page("/", [section("another")])}).code == "duplicate_page"
    )


@pytest.mark.parametrize(
    "ids_",
    [
        ["hero", "menu"],
        ["hero", "menu", "cta", "bio"],
        ["hero", "hero", "menu"],
        ["hero", "menu", "ghost"],
    ],
)
def test_reorder_must_be_a_permutation(ids_):
    assert fails({"op": "reorder", "ids": ids_}).code == "bad_reorder"


def test_home_and_the_last_page_cannot_be_removed():
    assert fails({"op": "remove_page", "path": "/"}).code == "last_page"
    only = Bundle.model_validate(bundle())
    with pytest.raises(PatchError) as err:
        apply_patch(only, make({"op": "remove_page", "path": "/"}))
    assert err.value.code == "last_page"


def test_a_page_keeps_at_least_one_section():
    assert fails({"op": "remove", "page": "/about", "id": "bio"}).code == "last_section"
    assert (
        fails(
            {"op": "remove", "id": "hero"},
            {"op": "remove", "id": "menu"},
            {"op": "remove", "id": "cta"},
        ).code
        == "last_section"
    )


def test_too_many_ops_for_a_patch_built_without_validation():
    patch = Patch.model_construct(
        base_version=uuid4(),
        ops=[make({"op": "css_append", "css": "a{}"}).ops[0]] * 41,
    )
    with pytest.raises(PatchError) as err:
        apply_patch(base(), patch)
    assert err.value.code == "too_many_ops"


def test_an_empty_patch_is_refused():
    patch = Patch.model_construct(base_version=uuid4(), ops=[])
    with pytest.raises(PatchError) as err:
        apply_patch(base(), patch)
    assert err.value.code == "empty_patch"


def test_the_result_is_revalidated():
    many = {"op": "add_page", "page": page("/p0", [section("pp-00")])}
    ops = [{**many, "page": page(f"/p{i}", [section(f"pp-{i:02d}")])} for i in range(11)]
    assert fails(*ops).code == "invalid_bundle"  # 2 + 11 pages is over 12
    assert fails({"op": "css_append", "css": "a" * (150 * 1024)}).code == "invalid_bundle"


def test_the_result_is_rescanned():
    err = fails(
        {"op": "replace", "id": "menu", "html": '<img data-slot="a" alt="x" onerror=alert(1)>'}
    )
    assert err.code == "unsafe_bundle"
    assert {f.rule for f in err.findings} == {"event-handler-attr"}
    assert "event-handler-attr" in err.message
    assert fails({"op": "css_append", "css": "@import 'x.css';"}).findings[0].rule == "css-import"
    assert fails({"op": "js_replace", "js": "eval(1)"}).findings[0].rule == "js-forbidden"
    assert (
        fails(
            {
                "op": "set_layout",
                "header": section("hdr", '<form action="https://evil.test"></form>'),
            }
        ).code
        == "unsafe_bundle"
    )


def test_a_script_tag_is_refused_by_the_contract_before_the_scan_runs():
    err = fails({"op": "replace", "id": "menu", "html": "<script>alert(1)</script>"})
    assert err.code == "invalid_bundle" and "html_forbidden_tag" in err.message


def test_errors_name_the_op_that_failed():
    err = fails({"op": "css_append", "css": "a{}"}, {"op": "remove", "id": "nope"})
    assert err.op_index == 1 and "remove" in err.message and "nope" in err.message


# --- atomic and pure ----------------------------------------------------------------------------


def test_ops_are_atomic_a_failing_last_op_leaves_the_input_unchanged():
    original = base()
    snapshot = original.model_dump()
    patch = make(
        {"op": "replace", "id": "hero", "html": "<h1>changed</h1>"},
        {"op": "css_append", "css": "a{}"},
        {"op": "remove", "id": "ghost"},
    )
    with pytest.raises(PatchError):
        apply_patch(original, patch)
    assert original.model_dump() == snapshot


def test_a_successful_patch_does_not_mutate_its_input_either():
    original = base()
    snapshot = original.model_dump()
    result = apply_patch(original, make({"op": "replace", "id": "hero", "html": "<h1>x</h1>"}))
    assert original.model_dump() == snapshot and result is not original
    result.pages[0].sections[0].html = "mutated"
    assert original.pages[0].sections[0].html != "mutated"


def test_the_result_is_a_valid_bundle_instance():
    result = apply({"op": "css_append", "css": "a{}"})
    assert isinstance(result, Bundle)
    Bundle.model_validate(result.model_dump())
