"""Acceptance 12: hand-computed costs."""

from __future__ import annotations

from plantnurse.ai.pricing import call_cost
from plantnurse.domain.ai import AttemptUsage

S, OP = "claude-sonnet-5-5", "claude-opus-5-5"


def use(model: str, **tokens: int) -> AttemptUsage:
    base = {
        "input_tokens": 1000,
        "cache_write_5m_tokens": 2000,
        "cache_write_1h_tokens": 3000,
        "cache_read_tokens": 4000,
        "output_tokens": 500,
    }
    return AttemptUsage(model=model, **{**base, **tokens})


def test_sonnet_example() -> None:
    assert call_cost([use(S)]) == (24_400, False)  # $0.024400


def test_opus_example() -> None:
    assert call_cost([use(OP)]) == (48_800, False)


def test_batch_halves_every_kind() -> None:
    assert call_cost([use(S)], batch=True) == (12_200, False)


def test_two_attempts_are_summed_at_each_attempts_price() -> None:
    assert call_cost([use(S), use(OP)]) == (73_200, False)


def test_unknown_model_costs_nothing_and_flags_the_call() -> None:
    assert call_cost([use("claude-unknown-9")]) == (0, True)
    assert call_cost([use(S), use("claude-unknown-9")]) == (24_400, True)


def test_rounding_is_half_up_once_per_call() -> None:
    # 1 cache-read token of claude-sonnet-5-5 is 0.10 micro-dollars: five of them are 0.5 -> 1
    five = AttemptUsage(model=S, cache_read_tokens=5)
    assert call_cost([five]) == (1, False)
    assert call_cost([AttemptUsage(model=S, cache_read_tokens=4)]) == (0, False)
    assert call_cost([five, five]) == (1, False)  # 1.0 summed, not 1 + 1


def test_fallback_target_prices() -> None:
    cost, unknown = call_cost([use("claude-sonnet-5")])
    assert (cost, unknown) == (2000 + 5000 + 12000 + 800 + 5000, False)  # cache read 0.20
