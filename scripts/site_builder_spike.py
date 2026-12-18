#!/usr/bin/env python3
"""Luran Sites spike: generate a SiteSpec from a BusinessBrief.

  poetry run python scripts/site_builder_spike.py --brief fixtures/briefs/glow-salon.json \
      --out sites/gen-glow-salon.json [--blueprint auto] [--model gpt-6-luna] [--runs 3] \
      [--mode strict|json] [--effort low|medium|high] [--seed-note]

With --runs N the spec of each run is written next to --out as <stem>.run<k>.json and the
best run (valid, fewest lint errors/warnings, fewest repairs) is also written to --out itself.
Per-run metrics go to <stem>.metrics.json. The OpenAI key is read from the environment or the
repo `.env` and is never printed. Fixture briefs only: never feed it real customer data.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.site_builder.blueprints import BLUEPRINT_IDS  # noqa: E402
from app.site_builder.brief import BriefError, load_brief  # noqa: E402
from app.site_builder.generator import GenerationResult, generate_site  # noqa: E402
from app.site_builder.llm import OpenAIClient, default_model  # noqa: E402


def run_key(r: GenerationResult) -> tuple:
    """Sort key: valid first, then fewest lint errors, warnings, repairs, then cheapest."""
    return (
        not r.valid,
        sum(1 for f in r.lint_final if f.severity == "error"),
        sum(1 for f in r.lint_final if f.severity == "warn"),
        r.repairs,
        r.usd or 0.0,
    )


def main(argv: list[str] | None = None, client=None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--brief", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--blueprint", default="auto", choices=["auto", *BLUEPRINT_IDS])
    p.add_argument("--model", default=None, help="default: $OPENAI_LLM_MODEL or gpt-6-luna")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--mode", default="strict", choices=["strict", "json"])
    p.add_argument("--effort", default="low", choices=["none", "low", "medium", "high"])
    p.add_argument("--max-repairs", type=int, default=2)
    p.add_argument(
        "--lint-repair",
        action="store_true",
        help="also feed linter ERRORS (invented facts, hostile text) back to the model (uses the repair budget)",
    )
    p.add_argument(
        "--seed-note",
        action="store_true",
        help="tell the model which run k of N this is, so repeated runs explore different art direction",
    )
    args = p.parse_args(argv)

    try:
        brief = load_brief(args.brief)
    except BriefError as exc:
        print(exc, file=sys.stderr)
        return 2
    model = args.model or default_model()
    client = client or OpenAIClient()
    args.out.parent.mkdir(parents=True, exist_ok=True)

    results: list[GenerationResult] = []
    for k in range(1, args.runs + 1):
        note = (
            f"(Variation note: this is independent run {k} of {args.runs}; make your own distinct, "
            "deliberate art-direction choices rather than the most predictable ones.)"
            if args.seed_note
            else None
        )
        r = generate_site(
            brief,
            client=client,
            model=model,
            blueprint_id=args.blueprint,
            mode=args.mode,
            effort=args.effort,
            max_repairs=args.max_repairs,
            lint_repair=args.lint_repair,
            variation_note=note,
        )
        results.append(r)
        m = r.metrics()
        print(
            f"[{brief['business']['name']}] run {k}/{args.runs} {model} {args.mode}: "
            f"valid={r.valid} first_pass={r.first_pass_valid} repairs={r.repairs} "
            f"in={m['input_tokens']} out={m['output_tokens']} reasoning={m['reasoning_tokens']} "
            f"{m['seconds']}s ${m['usd']} lint(err/warn)={m['lint_errors_final']}/{m['lint_warnings_final']}"
            + (f" ERROR={r.error}" if r.error else "")
        )
        if r.spec is not None and args.runs > 1:
            args.out.with_name(f"{args.out.stem}.run{k}.json").write_text(
                json.dumps(r.spec, indent=2, ensure_ascii=False) + "\n"
            )

    best = min(results, key=run_key)
    if best.spec is not None:
        args.out.write_text(json.dumps(best.spec, indent=2, ensure_ascii=False) + "\n")
    metrics_path = args.out.with_name(f"{args.out.stem}.metrics.json")
    metrics_path.write_text(
        json.dumps([r.metrics() for r in results], indent=2, ensure_ascii=False) + "\n"
    )
    return 0 if best.valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
