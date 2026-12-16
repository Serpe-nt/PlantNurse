"""A second send of any rendered image uses the stored Telegram file ID."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import EditMessageMedia, SendPhoto

from plantnurse.bot.insights.history import HistoryScreen  # noqa: F401  (registered by the package)
from plantnurse.bot.insights.images import art_ref
from plantnurse.bot.ui.photo import StoredPhotoRef
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.bot_framework import PagedPlantParams, PlantParams
from plantnurse.domain.enums import BestSpotOutcome
from plantnurse.domain.ids import PlantId
from plantnurse.domain.render import Render
from tests.bot.insights.conftest import ADMIN, ALL, Harness, open_screen, prime_render, say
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


async def test_a_rejected_stored_file_id_is_forgotten_and_the_picture_uploaded_again(
    ih: Harness,
) -> None:
    await ih.arrange_light("monstera")
    await prime_render(ih, MONSTERA)
    script_best_spot(ih, advice(MONSTERA, BestSpotOutcome.fine, "This spot suits it."))
    params = PlantParams(plant_id=PlantId(MONSTERA))
    forgotten: list[str] = []
    render = ih.app.container.get(Render)
    forget = render.forget_file_id

    async def spy(key: str) -> None:
        forgotten.append(key)
        await forget(key)

    render.forget_file_id = spy  # type: ignore[method-assign]
    await open_screen(ih, ADMIN, "il", params)  # uploaded and remembered
    await say(ih, ADMIN, "/home")
    ih.session.script_error(
        EditMessageMedia,  # the open screen is a photo: the next one is an edit in place
        TelegramBadRequest(
            method=SendPhoto(chat_id=ADMIN, photo="x"),
            message="Bad Request: wrong file identifier/HTTP URL specified",
        ),
        times=1,
    )
    await open_screen(ih, ADMIN, "il", params)
    sent = photos(ih)
    assert not isinstance(sent[-1], str)  # the rejected ID was not kept: the file went up again
    assert len(forgotten) == 1 and ih.screen(ADMIN).photo


async def test_an_art_picture_with_a_stored_id_can_forget_it_and_reload_the_file(
    make_harness: Callable[..., Any],
) -> None:
    h: Harness = await make_harness(subpackages=ALL, meta_api_key="test-key-not-real")
    art: Any = h.app.container.get(ArtLibrary)
    admin = art.arrange.actor("admin")
    await art.generate_missing(admin)
    about = next(p for p in await art.pending() if p.asset.key == "ui:tour.about")
    await art.approve(admin, about.asset.asset_id)
    deps: Any = SimpleNamespace(art=art)
    image = await art.get("ui:tour.about")
    assert image is not None
    direct = art_ref(deps, image)  # no stored ID yet: the file goes up directly
    assert not isinstance(direct, StoredPhotoRef) and direct.data and direct.remember
    await art.set_file_id(image.asset_id, "FID")
    stored = art_ref(deps, await art.get("ui:tour.about"))
    assert isinstance(stored, StoredPhotoRef) and stored.file_id == "FID"
    assert stored.forget is not None and stored.reload is not None
    await stored.forget()
    assert (await art.get("ui:tour.about")).telegram_file_id is None
    again = stored.reload()
    assert again.data and again.remember is not None
    await again.remember("NEW")  # bound to that asset
    assert (await art.get("ui:tour.about")).telegram_file_id == "NEW"
