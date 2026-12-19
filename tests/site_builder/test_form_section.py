"""The `form` section (renderer contract, luran-sites PR #9) through every gate the API owns.

Before the contract was re-synced (renderer main `ca6e63f`) the vendored schema had no `form` type, so
a spec holding one was refused by the version store, the publish gate and the edit engine with an
"unknown section type" error. These tests pin the new behaviour: a well-formed form section passes
every gate, a malformed one is refused with a path, and the AI writer is told (and checked) not to
add one, because the collection key it must name is created by the owner in the dashboard.
"""

import copy
import json

import pytest

from app.db.models.site import VersionAuthor, VersionSource
from app.services.entitlements import get_entitlements
from app.site_builder.blueprints import load_blueprint
from app.site_builder.contract import validate_site_spec
from app.site_builder.edit_engine import apply_edit_ops, evaluate_edit_safety
from app.site_builder.edit_prompt import system_prompt as edit_system_prompt
from app.site_builder.errors import SiteError
from app.site_builder.linter import ground_contact, lint_spec
from app.site_builder.prompt import build_system_prompt
from app.site_builder.schema_tools import describe_schema, strict_response_format
from app.site_builder.service import SiteService
from tests.entitlements.helpers import make_tenant
from tests.site_builder.conftest import CORPUS, spec
from tests.site_builder.sb_fixtures import brief, generated

FORM = {
    "id": "contact-form",
    "type": "form",
    "variant": "card",
    "heading": "Send us a message",
    "body": "We reply within a day.",
    "collection": "enquiry",
}


def _with_form(**changes):
    doc = spec()
    doc["pages"][0]["sections"].append({**FORM, **changes})
    return doc


def _paths(errors):
    return {e["path"] for e in errors}


# --- the vendored contract knows the block ----------------------------------------------------


def test_the_vendored_contract_lists_the_form_block():
    assert validate_site_spec(_with_form()) == []
    catalogue = describe_schema()
    assert '"form"' in catalogue and "collection" in catalogue


def test_the_shared_corpus_carries_form_cases():
    # The renderer owns these files; a re-sync that dropped them would silently lose the proof.
    valid = json.loads((CORPUS / "valid" / "all-blocks-and-variants.json").read_text())["spec"]
    types = {s["type"] for p in valid["pages"] for s in p["sections"]}
    assert "form" in types
    for name in ("missing-form-collection", "pattern-form-key-upper", "enum-form-variant"):
        assert (CORPUS / "invalid" / f"{name}.json").exists()


@pytest.mark.parametrize("variant", ["card", "split"])
def test_both_variants_pass(variant):
    assert validate_site_spec(_with_form(variant=variant)) == []


@pytest.mark.parametrize(
    "change,path_tail",
    [
        ({"collection": None}, "collection"),  # removed below: a form must name its collection
        ({"collection": "Enquiry"}, "collection"),  # keys are lower case
        ({"collection": "9lives"}, "collection"),  # and start with a letter
        ({"collection": "x" * 41}, "collection"),
        ({"variant": "wide"}, "variant"),
        ({"heading": ""}, "heading"),
        ({"heading": "h" * 91}, "heading"),
        ({"body": "b" * 221}, "body"),
    ],
)
def test_a_malformed_form_is_refused_with_its_path(change, path_tail):
    doc = _with_form()
    section = doc["pages"][0]["sections"][-1]
    for key, value in change.items():
        if value is None:
            del section[key]
        else:
            section[key] = value
    errors = validate_site_spec(doc)
    assert errors, change
    assert any(e.path.endswith(path_tail) for e in errors), errors


def test_an_unknown_property_on_a_form_is_refused():
    doc = _with_form(
        fields=[{"name": "x"}]
    )  # fields come live from the owner's form, never the spec
    assert validate_site_spec(doc)


