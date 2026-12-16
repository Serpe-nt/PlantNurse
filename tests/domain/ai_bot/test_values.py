"""Prices, route-spec shape, Button rules and the callback-size functions."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any

import pytest
from aiogram.filters.callback_data import CallbackData
from pydantic import Field, ValidationError

from plantnurse.domain import ai
from plantnurse.domain import bot_framework as bf
from plantnurse.domain.enums import CachePolicy, Effort, PhotoSize, Route
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import PlantId

LIMIT = 64
MAX_INT = 2**53 - 1


# --- prices (ai-routes.md section 4.5: hand-checked examples) ----------------------------------------


def _cost(model: str, usage: ai.AttemptUsage, batch: bool = False) -> Decimal:
    p = ai.PRICES[model]
    total = (
        usage.input_tokens * p.input
        + usage.output_tokens * p.output
        + usage.cache_write_5m_tokens * p.cache_write_5m
        + usage.cache_write_1h_tokens * p.cache_write_1h
        + usage.cache_read_tokens * p.cache_read
    )
    return total / 2 if batch else total


def _micros(*parts: Decimal) -> int:
    return int(sum(parts, Decimal(0)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


USAGE = ai.AttemptUsage(
    model="m",
    input_tokens=1000,
    cache_write_5m_tokens=2000,
    cache_write_1h_tokens=3000,
    cache_read_tokens=4000,
    output_tokens=500,
)


def test_price_table_reproduces_the_contract_examples() -> None:
    sonnet, opus = "claude-sonnet-5-5", "claude-opus-5-5"
    assert _micros(_cost(sonnet, USAGE)) == 24_400
    assert _micros(_cost(opus, USAGE)) == 48_800
    assert _micros(_cost(sonnet, USAGE, batch=True)) == 12_200
    assert _micros(_cost(sonnet, USAGE), _cost(opus, USAGE)) == 73_200


def test_price_table_lists_the_six_models_and_is_read_only() -> None:
    assert set(ai.PRICES) == {
        "claude-sonnet-5-5",
        "claude-opus-5-5",
        "claude-sonnet-5",
        "claude-opus-5",
        "claude-opus-4-8",
        "claude-haiku-5-5",  # translate (i18n.md)
    }
    assert ai.PRICES["claude-opus-4-8"].cache_write_1h == Decimal("10.00")
    with pytest.raises(TypeError):
        ai.PRICES["x"] = ai.PRICES["claude-opus-5"]  # type: ignore[index]
    with pytest.raises(ValidationError):
        ai.PRICES["claude-opus-5"].input = Decimal(1)  # type: ignore[misc]


def test_route_spec_is_frozen_and_round_trips() -> None:
    spec = ai.RouteSpec(
        route=Route.chat,
        model="claude-sonnet-5-5",
        effort=Effort.low,
        output="text",
        streamed=True,
        max_tokens=16_000,
        timeout_s=180.0,
        cache_policy=next(iter(CachePolicy)),
        image_cap=PhotoSize.px1568,
        prompt_name="chat",
        output_models=(),
    )
    assert ai.RouteSpec.model_validate_json(spec.model_dump_json()) == spec
    with pytest.raises(ValidationError):
        spec.max_tokens = 1  # type: ignore[misc]


# --- Button (bot-framework.md section 3 rules 2 and 4) -------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {},  # no action
        {"callback_data": "a", "url": "https://x.org"},  # two actions
        {"intent": bf.ButtonIntent.unavailable, "key": "k"},  # no reason
        {"intent": bf.ButtonIntent.unavailable, "key": "k", "reason": "r", "url": "https://x.org"},
        {"callback_data": "a", "key": "k"},  # key on a live button
    ],
)
def test_button_refuses_wrong_action_fields(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValidationFailed) as err:
        bf.Button(label="x", **kwargs)
    assert (err.value.field, err.value.reason) == ("button", "action_fields")


def test_button_callback_size_is_checked_in_bytes() -> None:
    bf.Button(label="x", callback_data="a" * LIMIT)
    with pytest.raises(ValidationFailed) as err:
        bf.Button(label="x", callback_data="a" * (LIMIT + 1))
    assert err.value.reason == "callback_too_long"
    with pytest.raises(ValidationFailed):
        bf.Button(label="x", callback_data="é" * 33)  # 66 bytes in 33 characters
    with pytest.raises(ValidationFailed):
        bf.Button(label="", callback_data="a")
    with pytest.raises(ValidationFailed):
        bf.Button(label="x", intent=bf.ButtonIntent.unavailable, key="Bad", reason="r")


def test_photo_ref_needs_exactly_one_source() -> None:
    bf.PhotoRef(file_id="f")
    bf.PhotoRef(data=b"x")
    for kwargs in ({}, {"file_id": "f", "data": b"x"}):
        with pytest.raises(ValidationFailed):
            bf.PhotoRef(**kwargs)


# --- max_callback_bytes / max_screen_callback_bytes (section 5 rule 2) ------------------------------------


class _Ids(CallbackData, prefix="pab"):
    plant_id: int
    page: int
    rev: int


class _Exact64(CallbackData, prefix="pab"):
    plant_id: int
    page: int
    rev: int
    text: str = Field(max_length=9)


class _Over(CallbackData, prefix="pab"):
    plant_id: int
    page: int
    rev: int
    text: str = Field(max_length=10)


class _Mixed(CallbackData, prefix="pxy"):
    flag: bool
    scope: bf.PlantsFilter
    room_id: int | None = None
    plant_id: PlantId | None = None


def test_worst_case_sizes_equal_hand_computed_numbers() -> None:
    assert bf.max_callback_bytes(_Ids) == 3 + 3 * 17 == 54
    assert bf.max_callback_bytes(_Exact64) == 64
    assert bf.max_callback_bytes(_Over) == 65
    assert (
        bf.max_callback_bytes(_Mixed) == 3 + (1 + 1) + (1 + 9) + 17 + 17
    )  # bool, "attention", 2 ids
    assert bf.max_screen_callback_bytes("ch", bf.NoParams) == len("cgo:ch") == 6
    assert bf.max_screen_callback_bytes("cc", bf.PlantParams) == 4 + 2 + 17
    assert bf.max_screen_callback_bytes("cp", bf.PlantsListParams) == 4 + 2 + 10 + 17 + 17


def test_worst_case_values_pack_to_exactly_the_computed_size() -> None:
    packed = _Exact64(plant_id=MAX_INT, page=MAX_INT, rev=MAX_INT, text="x" * 9).pack()
    assert len(packed.encode()) == bf.max_callback_bytes(_Exact64) == LIMIT
    mixed = _Mixed(
        flag=True, scope=bf.PlantsFilter.attention, room_id=MAX_INT, plant_id=PlantId(MAX_INT)
    ).pack()
    assert len(mixed.encode()) == bf.max_callback_bytes(_Mixed)


def test_every_standard_screen_fits_in_a_button() -> None:
    codes: dict[str, type[bf.ScreenParams]] = {
        "ch": bf.NoParams,
        "ct": bf.NoParams,
        "cp": bf.PlantsListParams,
        "cc": bf.PlantParams,
        "cr": bf.NoParams,
        "cm": bf.RoomParams,
        "pq": bf.IntakeQuestionParams,
        "pk": bf.CheckSoilParams,
        "pw": bf.SoilWalkParams,
        "pt": bf.TriageParams,
        "pp": bf.PagedPlantParams,
        "na": bf.OccurrenceParams,
        "iy": bf.PagedPlantParams,
    }
    for code, params in codes.items():
        assert bf.max_screen_callback_bytes(code, params) <= LIMIT, code


def test_unsized_fields_are_refused_with_the_field_name() -> None:
    class NoMax(CallbackData, prefix="pab"):
        text: str

    class BadInt(CallbackData, prefix="pab"):
        index: int

    class Floaty(CallbackData, prefix="pab"):
        plant_id: float

    for factory, field in ((NoMax, "text"), (BadInt, "index"), (Floaty, "plant_id")):
        with pytest.raises(ValidationFailed) as err:
            bf.max_callback_bytes(factory)
        assert err.value.field == field

    class FloatParams(bf.ScreenParams):
        ratio: float

    with pytest.raises(ValidationFailed) as err:
        bf.max_screen_callback_bytes("pz", FloatParams)
    assert err.value.field == "ratio"


# --- reviewer fixes ---------------------------------------------------------------------------------------


def test_button_key_with_trailing_newline_is_refused() -> None:
    with pytest.raises(ValidationFailed):
        bf.Button(label="x", intent=bf.ButtonIntent.unavailable, key="k\n", reason="r")


def test_optional_annotated_str_is_sized_by_its_max_length() -> None:
    class Opt(CallbackData, prefix="pab"):
        text: Annotated[str, Field(max_length=9)] | None = None

    assert bf.max_callback_bytes(Opt) == 3 + 1 + 9


def test_screen_ref_dump_keeps_subclass_params() -> None:
    ref = bf.ScreenRef(name="cc", params=bf.PlantParams(plant_id=PlantId(7)))
    assert '"plant_id":7' in ref.model_dump_json()
    assert ref.model_dump()["params"] == {"plant_id": 7}
