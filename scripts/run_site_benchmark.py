#!/usr/bin/env python
"""Generate the frozen 20-brief benchmark with the real model and score the deterministic gates.

    OPENAI_API_KEY=... poetry run python scripts/run_site_benchmark.py --out docs/site-builder/benchmark-runs/<run-id>

For each brief: scrub, generate (production code path: strict structured outputs, repair, claim
grounding hard gate), then check the rubric's automatic fails and the facts file (`app.site_builder.
benchmark.evaluate`). It writes `<id>.site.json` (the spec, when one was produced), `<id>.result.json`
(metrics + evaluation), `summary.json` and `summary.md`. It does NOT score design quality: render
the `*.site.json` files and score them with two raters per `docs/rubric.md`.

Costs real tokens (about $0.003 per site on gpt-6-luna). The API key is read from the environment
and never printed or written.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from app.site_builder import generator as gen  # noqa: E402
from app.site_builder.benchmark import evaluate  # noqa: E402
from app.site_builder.brief import check_brief, normalise_with_notices  # noqa: E402
from app.site_builder.cost import percentile  # noqa: E402
from app.site_builder.llm import TASK_GENERATE, choose, get_client  # noqa: E402

BENCH = ROOT / "tests" / "site_builder" / "benchmark"
# The frozen briefs use picsum.photos placeholder photos; production allows images only from our own
# Cloudinary account and the illustration host.
settings.SITE_BUILDER_IMAGE_HOSTS = "picsum.photos"


def run_one(brief_id: str, blueprint_mode: str) -> dict:
    facts = json.loads((BENCH / f"{brief_id}.facts.json").read_text())
    raw = json.loads((BENCH / f"{brief_id}.json").read_text())
    faults = check_brief(raw)
    if faults:
        return {"brief": brief_id, "error": f"brief invalid: {faults[0]}"}
    brief, notices = normalise_with_notices(raw)
    choice = choose(TASK_GENERATE)
    outcome = gen.generate_site(
        brief,
        client=get_client(choice.provider),
        blueprint_id=facts["blueprint"] if blueprint_mode == "facts" else "auto",
    )
    result = {
        "brief": brief_id,
        "expected_blueprint": facts["blueprint"],
        "tags": facts["tags"],
        "notices": notices,
        "metrics": outcome.metrics(),
        "code": outcome.code,
        "message": outcome.message,
        "findings": [f"{f.code}: {f.path}: {f.message}" for f in outcome.findings],
    }
    if outcome.spec is not None:
        ev = evaluate(outcome.spec, facts, brief)
        result["evaluation"] = {
            "auto_fails": ev.auto_fails,
            "required_missing": ev.required_missing,
            "warnings": ev.warnings,
            "stats": ev.stats,
            "clean": ev.clean,
        }
    return {"result": result, "spec": outcome.spec}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default="", help="comma-separated brief ids")
    ap.add_argument("--blueprint", choices=["auto", "facts"], default="auto")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    ids = sorted(p.name[: -len(".facts.json")] for p in BENCH.glob("*.facts.json"))
    if args.only:
        wanted = set(args.only.split(","))
        ids = [i for i in ids if i in wanted]

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        runs = list(pool.map(lambda i: run_one(i, args.blueprint), ids))

    rows = []
    for brief_id, run in zip(ids, runs, strict=True):
        if "error" in run:
            rows.append(run)
            continue
        (out / f"{brief_id}.result.json").write_text(
            json.dumps(run["result"], indent=2, ensure_ascii=False)
        )
        if run["spec"] is not None:
            (out / f"{brief_id}.site.json").write_text(
                json.dumps(run["spec"], indent=2, ensure_ascii=False)
            )
        rows.append(run["result"])

    ok = [r for r in rows if "metrics" in r]
    clean = [r for r in ok if r.get("evaluation", {}).get("clean")]
    seconds = [r["metrics"]["seconds"] for r in ok]
    summary = {
        "briefs": len(rows),
        "generated": sum(1 for r in ok if r["metrics"]["ok"]),
        "refused_by_gate": sum(1 for r in ok if not r["metrics"]["ok"]),
        "clean_on_deterministic_gates": len(clean),
        "first_pass_valid": sum(1 for r in ok if r["metrics"]["first_pass_valid"]),
        "total_usd": round(sum(r["metrics"]["usd"] for r in ok), 4),
        "mean_usd": round(sum(r["metrics"]["usd"] for r in ok) / max(len(ok), 1), 5),
        "p50_seconds": round(percentile(seconds, 50), 1) if seconds else None,
        "p95_seconds": round(percentile(seconds, 95), 1) if seconds else None,
        "model": ok[0]["metrics"]["model"] if ok else None,
        "blueprint_mode": args.blueprint,
    }
    (out / "summary.json").write_text(
        json.dumps({"summary": summary, "briefs": rows}, indent=2, ensure_ascii=False)
    )
    lines = [
        f"# Benchmark run `{out.name}`",
        "",
        f"Model `{summary['model']}`, blueprint selection `{args.blueprint}`. "
        f"{summary['generated']}/{summary['briefs']} generated, {summary['clean_on_deterministic_gates']} clean on the "
        f"deterministic gates; ${summary['total_usd']} total (${summary['mean_usd']} per site); "
        f"p50 {summary['p50_seconds']} s, p95 {summary['p95_seconds']} s.",
        "",
        "| brief | blueprint | result | repairs | auto-fails | missing | $ | s |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if "metrics" not in r:
            lines.append(f"| {r['brief']} | | ERROR {r.get('error')} | | | | | |")
            continue
        m, ev = r["metrics"], r.get("evaluation") or {}
        result = "ok" if m["ok"] else f"refused: {m['code']}"
        lines.append(
            f"| {r['brief']} | {m['blueprint']}{'' if m['blueprint'] == r['expected_blueprint'] else ' (!)'} | {result} | "
            f"{m['repairs']} | {len(ev.get('auto_fails', []))} | {len(ev.get('required_missing', []))} | "
            f"{m['usd']:.4f} | {m['seconds']} |"
        )
    (out / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
