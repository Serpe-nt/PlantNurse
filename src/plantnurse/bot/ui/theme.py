"""The emoji vocabulary, shared phrases and date formats (bot-framework.md section 9.5).

Marks are never the only signal: every mark sits beside a word (a status word, a verdict, a task name).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Final
from zoneinfo import ZoneInfo

from plantnurse.domain.enums import DecisionAction, LightBand, PlantStatus, TaskKind

STATUS_MARK: Final[Mapping[PlantStatus, str]] = {
    PlantStatus.healthy: "🟢",
    PlantStatus.stressed: "🟡",
    PlantStatus.critical: "🔴",
}
STATUS_WORD: Final[Mapping[PlantStatus, str]] = {
    PlantStatus.healthy: "healthy",
    PlantStatus.stressed: "stressed",
    PlantStatus.critical: "critical",
}
NEW_MARK: Final = "🌱"
CALIBRATING_MARK: Final = "🧭"
ARCHIVED_MARK: Final = "📦"

LIGHT_MARK: Final[Mapping[LightBand, str]] = {
    LightBand.too_dark: "🌑",
    LightBand.low: "🌥️",
    LightBand.good: "🌤️",
    LightBand.very_bright: "☀️",
}
LIGHT_WORD: Final[Mapping[LightBand, str]] = {
    LightBand.too_dark: "too dark",
    LightBand.low: "low",
    LightBand.good: "good",
    LightBand.very_bright: "very bright",
}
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
TASK_WORD: Final[Mapping[TaskKind, str]] = {
    TaskKind.water: "Water",
    TaskKind.check: "Check the soil",
    TaskKind.refill: "Refill",
    TaskKind.reservoir_check: "Check the reservoir",
    TaskKind.water_change: "Change the water",
    TaskKind.flush: "Flush the pot",
    TaskKind.rotate: "Rotate",
    TaskKind.clean_leaves: "Clean the leaves",
    TaskKind.feed: "Feed",
    TaskKind.mist: "Mist",
    TaskKind.humidity_care: "Raise the humidity",
    TaskKind.pest_check: "Check for pests",
    TaskKind.repot_check: "Check the roots",
    TaskKind.follow_up: "Follow up",
    TaskKind.rescue_checkpoint: "Rescue check-in",
    TaskKind.pest_treatment: "Treat pests",
    TaskKind.pest_inspection: "Inspect for pests",
    TaskKind.isolate: "Keep apart",
    TaskKind.set_traps: "Set traps",
    TaskKind.photo_request: "Send a photo",
    TaskKind.intake_question: "Answer a question",
    TaskKind.risk_fix: "Fix a risk",
    TaskKind.seasonal_advice: "Seasonal tip",
}
ACTION_WORD: Final[Mapping[DecisionAction, str]] = {
    DecisionAction.water: "Water",
    DecisionAction.check_first: "Check the soil first",
    DecisionAction.skip: "No watering needed",
    DecisionAction.alert: "Needs a look",
}

LOCK_MARK: Final = "🔒"
SUGGESTION_MARK: Final = "💡"
ESTIMATE_WORD: Final = "estimate"
NO_ROOM_WORD: Final = "No room yet"


def fmt_date(d: date) -> str:
    """'Tue 1 Dec'."""
    return f"{d:%a} {d.day} {d:%b}"


def fmt_time(at: datetime, tz: str) -> str:
    """'07:55' in the household time zone."""
    return at.astimezone(ZoneInfo(tz)).strftime("%H:%M")