def test_a_form_may_not_carry_a_script_in_its_text_through_an_edit():
    # The contract only shapes the section; text safety is the edit gate's job, and it covers forms.
    before = spec()
    result = apply_edit_ops(before, _add_op({**FORM, "heading": "<script>alert(1)</script>"}))
    assert result.ok, result.errors
    assert evaluate_edit_safety(before, result.spec)["verdict"] != "ok"


# --- the version store (what POST/PUT versions and publish run) ---------------------------------


def _site(db, tenant):
    ent = get_entitlements(tenant, db)
    return SiteService(db).create(tenant.id, None, ent, name="Form Shop", slug="form-shop")


def test_the_version_store_accepts_a_form_section(db_session):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant)
    version = SiteService(db_session).create_version(
        tenant.id,
        site.id,
        _with_form(),
        author_type=VersionAuthor.USER,
        source=VersionSource.DIRECT,
    )
    saved = [s for p in version.spec["pages"] for s in p["sections"] if s["type"] == "form"]
    assert saved == [{**FORM, "tone": "default"}] or saved[0]["collection"] == "enquiry"


def test_the_version_store_refuses_a_malformed_form(db_session):
    tenant = make_tenant(db_session, "professional")
    site = _site(db_session, tenant)
    doc = _with_form(collection="Not A Key")
    with pytest.raises(SiteError) as e:
        SiteService(db_session).create_version(
            tenant.id, site.id, doc, author_type=VersionAuthor.USER, source=VersionSource.DIRECT
        )
    assert (e.value.status_code, e.value.code) == (422, "invalid_spec")
    assert any(p.endswith("collection") for p in _paths(e.value.extra["errors"]))


# --- the edit engine ---------------------------------------------------------------------------


def _add_op(section):
    return [{"op": "add_section", "pageId": "home", "afterSectionId": None, "section": section}]


def test_the_edit_engine_can_move_and_edit_a_form_section():
    before = _with_form()
    ops = [
        {
            "op": "update_section",
            "sectionId": "contact-form",
            "props": {"heading": "Ask us anything", "variant": "split"},
        }
    ]
    result = apply_edit_ops(before, ops)
    assert result.ok, result.errors
    form = next(s for s in result.spec["pages"][0]["sections"] if s["id"] == "contact-form")
    assert (form["heading"], form["variant"], form["collection"]) == (
        "Ask us anything",
        "split",
        "enquiry",
    )


def test_the_edit_engine_accepts_an_added_form_and_refuses_a_malformed_one():
    base = spec()
    ok = apply_edit_ops(copy.deepcopy(base), _add_op({**FORM, "id": "new-form"}))
    assert ok.ok, ok.errors
    bad = apply_edit_ops(
        copy.deepcopy(base), _add_op({**FORM, "id": "bad-form", "collection": "NO"})
    )
    assert not bad.ok
    assert {e.code for e in bad.errors} == {"malformed_op"}


# --- the AI writer ----------------------------------------------------------------------------


def test_the_generator_is_told_not_to_add_a_form_and_the_linter_enforces_it():
    prompt = build_system_prompt(load_blueprint("salon_services"), "n0nce")
    assert "never add a `form` section" in prompt
    b = copy.deepcopy(brief("glow-salon"))
    doc, _ = ground_contact(generated("glow-salon"), b)
    assert "form_not_allowed" not in {f.code for f in lint_spec(doc, b)}
    doc["pages"][0]["sections"].append(copy.deepcopy(FORM))
    findings = [f for f in lint_spec(doc, b) if f.code == "form_not_allowed"]
    assert findings and findings[0].severity == "error"


def test_the_editor_prompt_knows_the_block_but_may_not_invent_a_form():
    prompt = edit_system_prompt()
    assert '"form"' in prompt  # the catalogue is derived from the contract
    assert "never add one or invent a key" in prompt


def test_the_strict_response_format_still_builds_with_the_form_block():
    # The generator sends this schema to the model; a block that cannot be expressed strictly would
    # break every generation, not just forms.
    for level in range(3):
        fmt = strict_response_format(level)
        assert "form" in json.dumps(fmt)
