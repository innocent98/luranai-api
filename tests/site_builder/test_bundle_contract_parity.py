"""The Python bundle contract matches the TypeScript one on the shared corpus (valid and invalid).

The corpus and `bundle-v1.schema.json` are vendored from luran-sites by `scripts/sync_site_contract.py`.
Rule from the corpus README: for every invalid case the SET of (code, path) must equal
`expectedErrors`, except that a structural fault may carry a different code if the path is the same.
"""

import json
from pathlib import Path

import pytest
from jsonschema import Draft7Validator

from app.site_builder.bundle.model import validate_bundle

CORPUS = Path(__file__).parent / "bundle_corpus"
SCHEMA = (
    Path(__file__).resolve().parents[2] / "app/site_builder/contract/schema/bundle-v1.schema.json"
)
CROSS_AND_SIZE = {
    "duplicate_section_id",
    "duplicate_page_path",
    "duplicate_slot",
    "first_page_not_home",
    "html_forbidden_tag",
    "total_too_large",
    "html_too_large",
    "css_too_large",
    "js_too_large",
}


def _cases(sub: str) -> list[Path]:
    return sorted((CORPUS / sub).glob("*.json"))


def test_the_corpus_is_all_there():
    assert len(_cases("valid")) == 4 and len(_cases("invalid")) == 50


@pytest.mark.parametrize("path", _cases("invalid"), ids=lambda p: p.stem)
def test_every_invalid_case_says_why_and_what_it_expects(path):
    case = json.loads(path.read_text())
    assert case["reason"].strip() and case["description"].strip()
    assert case["expectedErrors"] and all(
        {"code", "path"} <= set(e) for e in case["expectedErrors"]
    )


@pytest.mark.parametrize("path", _cases("valid"), ids=lambda p: p.stem)
def test_valid_bundles_are_accepted(path):
    found, errors = validate_bundle(json.loads(path.read_text())["bundle"])
    assert errors == [] and found is not None


@pytest.mark.parametrize("path", _cases("invalid"), ids=lambda p: p.stem)
def test_invalid_bundles_produce_the_expected_errors(path):
    case = json.loads(path.read_text())
    found, errors = validate_bundle(case["bundle"])
    assert found is None, case["description"]
    got = {(e.code, e.path) for e in errors}
    want = {(e["code"], e["path"]) for e in case["expectedErrors"]}
    assert {p for _, p in got} == {p for _, p in want}, case["description"]
    assert {c for c, _ in got if c in CROSS_AND_SIZE} == {c for c, _ in want if c in CROSS_AND_SIZE}
    assert got == want, case["description"]  # exact today; relax only per the README rule above


def test_the_vendored_json_schema_is_itself_valid():
    Draft7Validator.check_schema(json.loads(SCHEMA.read_text()))


@pytest.mark.parametrize("path", _cases("valid"), ids=lambda p: p.stem)
def test_valid_bundles_satisfy_the_json_schema(path):
    schema = json.loads(SCHEMA.read_text())
    assert list(Draft7Validator(schema).iter_errors(json.loads(path.read_text())["bundle"])) == []


def _structural(path: Path) -> bool:
    """Not a cross rule or a byte limit (JSON Schema cannot express those)."""
    return not {e["code"] for e in json.loads(path.read_text())["expectedErrors"]} & CROSS_AND_SIZE


@pytest.mark.parametrize(
    "path", [p for p in _cases("invalid") if _structural(p)], ids=lambda p: p.stem
)
def test_structural_faults_also_fail_the_json_schema(path):
    case = json.loads(path.read_text())
    schema = json.loads(SCHEMA.read_text())
    assert list(Draft7Validator(schema).iter_errors(case["bundle"])), case["description"]
