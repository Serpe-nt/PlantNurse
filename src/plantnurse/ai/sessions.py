"""Chat sessions: the snapshot taken when a session starts and the request built from it (Chat rules 3 and 4).

A snapshot holds the exact text of A, R, B and S and the opening G. Every turn of the session is built from
those stored bytes, the replayed turns and the new message, and only ever appended to: request N is a prefix
of request N+1 (cache markers aside). `ChatGateway` is the one place that lays a photo into a later turn.
"""

from __future__ import annotations

import base64
import contextlib
import secrets
from dataclasses import asdict, dataclass
from typing import Any, Final
from zoneinfo import ZoneInfo

from plantnurse.ai.dossier import allow_list
from plantnurse.ai.fence import fence
from plantnurse.ai.gateway import Binding, CallContext, Gateway
from plantnurse.ai.guard_context import WEEKDAYS, Ports
from plantnurse.ai.layout import Body, Image, Parts, PromptText, Turn
from plantnurse.ai.routes import FENCE_CAPS
from plantnurse.clock import Clock
from plantnurse.domain.ai import RouteSpec
from plantnurse.domain.enums import ChatRole
from plantnurse.domain.errors import NotAvailable

NO_CAPTION: Final = "No caption."


@dataclass(frozen=True)
class PhotoTurn(Turn):
    """A later turn that carries photos (stored copies, byte for byte)."""

    images: tuple[Image, ...] = ()


@dataclass
class Snapshot:
    """Everything a live session reuses byte for byte, and the few values that move with it."""

    id: str
    a: dict[str, str]  # {"version", "text"}
    r: dict[str, str]
    b: str | None  # the dossier (plant chat only)
    s: str | None  # the fenced rolling summary
    g: str  # the opening guarded facts
    dossier_hash: str | None
    care_revision: int | None
    known_dossier_hash: (
        str | None
    )  # the latest values the model was told (the snapshot's own at first)
    known_care_revision: int | None
    last_response_id: str | None = None  # the previous response, for the cache diagnostics
    ended: bool = False  # a fallback-served turn or a deleted photo: summarise at the next chance

    @staticmethod
    def new_id() -> str:
        return secrets.token_hex(8)

    def binding(self) -> Binding:
        return Binding(
            PromptText(self.a["version"], self.a["text"]),
            PromptText(self.r["version"], self.r["text"]),
        )

    def context(self, ctx: CallContext) -> CallContext:
        return CallContext(
            plant_id=ctx.plant_id, member_id=ctx.member_id, conversation_id=ctx.conversation_id,
            session_id=self.id, previous_response_id=self.last_response_id,
        )  # fmt: skip

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_json(data: dict[str, Any]) -> Snapshot:
        return Snapshot(**data)


@dataclass(frozen=True)
class Item:
    """One message of the replay, as it goes on the wire."""

    role: ChatRole
    text: str  # the user text is already fenced; assistant and system text is stored as sent
    images: tuple[Image, ...] = ()


def user_text(text: str) -> str:
    """The member's message as it is sent: fenced and capped, or the literal for a bare photo."""
    return (
        fence("message", "user", text, FENCE_CAPS["chat_message"]) if text.strip() else NO_CAPTION
    )


def cap_text(text: str) -> str:
    """The text as stored: cut to the cap once, so a replay fences the same bytes again."""
    cap = FENCE_CAPS["chat_message"]
    return text if len(text) <= cap else text[: cap - 1] + "…"


def build_parts(snapshot: Snapshot, items: list[Item]) -> Parts:
    """The request of the session so far: the opening exchange from the snapshot, then every item after
    the first user message appended in order."""
    first, rest = items[0], items[1:]
    assert first.role is ChatRole.user
    later: list[Turn] = []
    for item in rest:
        role = item.role.value
        later.append(
            PhotoTurn(role, item.text, item.images) if item.images else Turn(role, item.text)  # type: ignore[arg-type]
        )
    return Parts(
        dossier=snapshot.b,
        summary=snapshot.s,
        images=first.images,
        input_text=first.text,
        guard=snapshot.g,
        later=tuple(later),
        allow=allow_list(snapshot.b or ""),
    )


def _image_block(image: Image) -> Body:
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": image.media_type,
            "data": base64.standard_b64encode(image.data).decode("ascii"),
        },
    }


class ChatGateway(Gateway):
    """The gateway with one addition: photos on later user turns.

    shortcut: `layout.Turn` is text only, so the photo blocks of a `PhotoTurn` are laid into the built
    body here. Remove this subclass when `Turn` gets an `images` field (see the report, Requests).
    """

    def __init__(self, base: Gateway) -> None:
        self.__dict__.update(base.__dict__)  # the same client, ledger, clock and semaphore

    def _body(
        self, spec: RouteSpec, binding: Binding, parts: Parts, ctx: CallContext, *, batch: bool
    ) -> tuple[Body, list[str], str | None]:
        body, betas, digest = super()._body(spec, binding, parts, ctx, batch=batch)
        offset = 1 + (1 if parts.guard else 0)  # the first user message, then G
        for i, turn in enumerate(parts.later):
            if isinstance(turn, PhotoTurn) and turn.images:
                content = body["messages"][offset + i]["content"]
                content[:0] = [_image_block(img) for img in turn.images]
        return body, betas, digest


async def general_guard(ports: Ports, clock: Clock) -> str:
    """G of a general conversation: the date, weekday, heating season and weather line, no plant."""
    today = clock.now().astimezone(ZoneInfo(await ports.household.time_zone())).date()
    lines = [f"Today: {today.isoformat()} ({WEEKDAYS[today.weekday()]})"]
    weather = ports.weather
    heating = "unknown"
    if weather is not None:
        with contextlib.suppress(NotAvailable):
            heating = "on" if (await weather.heating_season()).on else "off"
    lines.append(f"Heating season: {heating}")
    if weather is not None:
        with contextlib.suppress(NotAvailable):
            summary = await weather.summary(today)
            kind = "forecast" if summary.is_forecast else "measured weather"
            lines.append(
                f"Weather today ({kind}): {summary.condition.value}, "
                f"{summary.min_temperature_c:.0f} to {summary.max_temperature_c:.0f} C, "
                f"{summary.precipitation_mm:.1f} mm precipitation, "
                f"{summary.mean_daytime_cloud_cover:.0f} percent cloud"
            )
    return "\n".join(lines)
