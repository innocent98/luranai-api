"""The stored-address check for the staging smoke (scripts/check_smoke_client_ip.py): the pure verdict."""

import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "check_smoke_client_ip.py"
_spec = importlib.util.spec_from_file_location("check_smoke_client_ip", _PATH)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

CALLER, EDGE = "a" * 64, "b" * 64
FORBIDDEN = {EDGE: "an address of this stack"}


def test_every_entry_carrying_the_callers_hash_passes():
    ok, msg = mod.verdict([CALLER] * 9, CALLER, FORBIDDEN)
    assert ok and "all 9" in msg


def test_the_edges_address_is_a_failure_even_though_it_would_rate_limit_fine():
    ok, msg = mod.verdict([EDGE] * 9, CALLER, FORBIDDEN)
    assert not ok and "EDGE" in msg


def test_a_mix_or_any_other_address_fails():
    ok, msg = mod.verdict([CALLER, "c" * 64], CALLER, FORBIDDEN)
    assert not ok and "1 of 2" in msg


def test_a_missing_hash_fails_and_no_entries_is_not_a_pass():
    assert not mod.verdict([None], CALLER, FORBIDDEN)[0]
    ok, msg = mod.verdict([], CALLER, FORBIDDEN)
    assert not ok and "no smoke entries" in msg


def test_the_message_never_contains_an_address():
    _, msg = mod.verdict([EDGE], CALLER, FORBIDDEN)
    assert "." not in msg.replace("...", "").replace("host.", "")  # no dotted quad in the text
