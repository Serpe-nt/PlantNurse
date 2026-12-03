"""Cost of a call in integer micro-dollars (ai-routes.md 4).

Per attempt: the five token kinds times their price (USD per million tokens, which is micro-dollars per
token), summed over the attempts of one call, a Batch call at half price on every kind, rounded half
up once per call. An attempt on an unknown model costs nothing and flags the call.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal

from plantnurse.domain.ai import PRICES, AttemptUsage, ModelPrice

BATCH_FACTOR = Decimal("0.5")


def attempt_cost(attempt: AttemptUsage, price: ModelPrice) -> Decimal:
    return (
        attempt.input_tokens * price.input
        + attempt.output_tokens * price.output
        + attempt.cache_write_5m_tokens * price.cache_write_5m
        + attempt.cache_write_1h_tokens * price.cache_write_1h
        + attempt.cache_read_tokens * price.cache_read
    )


def call_cost(
    attempts: Sequence[AttemptUsage],
    *,
    batch: bool = False,
    prices: Mapping[str, ModelPrice] = PRICES,
) -> tuple[int, bool]:
    """(cost_micros, cost_unknown) for one call."""
    total = Decimal(0)
    unknown = False
    for attempt in attempts:
        price = prices.get(attempt.model)
        if price is None:
            unknown = True
            continue
        total += attempt_cost(attempt, price)
    if batch:
        total *= BATCH_FACTOR
    return int(total.quantize(Decimal(1), rounding=ROUND_HALF_UP)), unknown
