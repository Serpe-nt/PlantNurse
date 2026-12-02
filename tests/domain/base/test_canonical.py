"""Canonical JSON and content hash."""

from __future__ import annotations

import json
import random
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from enum import IntEnum, StrEnum
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel, ConfigDict

from plantnurse.domain.canonical import canonical_json, content_hash


class Color(StrEnum):
    red = "red"


class Level(IntEnum):
    one = 1


class Dto(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str
    when: datetime
    tags: tuple[str, ...]


def test_sorted_keys_no_whitespace_utf8() -> None:
    assert canonical_json({"b": [1, {"z": 1, "a": None}], "a": "é"}) == (
        '{"a":"é","b":[1,{"a":null,"z":1}]}'.encode()
    )


def test_hash_ignores_key_order_at_every_depth_and_notices_a_change() -> None:
    one = {"a": {"x": 1, "y": [1, 2]}, "b": 2}
    two = {"b": 2, "a": {"y": [1, 2], "x": 1}}
    assert content_hash(one) == content_hash(two)
    assert content_hash(one) != content_hash({**one, "b": 3})
    assert content_hash({"a": [1, 2]}) != content_hash({"a": [2, 1]})
    assert len(content_hash(one)) == 64


def test_negative_zero_is_zero() -> None:
    assert content_hash({"x": -0.0}) == content_hash({"x": 0.0})
    assert canonical_json(-0.0) == b"0.0"


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), Decimal("NaN")])
def test_non_finite_numbers_are_refused(bad: Any) -> None:
    with pytest.raises(ValueError, match="NaN and infinity"):
        canonical_json({"x": bad})


def test_naive_datetimes_are_refused() -> None:
    with pytest.raises(ValueError, match="naive"):
        content_hash(datetime(2026, 12, 2, 12, 0))  # noqa: DTZ001 - the point of the test


def test_same_instant_in_two_zones_hashes_equally() -> None:
    utc = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    oslo = utc.astimezone(timezone(timedelta(hours=1)))
    assert oslo.hour == 13
    assert content_hash({"t": utc}) == content_hash({"t": oslo})
    assert canonical_json(utc) == b'"2026-12-02T12:00:00Z"'
    assert canonical_json(utc.replace(microsecond=5)) == b'"2026-12-02T12:00:00.000005Z"'


def test_scalar_forms() -> None:
    assert canonical_json(date(2026, 12, 2)) == b'"2026-12-02"'
    assert canonical_json(time(9, 5)) == b'"09:05:00"'
    assert canonical_json(Decimal("0.040")) == b'"0.040"'
    assert canonical_json((1, [2])) == b"[1,[2]]"
    assert canonical_json({Color.red: Level.one, 2: True}) == b'{"2":true,"red":1}'
    assert canonical_json(1.5) == b"1.5"
    assert canonical_json(1e22) == b"1e+22"
    assert canonical_json(None) == b"null"


def test_pydantic_models_go_through_their_json_dump() -> None:
    dto = Dto(name="x", when=datetime(2026, 12, 2, 12, tzinfo=UTC), tags=("a", "b"))
    assert json.loads(canonical_json(dto)) == {
        "name": "x",
        "tags": ["a", "b"],
        "when": "2026-12-02T12:00:00Z",
    }
    assert content_hash(dto) == content_hash(dto.model_dump(mode="json"))


class Inner(BaseModel):
    d: date
    amount: Decimal


class Outer(BaseModel):
    color: Color
    inner: Inner
    when: datetime


def test_model_datetimes_are_utc_and_naive_ones_refused() -> None:
    utc = datetime(2026, 12, 2, 12, tzinfo=UTC)
    oslo = utc.astimezone(timezone(timedelta(hours=1)))

    def mk(t: datetime) -> Dto:
        return Dto(name="x", when=t, tags=())

    assert content_hash(mk(utc)) == content_hash(mk(oslo))
    assert b'"when":"2026-12-02T12:00:00Z"' in canonical_json(mk(oslo))
    with pytest.raises(ValueError, match="naive"):
        canonical_json(mk(datetime(2026, 12, 2, 12)))  # noqa: DTZ001 - the point of the test


def test_model_matches_equivalent_plain_dict() -> None:
    when = datetime(2026, 12, 2, 12, tzinfo=UTC)
    model = Outer(
        color=Color.red, inner=Inner(d=date(2026, 12, 2), amount=Decimal("0.5")), when=when
    )
    plain = {
        "color": "red",
        "inner": {"d": date(2026, 12, 2), "amount": Decimal("0.5")},
        "when": when,
    }
    assert canonical_json(model) == canonical_json(plain)


@pytest.mark.parametrize("bad", [b"bytes", {1, 2}, object()])
def test_unsupported_types_are_refused(bad: Any) -> None:
    with pytest.raises(TypeError):
        canonical_json(bad)


def test_colliding_keys_are_refused() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        canonical_json({1: "a", "1": "b"})
    with pytest.raises(TypeError):
        canonical_json({(1, 2): "a"})


def shuffled(value: Any, rng: random.Random) -> Any:
    if isinstance(value, dict):
        items = list(value.items())
        rng.shuffle(items)
        return {k: shuffled(v, rng) for k, v in items}
    if isinstance(value, list):
        return [shuffled(v, rng) for v in value]
    return value


json_values = st.recursive(
    st.none()
    | st.booleans()
    | st.integers(min_value=-(2**53), max_value=2**53)
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=6), children, max_size=5)
    ),
    max_leaves=25,
)


@given(value=json_values, seed=st.integers())
def test_canonical_json_is_stable_under_key_permutation(value: Any, seed: int) -> None:
    permuted = shuffled(value, random.Random(seed))
    assert canonical_json(permuted) == canonical_json(value)
    assert content_hash(permuted) == content_hash(value)


@given(value=json_values)
def test_canonical_json_parses_back_to_the_same_value(value: Any) -> None:
    again = json.loads(canonical_json(value))
    assert canonical_json(again) == canonical_json(value)
