"""A second send of any rendered image uses the stored Telegram file ID."""

from __future__ import annotations

import pytest
from aiogram.methods import EditMessageMedia, SendPhoto

from plantnurse.bot.insights.history import HistoryScreen  # noqa: F401  (registered by the package)
from plantnurse.domain.bot_framework import PagedPlantParams, PlantParams
from plantnurse.domain.enums import BestSpotOutcome
from plantnurse.domain.ids import PlantId
from tests.bot.insights.conftest import ADMIN, Harness, open_screen, prime_render, say
from tests.bot.insights.scenes import advice, script_best_spot

MONSTERA = 1


def photos(h: Harness) -> list[object]:
    out: list[object] = []
    for call in h.session.calls:
        if isinstance(call, SendPhoto):
            out.append(call.photo)
        elif isinstance(call, EditMessageMedia):
            out.append(call.media.media)
    return out


@pytest.mark.parametrize("code", ["il", "iy"], ids=["sun chart", "timeline"])
async def test_the_second_send_of_a_rendered_image_is_by_file_id(ih: Harness, code: str) -> None:
    await ih.arrange_light("monstera")
    await prime_render(ih, MONSTERA)
    script_best_spot(ih, advice(MONSTERA, BestSpotOutcome.fine, "This spot suits it."))
    params = (
        PlantParams(plant_id=PlantId(MONSTERA))
        if code == "il"
        else PagedPlantParams(plant_id=PlantId(MONSTERA))
    )
    await open_screen(ih, ADMIN, code, params)
    first = photos(ih)
    assert first and not isinstance(first[-1], str)  # uploaded the first time
    await say(ih, ADMIN, "/home")
    await open_screen(ih, ADMIN, code, params)
    later = photos(ih)
    assert len(later) > len(first) and isinstance(later[-1], str)  # then by stored file ID
