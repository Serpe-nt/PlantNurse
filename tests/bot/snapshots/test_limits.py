"""Thirty plants with maximum-length names: nothing sent is longer than Telegram allows."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiogram.methods import (
    EditMessageCaption,
    EditMessageMedia,
    EditMessageText,
    SendMessage,
    SendPhoto,
    SendRichMessage,
)

from plantnurse.bot.insights.callbacks import RichCb
from plantnurse.bot.insights.health_report import ReportParams
from plantnurse.bot.ui.text import rendered_length
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.bot_framework import NoParams
from plantnurse.domain.care_advisor import ReportPlant
from plantnurse.domain.enums import PlantStatus, ReportTrend, TaskKind, TaskOrigin
from plantnurse.domain.ids import PlantId
from plantnurse.domain.nudges import CareItem
from plantnurse.domain.services import NewOccurrence
from tests.bot.insights.conftest import ADMIN, ALL, HELPER, Harness, open_screen, say
from tests.bot.insights.scenes import report, script_report
from tests.bot.nudges.conftest import Runner
from tests.bot.snapshots.scenes import code

NAME_LENGTH = 40  # limits.PLANT_NICKNAME
LINE = "Your monthly plant report is ready — open it from Home."


def long_name(i: int) -> str:
    stem = f"{i:02d} "
    return (stem + "A&B🌿é" * 10)[:NAME_LENGTH]  # markup characters and two-unit characters


def strings(node: Any) -> list[str]:
    """Every text a rich message carries."""
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [s for v in node.values() for s in strings(v)]
    if isinstance(node, list | tuple):
        return [s for v in node for s in strings(v)]
    return []


def lengths(h: Harness) -> list[tuple[str, int, int]]:
    """(method, length, limit) for every text or caption the bot put on the wire."""
    found: list[tuple[str, int, int]] = []
    for call in h.session.calls:
        if isinstance(call, SendMessage | EditMessageText):
            found.append((type(call).__name__, rendered_length(call.text or ""), 4096))
        elif isinstance(call, SendPhoto | EditMessageCaption):
            found.append((type(call).__name__, rendered_length(call.caption or ""), 1024))
        elif isinstance(call, EditMessageMedia):
            caption = getattr(call.media, "caption", None) or ""
            found.append((type(call).__name__, rendered_length(caption), 1024))
        elif isinstance(call, SendRichMessage):
            text = "\n".join(
                strings(call.rich_message.model_dump(exclude_none=True, mode="python"))
            )
            found.append((type(call).__name__, rendered_length(text), 4096))
    return found


async def thirty_plants(h: Harness) -> list[PlantId]:
    await h.add_plants([long_name(i) for i in range(30)])
    plants = [p for p in await h.world.services.inventory.plants() if p.nickname[:2].isdigit()]
    assert len(plants) == 30 and all(len(p.nickname) == NAME_LENGTH for p in plants)
    today = h.clock.now().astimezone(ZoneInfo("Europe/Berlin")).date()
    for p in plants:
        await h.world.services.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=p.id,
                kind=TaskKind.water,
                origin=TaskOrigin.recurrence,
                due_on=today,
                earliest_on=today,
                latest_on=today,
                idempotency_key=f"limits:{p.id}",
            ),
        )
    return [p.id for p in plants]


async def run_everything(h: Harness) -> None:
    ids = await thirty_plants(h)
    built = report(h)
    many: list[ReportPlant] = []
    for pid in ids:
        many.append(
            ReportPlant(
                plant_id=pid,
                name=(await h.world.services.inventory.plant(pid)).nickname,
                trend=ReportTrend.declining,
                status_start=PlantStatus.stressed,
                status_end=PlantStatus.critical,
                declining_two_months=True,
            )
        )
    script_report(h, built.model_copy(update={"plants": tuple(many)}))
    for user in (ADMIN, HELPER):
        await say(h, user, "/home")
        await open_screen(h, user, "ir", ReportParams())
        await open_screen(h, user, code(h, "plants"), NoParams())
        await open_screen(h, user, code(h, "today"), NoParams())
        await open_screen(h, user, code(h, "rooms"), NoParams())
    if h.settings.tg_rich_messages:
        await open_screen(h, ADMIN, "ir", ReportParams())
        h.session.callback(ADMIN, h.screen(ADMIN).message_id, RichCb().pack())
        h.clock.advance(timedelta(seconds=2))
        await h.pump()
    run = Runner(h)
    items: list[CareItem] = []
    for plant_id in ids:
        occ = (await h.world.services.tasks.open_for_plant(plant_id))[0]
        plant = await h.world.services.inventory.plant(plant_id)
        items.append(
            CareItem(
                occurrence_id=occ.id,
                plant_id=plant.id,
                room_id=plant.placement.room_id if plant.placement is not None else None,
                kind=TaskKind.water,
                origin=TaskOrigin.recurrence,
                must_do=False,
                alert=False,
                care_state_revision=plant.care_state_revision,
            )
        )
    content = await run.care_content(items, report_month="2026-11", report_line=LINE)
    await run.create(content, ["alex", "anna"])
    await run.release()
    h.clock.advance(timedelta(seconds=5))
    await h.pump()


@pytest.mark.parametrize("rich", [False, True], ids=["plain", "rich"])
async def test_thirty_long_named_plants_never_overflow_a_message_or_a_caption(
    make_harness: Callable[..., Any], rich: bool
) -> None:
    h: Harness = await make_harness(subpackages=ALL, tg_rich_messages=rich)
    await run_everything(h)
    found = lengths(h)
    assert len(found) >= 20 and max(n for _, n, _ in found) > 1500  # long pages were really sent
    assert any(LINE in (c.text or "") for c in h.calls_of(SendMessage)) or rich
    too_long = [(m, n, limit) for m, n, limit in found if n > limit]
    assert not too_long, too_long
    if rich:
        assert any(m == "SendRichMessage" for m, _, _ in found)


@pytest.mark.parametrize("rich", [False, True], ids=["plain", "rich"])
async def test_the_same_thirty_plants_in_ukrainian_stay_within_the_limits_too(
    make_harness: Callable[..., Any], rich: bool
) -> None:
    from tests.bot.snapshots.test_ukrainian import members_in_ukrainian

    h: Harness = await make_harness(subpackages=ALL, tg_rich_messages=rich)
    await members_in_ukrainian(h, ADMIN, HELPER)
    await run_everything(h)
    found = lengths(h)
    assert len(found) >= 20 and max(n for _, n, _ in found) > 1500  # long pages were really sent
    too_long = [(m, n, limit) for m, n, limit in found if n > limit]
    assert not too_long, too_long
    if rich:
        assert any(m == "SendRichMessage" for m, _, _ in found)
