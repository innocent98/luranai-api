"""The Python contract matches the TypeScript engine on the shared corpus (valid, invalid, migrate).

The corpus is vendored by `scripts/sync_site_contract.py`; the `ops` directory belongs to the edit
engine (B3). Rule from the corpus README: for every invalid case the SET of (code, path) must equal
`expectedErrors`; messages are not compared.
"""

import json
import re
from pathlib import Path

import pytest

from app.site_builder.contract import migrate_to_latest, parse_site_spec, validate_site_spec
from app.site_builder.contract.migrate import LATEST_SCHEMA_VERSION

CORPUS = Path(__file__).parent / "contract_corpus"


def _cases(sub: str) -> list[Path]:
    return sorted((CORPUS / sub).glob("*.json"))


def _ids(paths: list[Path]) -> list[str]:
    return [p.stem for p in paths]


def test_the_corpus_is_all_there():
    assert len(_cases("valid")) >= 13 and len(_cases("invalid")) >= 150


@pytest.mark.parametrize("path", _cases("valid"), ids=_ids(_cases("valid")))
def test_valid_documents_are_accepted(path):
    case = json.loads(path.read_text())
    assert [str(e) for e in validate_site_spec(case["spec"])] == []


@pytest.mark.parametrize("path", _cases("invalid"), ids=_ids(_cases("invalid")))
def test_invalid_documents_produce_exactly_the_expected_errors(path):
    case = json.loads(path.read_text())
    got = {(e.code, e.path) for e in validate_site_spec(case["spec"])}
    want = {(e["code"], e["path"]) for e in case["expectedErrors"]}
    assert got == want, case["description"]


@pytest.mark.parametrize(
    "path",
    [
        p
        for p in _cases("migrate")
        if re.match(r"v\d+-.*\.json", p.name) and ".expected" not in p.name
    ],
    ids=lambda p: p.stem,
)
def test_old_documents_migrate_to_the_pinned_latest_form(path):
    expected = json.loads(path.with_suffix(".expected.json").read_text())
    before = json.loads(path.read_text())
    doc, from_version, error = migrate_to_latest(before)
    assert error is None and "version" not in doc and doc["schema_version"] == 1
    assert (from_version, LATEST_SCHEMA_VERSION) == (expected["from"], expected["to"])
    assert before == json.loads(path.read_text()), "migration must not mutate its input"
    assert validate_site_spec(doc) == []
    spec, errors = parse_site_spec(
        before
    )  # migrate + validate + defaults, like the TS parseSiteSpec
    assert errors == [] and spec == expected["spec"]


@pytest.mark.parametrize(
    "case",
    json.loads((CORPUS / "migrate" / "errors.json").read_text()),
    ids=lambda c: c["description"],
)
def test_undecidable_documents_are_refused(case):
    doc, _from, error = migrate_to_latest(case["input"])
    assert doc is None and error["code"] == case["expectedCode"]
    spec, errors = parse_site_spec(case["input"])
    assert spec is None and errors[0].code == case["expectedCode"]
