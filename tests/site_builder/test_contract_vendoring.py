"""The vendored contract is exactly what `scripts/sync_site_contract.py` wrote (no hand edits)."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _script():
    spec = importlib.util.spec_from_file_location(
        "sync_site_contract", ROOT / "scripts" / "sync_site_contract.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_vendored_file_matches_its_recorded_hash():
    assert _script().verify() == []


def test_the_source_is_recorded():
    source = json.loads((ROOT / "app/site_builder/contract/SOURCE.json").read_text())
    assert source["repository"] == "innocent98/luran-sites" and len(source["commit"]) == 40
    assert source["tag"] in (None, "contract-v1")  # None until the renderer team tags the contract


def test_the_schema_the_generator_reads_is_the_vendored_one():
    from app.site_builder.contract import site_spec_schema

    schema = site_spec_schema()
    assert schema["properties"]["schema_version"]["const"] == 1
    assert schema["additionalProperties"] is False
