"""Token usage and USD cost metering for one or more model calls.

Pricing is per 1M tokens (input, output). Reasoning tokens are billed as output tokens and are
already included in the API's `completion_tokens`, so cost = input * p_in + completion * p_out.
Cached-input discounts are ignored (a conservative, slightly high estimate).

Sources:
  * gpt-6-luna: `app/core/config.py` comment on OPENAI_LLM_MODEL ($0.10/1M in, $0.50/1M out).
  * gpt-4.1-mini, gpt-4o-mini: OpenAI public list prices as known at the time of the spike. They
    are NOT stated anywhere in this repo, so treat them as assumptions to re-check.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# model -> (USD per 1M input tokens, USD per 1M output tokens)
PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-6-luna": (0.10, 0.50),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4o-mini": (0.15, 0.60),
}


def price_for(model: str) -> tuple[float, float] | None:
    """Exact match first, then the longest known prefix (dated snapshots like gpt-4.1-mini-2025-04-14)."""
    if model in PRICING_PER_1M:
        return PRICING_PER_1M[model]
    for known in sorted(PRICING_PER_1M, key=len, reverse=True):
        if model.startswith(known):
            return PRICING_PER_1M[known]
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

    @property
    def visible_output_tokens(self) -> int:
        return max(self.output_tokens - self.reasoning_tokens, 0)


def cost_usd(model: str, usage: Usage) -> float | None:
    """USD for `usage` at `model`'s price, or None if the model has no known price."""
    price = price_for(model)
    if price is None:
        return None
    p_in, p_out = price
    return usage.input_tokens * p_in / 1_000_000 + usage.output_tokens * p_out / 1_000_000


@dataclass
class CostMeter:
    """Accumulates usage across the attempts (first pass + repairs) of one generation."""

    model: str
    usage: Usage = field(default_factory=Usage)
    calls: int = 0

    def record(self, usage: Usage) -> None:
        self.usage.add(usage)
        self.calls += 1

    @property
    def usd(self) -> float | None:
        return cost_usd(self.model, self.usage)


def percentile(values: list[float], pct: float) -> float:
    """Linear-interpolated percentile (pct in 0..100). Empty input returns 0.0."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * pct / 100
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)
