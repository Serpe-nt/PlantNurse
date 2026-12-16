"""The emoji vocabulary, shared phrases and date formats (bot-framework.md section 9.5).

Marks are never the only signal: every mark sits beside a word (a status word, a verdict, a task name).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Final
from zoneinfo import ZoneInfo

from plantnurse.bot.ui.copy import (
    EN,
    action_word,
    estimate_word,
    light_word,
    no_room_word,
    status_word,
    task_word,
    waiting_for,
)
from plantnurse.domain.enums import DecisionAction, LightBand, PlantStatus, TaskKind

STATUS_MARK: Final[Mapping[PlantStatus, str]] = {
    PlantStatus.healthy: "🟢",
    PlantStatus.stressed: "🟡",
    PlantStatus.critical: "🔴",
}
STATUS_WORD: Final[Mapping[PlantStatus, str]] = {
    s: status_word(EN, s) for s in PlantStatus
}  # English
NEW_MARK: Final = "🌱"
CALIBRATING_MARK: Final = "🧭"
ARCHIVED_MARK: Final = "📦"

LIGHT_MARK: Final[Mapping[LightBand, str]] = {
    LightBand.too_dark: "🌑",
    LightBand.low: "🌥️",
    LightBand.good: "🌤️",
    LightBand.very_bright: "☀️",
}
LIGHT_WORD: Final[Mapping[LightBand, str]] = {b: light_word(EN, b) for b in LightBand}  # English
SCORCH_MARK: Final = "🔥"

TASK_MARK: Final[Mapping[TaskKind, str]] = {
    TaskKind.water: "💧",
    TaskKind.check: "👆",
    TaskKind.refill: "🫗",
    TaskKind.reservoir_check: "🪣",
    TaskKind.water_change: "🚰",
    TaskKind.flush: "🚿",
    TaskKind.rotate: "🔄",
    TaskKind.clean_leaves: "🧽",
    TaskKind.feed: "🥄",
    TaskKind.mist: "💨",
    TaskKind.humidity_care: "🫧",
    TaskKind.pest_check: "🔍",
    TaskKind.repot_check: "🪴",
    TaskKind.follow_up: "📌",
    TaskKind.rescue_checkpoint: "🛟",
    TaskKind.pest_treatment: "🐛",
    TaskKind.pest_inspection: "🔎",
    TaskKind.isolate: "🚧",
    TaskKind.set_traps: "🪤",
    TaskKind.photo_request: "📷",
    TaskKind.intake_question: "❓",
    TaskKind.risk_fix: "🛠️",
    TaskKind.seasonal_advice: "🍂",
}
ACTION_MARK: Final[
    Mapping[DecisionAction, str]
] = {  # the mark follows the advice, not always the drop
    DecisionAction.water: TASK_MARK[TaskKind.water],
    DecisionAction.check_first: TASK_MARK[TaskKind.check],
    DecisionAction.skip: "⏸",
    DecisionAction.alert: "⚠️",
}
TASK_WORD: Final[Mapping[TaskKind, str]] = {k: task_word(EN, k) for k in TaskKind}  # English
WAITING_FOR: Final[Mapping[TaskKind, str]] = {
    k: waiting_for(EN, k) for k in TaskKind
}  # English: "has been waiting for ..." (a noun phrase per kind)
ACTION_WORD: Final[Mapping[DecisionAction, str]] = {
    a: action_word(EN, a) for a in DecisionAction
}  # English

LOCK_MARK: Final = "🔒"
MORE_MARK: Final = "📋"  # a plant's items behind its More button
SUGGESTION_MARK: Final = "💡"
ESTIMATE_WORD: Final = estimate_word(EN)  # English; other languages: estimate_word(lang)
NO_ROOM_WORD: Final = no_room_word(EN)


def labelled_estimate(text: str) -> str:
    """The text with "(estimate)" after it, unless it already says it is one.

    Legacy, English only, kept for the sub-packages not yet moved to catalogs. It reads the text, which
    i18n.md rule 3.6 forbids: new code passes what it knows to plantnurse.i18n.labelled_estimate(lang, text).
    """
    return text if ESTIMATE_WORD in text.lower() else f"{text} ({ESTIMATE_WORD})"


def fmt_date(d: date) -> str:
    """'Tue 1 Dec'."""
    return f"{d:%a} {d.day} {d:%b}"


def fmt_time(at: datetime, tz: str) -> str:
    """'07:55' in the household time zone."""
    return at.astimezone(ZoneInfo(tz)).strftime("%H:%M")
