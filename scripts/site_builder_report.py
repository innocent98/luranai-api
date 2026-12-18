#!/usr/bin/env python3
"""Aggregate site-builder spike metrics into markdown tables.

  poetry run python scripts/site_builder_report.py <runs_dir>                    # tables from the run metrics
  poetry run python scripts/site_builder_report.py <runs_dir> --relint <briefs_dir>  # re-lint saved specs

Reads every `<runs_dir>/<label>/<brief>.metrics.json` written by site_builder_spike.py.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.site_builder.cost import percentile  # noqa: E402


def load(runs_dir: Path) -> dict[tuple[str, str], list[dict]]:
    out: dict[tuple[str, str], list[dict]] = {}
    for f in sorted(runs_dir.glob("*/*.metrics.json")):
        out[(f.parent.name, f.name.removesuffix(".metrics.json"))] = json.loads(f.read_text())
    return out


def relint(runs_dir: Path, briefs_dir: Path) -> None:
    """Re-lint every saved spec with the CURRENT linter (the metrics files hold run-time findings)."""
    from collections import Counter

    from app.site_builder.linter import lint_spec

    print("| config | brief | specs | error findings (by code) | warning findings (by code) |")
    print("|---|---|---|---|---|")
    groups: dict[tuple[str, str], list[Path]] = {}
    for f in sorted(runs_dir.glob("*/*.run[0-9].json")):
        brief = f.name.rsplit(".run", 1)[0]
        groups.setdefault((f.parent.name, brief), []).append(f)
    for (label, brief), files in groups.items():
        brief_path = briefs_dir / f"{brief}.json"
        if not brief_path.exists():
            continue
        brief_json = json.loads(brief_path.read_text())
        errs: Counter = Counter()
        warns: Counter = Counter()
        for f in files:
            for finding in lint_spec(json.loads(f.read_text()), brief_json):
                (errs if finding.severity == "error" else warns)[finding.code] += 1
        fmt = lambda c: ", ".join(f"{k} x{v}" for k, v in sorted(c.items())) or "none"  # noqa: E731
        print(f"| {label} | {brief} | {len(files)} | {fmt(errs)} | {fmt(warns)} |")


def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def row(label: str, brief: str, runs: list[dict]) -> str:
    n = len(runs)
    secs = [r["seconds"] for r in runs]
    usd = [r["usd"] or 0 for r in runs]
    return (
        f"| {label} | {brief} | {runs[0]['model']} | {n} "
        f"| {sum(r['first_pass_valid'] for r in runs)}/{n} | {sum(r['valid'] for r in runs)}/{n} "
        f"| {sum(r['repairs'] for r in runs)} "
        f"| {mean([r['input_tokens'] for r in runs]):,.0f} | {mean([r['output_tokens'] for r in runs]):,.0f} "
        f"| {mean([r['reasoning_tokens'] for r in runs]):,.0f} "
        f"| {mean(secs):.1f} | ${mean(usd):.4f} "
        f"| {mean([r['lint_errors_raw'] for r in runs]):.1f}/{mean([r['lint_warnings_raw'] for r in runs]):.1f} "
        f"| {mean([r['lint_errors_final'] for r in runs]):.1f}/{mean([r['lint_warnings_final'] for r in runs]):.1f} |"
    )


def main() -> None:
    if len(sys.argv) > 3 and sys.argv[2] == "--relint":
        relint(Path(sys.argv[1]), Path(sys.argv[3]))
        return
    data = load(Path(sys.argv[1]))
    print(
        "| config | brief | model | runs | first-pass valid | valid after repair | repairs (total) "
        "| in tok | out tok | reasoning tok | s | USD/site | lint err/warn (raw) | lint err/warn (final) |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for (label, brief), runs in data.items():
        print(row(label, brief, runs))
    print()
    by_label: dict[str, list[dict]] = {}
    for (label, brief), runs in data.items():
        if brief != "_hostile":
            by_label.setdefault(label, []).extend(runs)
    print(
        "| config | runs | valid | first-pass | mean USD/site | USD per 1,000 sites | p50 s | p95 s | max s |"
    )
    print("|---|---|---|---|---|---|---|---|---|")
    for label, runs in by_label.items():
        secs = [r["seconds"] for r in runs]
        usd = mean([r["usd"] or 0 for r in runs])
        print(
            f"| {label} | {len(runs)} | {sum(r['valid'] for r in runs)}/{len(runs)} "
            f"| {sum(r['first_pass_valid'] for r in runs)}/{len(runs)} | ${usd:.4f} | ${usd * 1000:.2f} "
            f"| {percentile(secs, 50):.1f} | {percentile(secs, 95):.1f} | {max(secs):.1f} |"
        )


if __name__ == "__main__":
    main()
