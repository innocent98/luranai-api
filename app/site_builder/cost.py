"""Token usage and USD cost of model calls.

Prices come from configuration (`SITE_BUILDER_PRICING_JSON`, USD per 1M tokens as `[input, output]`)
on top of a small built-in table for the models Luran runs today. A model without a price costs
`None`, never 0: the job is flagged `cost_unknown` so the platform cost view cannot under-report
silently. Reasoning tokens are billed as output and are already inside `completion_tokens`;
cached-input discounts are ignored (a slightly high, conservative estimate).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache

from loguru import logger

from app.core.config import settings

# model -> (USD per 1M input tokens, USD per 1M output tokens). Sources: `app/core/config.py`
# comment on OPENAI_LLM_MODEL for gpt-6-luna; the others are OpenAI list prices at the time of
# the spike and MUST be re-checked (override them with SITE_BUILDER_PRICING_JSON).
BUILT_IN_PRICING: dict[str, tuple[float, float]] = {
    "gpt-6-luna": (0.10, 0.50),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4o-mini": (0.15, 0.60),
    # Claude (Anthropic). Provided by the product owner for the Site Builder model comparison;
    # re-check against the Anthropic price list and override with SITE_BUILDER_PRICING_JSON.
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-sonnet-5-6": (2.00, 10.00),  # released 2026-12-21; cache write $2.50, cache read $0.10
    "claude-opus-5-5": (4.00, 20.00),
}


@lru_cache(maxsize=4)
def _configured(raw: str) -> dict[str, tuple[float, float]]:
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
        return {str(k): (float(v[0]), float(v[1])) for k, v in data.items()}
    except (ValueError, TypeError, IndexError, AttributeError):
        logger.error("SITE_BUILDER_PRICING_JSON is not valid; ignoring it")
        return {}


def price_for(model: str) -> tuple[float, float] | None:
    """Configured price, else built-in; exact match first, then the longest known prefix."""
    table = {**BUILT_IN_PRICING, **_configured(settings.SITE_BUILDER_PRICING_JSON)}
    if model in table:
        return table[model]
    for known in sorted(table, key=len, reverse=True):
        if model.startswith(known):
            return table[known]
    return None


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0  # includes reasoning tokens (as the API reports completion_tokens)
    reasoning_tokens: int = 0

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.reasoning_tokens += other.reasoning_tokens


def cost_usd(model: str, usage: Usage) -> float | None:
    price = price_for(model)
    if price is None:
        return None
    p_in, p_out = price
    return usage.input_tokens * p_in / 1_000_000 + usage.output_tokens * p_out / 1_000_000


@dataclass
class CostMeter:
    """Accumulates usage over the attempts (first pass + repairs) of one job, per model."""

    usage: Usage = field(default_factory=Usage)
    usd: float = 0.0
    unknown_models: set[str] = field(default_factory=set)
    calls: int = 0
    estimated_calls: int = 0  # calls that failed without a usage report (a timeout): see below

    def record(self, model: str, usage: Usage) -> None:
        self.usage.add(usage)
        self.calls += 1
        cost = cost_usd(model, usage)
        if cost is None:
            self.unknown_models.add(model)
        else:
            self.usd += cost

    def record_estimate(self, model: str, input_tokens: int, max_output_tokens: int) -> None:
        """A call that timed out may still have been generated and billed in full, and the provider
        reports no usage for it. Record the worst case (the prompt we sent, the whole output budget)
        so the job's cost, the failed-job cap and the cost report do not treat it as free."""
        usage = Usage(input_tokens=input_tokens, output_tokens=max_output_tokens)
        self.usage.add(usage)
        self.estimated_calls += 1
        cost = cost_usd(model, usage)
        if cost is None:
            self.unknown_models.add(model)
        else:
            self.usd += cost

    @property
    def cost_unknown(self) -> bool:
        return bool(self.unknown_models)


def percentile(values: list[float], pct: float) -> float:
    """Linear-interpolated percentile (pct in 0..100); empty input is 0.0."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * pct / 100
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)
