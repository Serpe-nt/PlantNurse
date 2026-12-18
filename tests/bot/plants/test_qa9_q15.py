"""QA9 Q15: "Yesterday" from a skipped wall time lands on the clock change, a name of invisible characters
is no name, and a photo's unanswered delete confirmation is not asked again on a fresh open."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from plantnurse.bot.plants.common import typed_name, when_to_time
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.clock import local_to_utc
from plantnurse.domain.bot_framework import PagedPlantParams
from plantnurse.domain.enums import PhotoSource
from plantnurse.domain.ids import PlantId
from tests.bot.plants.conftest import ADMIN, Harness, press
from tests.fakes.telegram import _jpeg

ZONE = "Europe/Berlin"


def test_yesterday_from_a_time_the_clock_change_skipped_lands_on_the_change() -> None:
    zone = ZoneInfo(ZONE)
    now = datetime(2026, 3, 30, 2, 30, tzinfo=zone).astimezone(
        UTC
    )  # Monday; Sunday 02:30 never existed
    got = when_to_time("yesterday", now, ZONE)
    assert got == local_to_utc(date(2026, 3, 29), time(2, 30), zone)
    assert got == datetime(2026, 3, 29, 1, 0, tzinfo=UTC)  # 03:00 CEST, the change itself


def test_yesterday_on_an_ordinary_day_is_the_same_wall_time() -> None:
    zone = ZoneInfo(ZONE)
    now = datetime(2026, 3, 30, 20, 0, tzinfo=zone).astimezone(UTC)
    assert when_to_time("yesterday", now, ZONE) == datetime(
        2026, 3, 29, 20, 0, tzinfo=zone
    ).astimezone(UTC)


def test_yesterday_after_the_autumn_change_keeps_the_wall_time() -> None:
    zone = ZoneInfo(ZONE)
    now = datetime(2026, 10, 26, 9, 15, tzinfo=zone).astimezone(
        UTC
    )  # Sunday 25th was 25 hours long
    assert when_to_time("yesterday", now, ZONE) == datetime(
        2026, 10, 25, 9, 15, tzinfo=zone
    ).astimezone(UTC)


@pytest.mark.parametrize("text", ["​​​", "​ ‍", "  ", "‮", None, ""])
def test_a_name_with_nothing_visible_is_empty(text: str | None) -> None:
    assert typed_name(text) == ""


def test_a_name_keeps_its_visible_characters() -> None:
    assert typed_name("​ Fern ‍") == "Fern"


async def test_a_fresh_open_of_the_photo_list_does_not_ask_the_delete_question_again(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await h.world.services.photos.add(
        await h.world.admin(),
        plant,
        _jpeg(gps=False),
        source=PhotoSource.timeline,
        operation_id="test-q15",
    )
    h.session.text(ADMIN, "/start")
    await h.pump()
    photos = pack_screen("pp", PagedPlantParams(plant_id=plant))
    await press(h, ADMIN, photos)
    await h.tap_and_pump(ADMIN, "Delete photo")
    assert "Delete this photo" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Back")  # backs out without answering
    await press(h, ADMIN, photos)  # a fresh open
    assert "Delete this photo" not in h.screen(ADMIN).text
    assert any("Delete photo" in b.text for b in h.buttons(ADMIN))
    assert len(await h.world.services.photos.attachments(plant, limit=5)) == 1
