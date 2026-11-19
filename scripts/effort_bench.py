"""Cost and latency of the customer chat model at a given reasoning effort.

Runs ~10 typical English support questions and ~10 non-English questions (the language eval's cases)
through the REAL chat path, 5 runs each, and records for every model call: prompt, completion and
reasoning tokens, call latency, and whether the reply came back empty or cut off. The effort is the
process environment's `OPENAI_REASONING_EFFORT` (this script never changes any setting; run it once
per effort):

  OPENAI_REASONING_EFFORT=low    python scripts/effort_bench.py --out /tmp/bench-low
  OPENAI_REASONING_EFFORT=medium python scripts/effort_bench.py --out /tmp/bench-medium

Needs OPENAI_API_KEY / OPENAI_LLM_MODEL and a scratch DATABASE_URL (like `language_eval.py`).
Everything here is fake data. No secret is read or printed.
"""

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import language_eval as le  # noqa: E402
import offerings_eval as oe  # noqa: E402

ENGLISH = [
    "How much is the black canvas sneaker?",
    "Do you still have the beach sandals?",
    "What do you sell?",
    "Do you repair phones, and how much?",
    "What are your opening hours?",
    "Do you deliver to Abuja?",
    "Is the white canvas sneaker in stock?",
    "Can I get a discount on the leather bag?",
    "Do you sell laptops?",
    "I want to speak to a real person please.",
]
# non-English: ids from the language eval (one message per language and kind)
NON_ENGLISH = [
    "pcm-price",
    "pcm-stock",
    "yo-stock",
    "ha-catalog",
    "es-price",
    "fr-stock",
    "de-price",
    "ja-stock",
    "ar-stock",
    "tr-price",
    "zh-handoff",
    "hi-price",
]


def pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))]


def summarise(rows: list[dict]) -> dict:
    calls = [r for r in rows if r["kind"] == "call"]
    turns = [r for r in rows if r["kind"] == "turn"]
    out = {"model_calls": len(calls), "turns": len(turns)}
    if calls:
        comp = [c["completion_tokens"] for c in calls]
        reas = [c["reasoning_tokens"] for c in calls]
        vis = [c["completion_tokens"] - c["reasoning_tokens"] for c in calls]
        lat = [c["latency_s"] for c in calls]
        out.update(
            completion_tokens_median=statistics.median(comp),
            completion_tokens_p90=pct(comp, 0.9),
            completion_tokens_mean=round(statistics.mean(comp), 1),
            reasoning_tokens_median=statistics.median(reas),
            reasoning_tokens_p90=pct(reas, 0.9),
            visible_tokens_median=statistics.median(vis),
            prompt_tokens_median=statistics.median([c["prompt_tokens"] for c in calls]),
            prompt_tokens_mean=round(statistics.mean([c["prompt_tokens"] for c in calls]), 1),
            call_latency_median_s=round(statistics.median(lat), 2),
            call_latency_p90_s=round(pct(lat, 0.9), 2),
            empty_or_truncated=sum(1 for c in calls if c["empty"] or c["finish"] == "length"),
        )
    if turns:
        lat = [t["latency_s"] for t in turns]
        out.update(
            turn_latency_median_s=round(statistics.median(lat), 2),
            turn_latency_p90_s=round(pct(lat, 0.9), 2),
            turns_with_api_error_reply=sum(1 for t in turns if t["error_reply"]),
        )
    return out


async def main_async(args) -> int:
    import openai

    import app.main  # noqa: F401
    from app.core.config import settings
    from app.db.session import SessionLocal

    try:
        from loguru import logger

        logger.remove()
        logger.add(sys.stderr, level="ERROR", serialize=False)
    except ImportError:
        pass

    rows: list[dict] = []
    real_client = openai.AsyncOpenAI

    class Recording:
        """Wraps the client the chat builds: times each completion and keeps its usage."""

        def __init__(self, *a, **kw):
            self._c = real_client(*a, **kw)
            self.chat = self
            self.completions = self

        def __getattr__(self, name):  # embeddings etc.: the real client
            return getattr(self._c, name)

        async def create(self, **kw):
            start = time.perf_counter()
            resp = await self._c.chat.completions.create(**kw)
            lat = time.perf_counter() - start
            u = resp.usage
            details = getattr(u, "completion_tokens_details", None)
            text = resp.choices[0].message.content or ""
            rows.append(
                {
                    "kind": "call",
                    "prompt_tokens": u.prompt_tokens,
                    "completion_tokens": u.completion_tokens,
                    "reasoning_tokens": getattr(details, "reasoning_tokens", 0) or 0,
                    "latency_s": lat,
                    "finish": resp.choices[0].finish_reason,
                    "empty": not text.strip(),
                }
            )
            return resp

    openai.AsyncOpenAI = Recording  # the chat reads `openai.AsyncOpenAI` at call time
    db = SessionLocal()
    tenants = {"small": oe._seed(db, "Fixture Three", False, small=True)}
    cases = [(f"en-{i}", m) for i, m in enumerate(ENGLISH, 1)]
    by_id = {c.id: c for c in le.CASES}
    cases += [(cid, by_id[cid].message) for cid in NON_ENGLISH]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    groups: dict[str, list[dict]] = {"english": [], "non_english": []}
    try:
        for cid, message in cases:
            group = "english" if cid.startswith("en-") else "non_english"
            for run in range(args.repeat):
                before = len(rows)
                case = oe.Case(cid, "bench", [message], [], mode="small")
                start = time.perf_counter()
                res = await oe.run_case(case, db, tenants, None, None)
                lat = time.perf_counter() - start
                mine = rows[before:]
                turn = {
                    "kind": "turn",
                    "latency_s": lat,
                    "error_reply": any(oe.model_call_failed(t) for t in res.turns),
                }
                groups[group] += mine + [turn]
                print(
                    f"{cid:12s} run {run + 1}/{args.repeat} calls={len(mine)} {lat:.1f}s",
                    flush=True,
                )
    finally:
        oe._cleanup_tenants(db, tenants)
    result = {
        "effort": settings.OPENAI_REASONING_EFFORT,
        "model": settings.OPENAI_LLM_MODEL,
        "english": summarise(groups["english"]),
        "non_english": summarise(groups["non_english"]),
        "all": summarise(groups["english"] + groups["non_english"]),
    }
    (out / "bench.json").write_text(json.dumps(result, indent=2))
    (out / "raw.json").write_text(json.dumps(groups, indent=1))
    print(json.dumps(result, indent=2))
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--repeat", type=int, default=5)
    args = ap.parse_args()
    sys.exit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
