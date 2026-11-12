from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from uuid import UUID

from app.services import explore_ranking_weights as w
from app.services.explore_ranking import jitter, ranking_variant_for

_REPO_ROOT = Path(__file__).resolve().parents[3]

_SCRIPT = """
import json
from datetime import date
from uuid import UUID
from app.services.explore_ranking import jitter, ranking_variant_for
ids = [UUID(int=i * 7919 + 13) for i in range(20)]
print(json.dumps({
    "variants": [ranking_variant_for(i) for i in ids],
    "jitter": [jitter(i, ids[0], date(2026, 11, 12)) for i in ids],
}))
"""


def _run(seed: str) -> dict:
    env = {**os.environ, "PYTHONHASHSEED": seed}
    out = subprocess.run(
        [sys.executable, "-c", _SCRIPT],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
        cwd=_REPO_ROOT,
    )
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_variant_and_jitter_are_stable_across_processes():
    assert _run("1") == _run("2")


def test_holdout_share_is_about_ten_percent():
    holdout = sum(
        ranking_variant_for(UUID(int=i * 104729 + 7)) == w.VARIANT_HOLDOUT for i in range(10_000)
    )
    assert 800 <= holdout <= 1200


def test_jitter_in_range_and_changes_with_the_day_not_the_call():
    day = date(2026, 11, 12)
    pairs = [(UUID(int=i + 1), UUID(int=10_000 + i)) for i in range(200)]
    changed = 0
    for c, t in pairs:
        j = jitter(c, t, day)
        assert j == jitter(c, t, day)
        assert -w.JITTER_AMPLITUDE <= j < w.JITTER_AMPLITUDE
        if jitter(c, t, day + timedelta(days=1)) != j:
            changed += 1
    assert changed > len(pairs) * 0.9
