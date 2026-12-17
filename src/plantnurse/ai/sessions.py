"""Chat sessions: the snapshot taken when a session starts and the request built from it (Chat rules 3 and 4).

A snapshot holds the exact text of A, R, B and S and the opening G. Every turn of the session is built from
those stored bytes, the replayed turns and the new message, and only ever appended to: request N is a prefix
of request N+1 (cache markers aside). A photo of a later turn travels on `layout.Turn.images`.
"""

from __future__ import annotations

import contextlib
import secrets
from dataclasses import asdict, dataclass, field
from typing import Any, Final
from zoneinfo import ZoneInfo

from plantnurse.ai.dossier import allow_list
from plantnurse.ai.fence import fence
from plantnurse.ai.gateway import Binding, CallContext
from plantnurse.ai.guard_context import WEEKDAYS, Ports
from plantnurse.ai.layout import Image, Parts, PromptText, Turn
from plantnurse.ai.routes import FENCE_CAPS
from plantnurse.clock import Clock
from plantnurse.domain.enums import ChatRole, Language
from plantnurse.domain.errors import NotAvailable

NO_CAPTION: Final = "No caption."
# What the model is told about the reply language (English: it goes to the model, i18n.md 3 rule 8).
REPLY_IN: Final = {Language.en: "Reply in English.", Language.uk: "Reply in Ukrainian."}


def opening_language_line(lang: Language) -> str | None:
    """The line the opening G gets: only for a Ukrainian asker, so an English asker's request is unchanged."""
    return REPLY_IN[lang] if lang is Language.uk else None


def language_note(lang: Language, snapshot_lang: str) -> str | None:
    """The system note for a member whose language differs from the session's snapshot (else None)."""
    if lang.value == snapshot_lang:
        return None
    return f"Update: the member's language changed. {REPLY_IN[lang]}"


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
    lang: str = "en"  # the asker's language the model was last told about (a Language value)
    # dossier text by hash: what the model was last told, and the latest seen (the base of the next change note)
    dossier_texts: dict[str, str] = field(default_factory=dict)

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
        data = asdict(self)
        if self.lang == "en":  # an English session's stored state is what it always was
            del data["lang"]
        if not self.dossier_texts:
            del data["dossier_texts"]
        return data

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
            Turn(role, item.text, item.images)  # type: ignore[arg-type]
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
