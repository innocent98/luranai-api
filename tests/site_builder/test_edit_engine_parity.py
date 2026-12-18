"""The Python edit engine against the shared corpus (`contract_corpus/ops`, 70 cases).

Each file is `{description, before, ops, expected}`. `expected` is either
`{ok: true, after, safety}` (the result deep-equals `after`, defaults included, and the safety
verdict is the pinned one) or `{ok: false, errors: [{code, opIndex, path?}]}` (the SET of
`(code, opIndex, path)` is equal; messages are not compared).
"""

import copy
import json
from pathlib import Path

import pytest

from app.site_builder.edit_engine import apply_edit_ops, evaluate_edit_safety

OPS_DIR = Path(__file__).parent / "contract_corpus" / "ops"
FILES = sorted(OPS_DIR.glob("*.json"))


def _safety_label(verdict: dict) -> str:
    return (
        verdict["verdict"]
        if verdict["verdict"] == "ok"
        else f"{verdict['verdict']}:{verdict['code']}"
    )


def test_corpus_is_present():
    assert len(FILES) >= 70


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_case(path: Path):
    case = json.loads(path.read_text())
    before = copy.deepcopy(case["before"])
    result = apply_edit_ops(case["before"], case["ops"])
    assert case["before"] == before, "the input spec must never be mutated"
    expected = case["expected"]
    assert result.ok is expected["ok"], result.errors
    if expected["ok"]:
        assert result.spec == expected["after"]
        assert (
            _safety_label(evaluate_edit_safety(case["before"], result.spec)) == expected["safety"]
        )
    else:
        got = {(e.code, e.op_index, e.path) for e in result.errors}
        want = {(e["code"], e["opIndex"], e.get("path")) for e in expected["errors"]}
        assert got == want
