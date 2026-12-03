"""Text, callback and paging units (bot-framework.md sections 5 and 9)."""

from __future__ import annotations

import pytest

from plantnurse.bot.ui.callbacks import (
    BackCallback,
    UnavailableCallback,
    pack_screen,
    unpack_screen_params,
)
from plantnurse.bot.ui.paging import PER_PAGE, page_row, paginate
from plantnurse.bot.ui.text import CAPTION_LIMIT, MESSAGE_LIMIT, esc, rendered_length
from plantnurse.domain.bot_framework import (
    NoParams,
    PlantParams,
    PlantsFilter,
    PlantsListParams,
    RoomParams,
)
from plantnurse.domain.ids import PlantId, RoomId

BIG = 2**63 - 1


def test_rendered_length_counts_utf16_after_parsing() -> None:
    assert rendered_length("&amp;") == 1
    assert rendered_length("<b>x</b>") == 1
    assert rendered_length('<a href="https://example.com">hi</a>') == 2
    assert rendered_length("\U0001f33f") == 2
    assert rendered_length("\U0001f33f" * 2048) == MESSAGE_LIMIT
    assert rendered_length("x" * CAPTION_LIMIT) == CAPTION_LIMIT


def test_esc_escapes_markup_and_quotes() -> None:
    assert esc('<b>x</b> & "y"') == "&lt;b&gt;x&lt;/b&gt; &amp; &quot;y&quot;"
    assert rendered_length(esc("<b>x</b>")) == len("<b>x</b>")


@pytest.mark.parametrize(
    "code, params",
    [
        ("ch", NoParams()),
        ("cc", PlantParams(plant_id=PlantId(BIG))),
        ("cp", PlantsListParams(scope=PlantsFilter.room, room_id=RoomId(BIG), page=999)),
        ("cm", RoomParams(room_id=RoomId(BIG))),
    ],
)
def test_screen_callbacks_fit_64_bytes_with_the_largest_ids_and_round_trip(
    code: str, params: object
) -> None:
    assert isinstance(params, (NoParams, PlantParams, PlantsListParams, RoomParams))
    data = pack_screen(code, params)
    assert len(data.encode()) <= 64
    parts = data.split(":")
    assert parts[:2] == ["cgo", code]
    assert unpack_screen_params(type(params), parts[2:]) == params


def test_defaults_are_left_out_of_the_packed_form() -> None:
    assert pack_screen("cp", PlantsListParams()) == "cgo:cp"
    assert pack_screen("cp", PlantsListParams(page=2)) == "cgo:cp:all::2"


@pytest.mark.parametrize("raw", [["x"], ["1", "2"], ["nope", "", "0"]])
def test_malformed_payloads_are_refused(raw: list[str]) -> None:
    with pytest.raises(ValueError):
        unpack_screen_params(PlantParams, raw)


def test_core_forms_fit_and_carry_no_position() -> None:
    assert BackCallback().pack() == "cbk"
    assert len(UnavailableCallback(key="k" * 16).pack().encode()) <= 64
    assert set(PlantsListParams.model_fields) == {"scope", "room_id", "page"}


@pytest.mark.parametrize("total, pages", [(0, 1), (1, 1), (8, 1), (9, 2), (30, 4)])
def test_paging_counts(total: int, pages: int) -> None:
    page = paginate(list(range(total)), 0)
    assert (page.pages, page.total, len(page.items)) == (pages, total, min(total, PER_PAGE))
    last = paginate(list(range(total)), 99)
    assert last.page == pages - 1


def test_page_row_has_previous_indicator_next() -> None:
    items = list(range(30))
    assert page_row(paginate(items, 0), lambda n: f"p{n}")[0].label == "1/4"
    middle = page_row(paginate(items, 1), lambda n: f"p{n}")
    assert [b.label for b in middle] == ["← Previous", "2/4", "Next →"]
    assert [b.callback_data for b in middle] == ["p0", "cnp", "p2"]
    assert page_row(paginate(items[:8], 0), lambda n: f"p{n}") == ()
