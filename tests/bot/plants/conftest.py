"""Fixtures of the plants tests: the harness with the plants sub-package and the AI world bridged.

The AI fakes keep their own plants and attachments (ai-routes.md section 13); the bot creates plants and
photos through the services fakes. The bridge copies a plant or photo into the AI world just before an
AI call, so a test scripts the route and asserts on what the bot did.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest

from plantnurse.bot.plants.common import FlowStore
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.actor import Actor, member_actor
from plantnurse.domain.ai import DiagnosisRequest
from plantnurse.domain.bot_framework import ScreenParams
from plantnurse.domain.enums import Role, SecondOpinionReason
from plantnurse.domain.ids import AttachmentId, MemberId, PlantId
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.fakes.ai_routes import AttachmentRec, PlantRec

__all__ = [
    "ADMIN",
    "HELPER",
    "Harness",
    "assert_clean",
    "bridge_ai",
    "flow_state",
    "go",
    "helper_actor",
    "open_screen",
    "plants_harness",
    "press",
    "say",
]


def bridge_ai(h: Harness) -> None:
    """Copy plants and photos into the AI fakes' world before each AI call."""
    world = h.ai.world
    inventory = h.world.services.inventory
    photos = h.world.services.photos
    intel = h.ai.intelligence

    async def sync_attachment(attachment_id: AttachmentId) -> None:
        att = await photos.attachment(attachment_id)
        world.attachments[attachment_id] = AttachmentRec(
            att.plant_id, att.view_type, att.attached_at
        )

    async def sync_plant(plant_id: PlantId) -> None:
        plant = await inventory.plant(plant_id)
        world.plants[plant_id] = PlantRec(
            plant.nickname, plant.species_key, None, plant.status, plant.revision
        )

    identify, diagnose, second = intel.identify, intel.diagnose, intel.second_opinion

    async def bridged_identify(
        ids: tuple[AttachmentId, ...], actor: Actor, caption: str | None = None
    ) -> Any:
        for attachment_id in ids:
            await sync_attachment(attachment_id)
        return await identify(ids, actor, caption)

    async def bridged_diagnose(request: DiagnosisRequest, actor: Actor) -> Any:
        await sync_plant(request.plant_id)
        for attachment_id in request.attachment_ids:
            await sync_attachment(attachment_id)
        return await diagnose(request, actor)

    async def bridged_second(plant_id: PlantId, reason: SecondOpinionReason, actor: Actor) -> Any:
        await sync_plant(plant_id)
        return await second(plant_id, reason, actor)

    intel.identify = bridged_identify  # type: ignore[method-assign,assignment]
    intel.diagnose = bridged_diagnose  # type: ignore[method-assign]
    intel.second_opinion = bridged_second  # type: ignore[method-assign]


@pytest.fixture
async def plants_harness(make_harness: Callable[..., Any]) -> Harness:
    h: Harness = await make_harness(subpackages=["plants"])
    bridge_ai(h)
    return h


async def go(h: Harness, user: int = ADMIN) -> None:
    """Let the bot settle past the callback throttle."""
    h.clock.advance(timedelta(seconds=2))
    await h.pump()


async def press(h: Harness, user: int, data: str) -> None:
    """Tap raw callback data on the member's newest bot message."""
    h.session.callback(user, h.screen(user).message_id, data)
    await go(h, user)


async def open_screen(h: Harness, user: int, name: str, params: ScreenParams, code: str) -> None:
    """Open a screen as a button on the live screen would (the cgo form)."""
    _ = name
    await press(h, user, pack_screen(code, params))


async def say(h: Harness, user: int, text: str) -> None:
    h.session.text(user, text)
    await go(h, user)


async def flow_state(h: Harness) -> str | None:
    """The raw flow state of the admin's chat (None when no flow is under way)."""
    return await FlowStore(h.app.container).state(ADMIN)


async def assert_clean(h: Harness, user: int = ADMIN) -> None:
    """No flow state is left, and the member has exactly one live screen (one message with buttons)."""
    assert await FlowStore(h.app.container).state(user) is None
    live = [m for m in h.session.messages(user) if m.from_bot and m.rows]
    assert len(live) == 1, [m.text for m in live]


def helper_actor(h: Harness) -> Actor:
    return member_actor(MemberId(h.ids["anna"]), Role.helper)
