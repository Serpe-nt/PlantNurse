"""The shared words of the bot in both languages (i18n.md section 3.1): lines, labels, task and status words.

One catalog for bot/ui; the other core sub-packages keep their own. A key is a stable dotted name.
"""

from __future__ import annotations

from typing import Final

from plantnurse.domain.enums import (
    ChoreCadence,
    DecisionAction,
    GrowingMedium,
    Language,
    LightBand,
    PlantStatus,
    TaskKind,
)
from plantnurse.i18n import Catalog, Entry

_EN: dict[str, Entry] = {
    # lines the bot says about itself
    "line.group_notice": "I only work in private chats. Please message me directly.",
    "line.stranger_refusal": "Sorry, I look after one household's plants. Ask the household admin for an invite link.",
    "line.error": "Something went wrong. Nothing was recorded twice; please try again.",
    "line.permission": "Only the household admin can do that.",
    "line.gone": "That item no longer exists.",
    "line.question_done": "That question was already answered.",
    "line.stale_button": "That button is out of date.",
    "line.unavailable": "That is not available yet.",
    "line.flow_hint": "Use the buttons, or tap Cancel.",
    "line.photo_pointer": "To add a plant from this photo, tap Add plant.",
    "line.screen_stub": "Menu moved below.",
    "line.screen_stub_unsure": "Menu may have moved below. If you do not see it, send /start.",
    "line.working": "Working on it…",
    # navigation chrome and common buttons
    "nav.back": "← Back",
    "nav.home": "🏠 Home",
    "nav.today": "📅 Today",
    "nav.add_plant": "🌱 Add plant",
    "nav.cancel": "✖ Cancel",
    "nav.previous": "← Previous",
    "nav.next": "Next →",
    "nav.open_app": "📱 Open app",
    "nav.open_in_app": "📱 Open in app",
    "nav.done": "✅ Done",
    "menu.button": "Open app",
    # words
    "word.estimate": "estimate",
    "word.no_room": "No room yet",
    "word.care": "Care",
    "word.nothing_planned": "Nothing planned",
    "word.on": "on",
    "word.off": "off",
    "word.none": "none",
    "word.unknown_member": "Someone",
    "word.removed_plant": "Removed plant",
    # status, light, action
    "status.healthy": "healthy",
    "status.stressed": "stressed",
    "status.critical": "critical",
    "light.too_dark": "too dark",
    "light.low": "low",
    "light.good": "good",
    "light.very_bright": "very bright",
    "action.water": "Water",
    "action.check_first": "Check the soil first",
    "action.check_first_bark": "Check the bark first",
    "action.check_first_reservoir": "Check the reservoir first",
    "action.skip": "No watering needed",
    "action.alert": "Needs a look",
    # tasks: the name of the task, and what a plant "has been waiting for"
    "task.water": "Water",
    "task.check": "Check the soil",
    "task.check_bark": "Check the bark",
    "task.refill": "Refill",
    "task.reservoir_check": "Check the reservoir",
    "task.water_change": "Change the water",
    "task.flush": "Flush the pot",
    "task.rotate": "Rotate",
    "task.clean_leaves": "Clean the leaves",
    "task.feed": "Feed",
    "task.mist": "Mist",
    "task.humidity_care": "Raise the humidity",
    "task.pest_check": "Check for pests",
    "task.repot_check": "Check the roots",
    "task.follow_up": "Follow up",
    "task.rescue_checkpoint": "Rescue check-in",
    "task.pest_treatment": "Treat pests",
    "task.pest_inspection": "Inspect for pests",
    "task.isolate": "Keep apart",
    "task.set_traps": "Set traps",
    "task.photo_request": "Send a photo",
    "task.intake_question": "Answer a question",
    "task.risk_fix": "Fix a risk",
    "task.seasonal_advice": "Seasonal tip",
    "waiting.water": "watering",
    "waiting.check": "a soil check",
    "waiting.refill": "a refill",
    "waiting.reservoir_check": "a reservoir check",
    "waiting.water_change": "a water change",
    "waiting.flush": "a flush",
    "waiting.rotate": "a quarter turn",
    "waiting.clean_leaves": "leaf cleaning",
    "waiting.feed": "feeding",
    "waiting.mist": "misting",
    "waiting.humidity_care": "humidity care",
    "waiting.pest_check": "a pest check",
    "waiting.repot_check": "a root check",
    "waiting.follow_up": "a follow-up",
    "waiting.rescue_checkpoint": "a rescue check-in",
    "waiting.pest_treatment": "pest treatment",
    "waiting.pest_inspection": "a pest inspection",
    "waiting.isolate": "keeping it apart",
    "waiting.set_traps": "setting traps",
    "waiting.photo_request": "a photo",
    "waiting.intake_question": "an answer",
    "waiting.risk_fix": "a fix",
    "waiting.seasonal_advice": "a seasonal tip",
    # a changed chore in a sentence: "rotate stopped"
    **{f"chore.{k.value}": k.value.replace("_", " ") for k in TaskKind},
    "cadence.normal": "back to normal",
    "cadence.half": "half as often",
    "cadence.stopped": "stopped",
    "chores.line": "🔧 Chores changed: {parts}",
    "chores.part": "{chore} {cadence}",
    "chores.joiner": ", ",
    # bot commands (Bot API setMyCommands descriptions, 3 to 256 characters)
    "cmd.start": "Open the menu",
    "cmd.home": "Home",
    "cmd.today": "What is due today",
    "cmd.add": "Add a plant",
    "cmd.help": "Help",
}

_UK_TASK = {
    "water": ("Полити", "полив", "полити"),
    "check": ("Перевірити ґрунт", "перевірку ґрунту", "перевірити ґрунт"),
    "refill": ("Долити воду", "доливання води", "долити воду"),
    "reservoir_check": ("Перевірити резервуар", "перевірку резервуара", "перевірити резервуар"),
    "water_change": ("Замінити воду", "заміну води", "замінити воду"),
    "flush": ("Промити ґрунт", "промивання ґрунту", "промити ґрунт"),
    "rotate": ("Повернути", "поворот на чверть оберту", "повернути"),
    "clean_leaves": ("Протерти листя", "протирання листя", "протерти листя"),
    "feed": ("Підживити", "підживлення", "підживити"),
    "mist": ("Обприскати", "обприскування", "обприскати"),
    "humidity_care": ("Підвищити вологість", "підвищення вологості", "підвищити вологість"),
    "pest_check": ("Оглянути на шкідників", "огляд на шкідників", "оглянути на шкідників"),
    "repot_check": ("Перевірити коріння", "перевірку коріння", "перевірити коріння"),
    "follow_up": ("Повторна перевірка", "повторну перевірку", "повторна перевірка"),
    "rescue_checkpoint": (
        "Перевірка після порятунку",
        "перевірку після порятунку",
        "перевірка після порятунку",
    ),
    "pest_treatment": ("Обробка від шкідників", "обробку від шкідників", "обробка від шкідників"),
    "pest_inspection": ("Огляд на шкідників", "огляд на шкідників", "огляд на шкідників"),
    "isolate": ("Ізолювати", "ізоляцію", "ізолювати"),
    "set_traps": ("Поставити пастки", "встановлення пасток", "поставити пастки"),
    "photo_request": ("Надіслати фото", "фото", "надіслати фото"),
    "intake_question": ("Відповісти на запитання", "відповідь", "відповісти на запитання"),
    "risk_fix": ("Усунути ризик", "виправлення", "усунути ризик"),
    "seasonal_advice": ("Сезонна порада", "сезонну пораду", "сезонна порада"),
}

_UK: dict[str, Entry] = {
    "line.group_notice": "Я працюю лише в особистих чатах. Напишіть мені напряму.",
    "line.stranger_refusal": "Вибачте, я доглядаю за рослинами однієї родини. Попросіть в адміністратора запрошення.",
    "line.error": "Щось пішло не так. Нічого не записано двічі; спробуйте ще раз.",
    "line.permission": "Це може зробити лише адміністратор.",
    "line.gone": "Цього вже немає.",
    "line.question_done": "На це запитання вже відповіли.",
    "line.stale_button": "Ця кнопка застаріла.",
    "line.unavailable": "Поки що це недоступно.",
    "line.flow_hint": "Скористайтеся кнопками або натисніть «Скасувати».",
    "line.photo_pointer": "Щоб додати рослину з цього фото, натисніть «Додати рослину».",
    "line.screen_stub": "Меню нижче.",
    "line.screen_stub_unsure": "Меню, можливо, нижче. Якщо його немає, надішліть /start.",
    "line.working": "Працюю…",
    "nav.back": "← Назад",
    "nav.home": "🏠 Головна",
    "nav.today": "📅 Сьогодні",
    "nav.add_plant": "🌱 Додати рослину",
    "nav.cancel": "✖ Скасувати",
    "nav.previous": "← Попередня",
    "nav.next": "Далі →",
    "nav.open_app": "📱 Відкрити застосунок",
    "nav.open_in_app": "📱 Відкрити в застосунку",
    "nav.done": "✅ Готово",
    "menu.button": "Відкрити застосунок",
    "word.estimate": "орієнтовно",
    "word.no_room": "Кімнати ще немає",
    "word.care": "Догляд",
    "word.nothing_planned": "Нічого не заплановано",
    "word.on": "увімкнено",
    "word.off": "вимкнено",
    "word.none": "немає",
    "word.unknown_member": "Хтось",
    "word.removed_plant": "Видалена рослина",
    "status.healthy": "здорова",
    "status.stressed": "у стресі",
    "status.critical": "у критичному стані",
    "light.too_dark": "занадто темно",
    "light.low": "слабке",
    "light.good": "добре",
    "light.very_bright": "дуже яскраве",
    "action.water": "Полити",
    "action.check_first": "Спершу перевірити ґрунт",
    "action.check_first_bark": "Спершу перевірити кору",
    "action.check_first_reservoir": "Спершу перевірити резервуар",
    "action.skip": "Поливати не треба",
    "action.alert": "Потрібен огляд",
    "task.check_bark": "Перевірити кору",
    **{f"task.{k}": v[0] for k, v in _UK_TASK.items()},
    **{f"waiting.{k}": v[1] for k, v in _UK_TASK.items()},
    **{f"chore.{k}": v[2] for k, v in _UK_TASK.items()},
    "cadence.normal": "як зазвичай",
    "cadence.half": "удвічі рідше",
    "cadence.stopped": "припинено",
    "chores.line": "🔧 Зміни в догляді: {parts}",
    "chores.part": "{chore}: {cadence}",
    "chores.joiner": "; ",
    "cmd.start": "Відкрити меню",
    "cmd.home": "Головна",
    "cmd.today": "Що потрібно зробити сьогодні",
    "cmd.add": "Додати рослину",
    "cmd.help": "Допомога",
}

# the task in a sentence: "Suggestion: water in 3 days" (English is the task word in lower case)
_EN.update({f"tasklc.{k.value}": str(_EN[f"task.{k.value}"]).lower() for k in TaskKind})
_UK.update({f"tasklc.{k}": v[2] for k, v in _UK_TASK.items()})
_EN["tasklc.check_bark"] = "check the bark"
_UK["tasklc.check_bark"] = "перевірити кору"

COPY: Final = Catalog("bot.ui", _EN, _UK)
EN: Final = Language.en

LINE_KEYS: Final = (
    "group_notice",
    "stranger_refusal",
    "error",
    "permission",
    "gone",
    "question_done",
    "stale_button",
    "unavailable",
    "flow_hint",
    "photo_pointer",
    "screen_stub",
    "screen_stub_unsure",
    "working",
)


def line(lang: Language, name: str) -> str:
    """One of the bot's own lines (error, permission, stale button...), in the reader's language."""
    return COPY.t(lang, f"line.{name}")


def _kind_key(kind: TaskKind, medium: GrowingMedium | None) -> str:
    """A check of bark is not a check of soil (care-rules.md section 12): it has its own wording."""
    return "check_bark" if kind is TaskKind.check and medium is GrowingMedium.bark else kind.value


def task_word(lang: Language, kind: TaskKind, medium: GrowingMedium | None = None) -> str:
    return COPY.t(lang, f"task.{_kind_key(kind, medium)}")


def task_in_sentence(lang: Language, kind: TaskKind, medium: GrowingMedium | None = None) -> str:
    """The task word as it reads inside a sentence (lower case in English, an infinitive in Ukrainian)."""
    return COPY.t(lang, f"tasklc.{_kind_key(kind, medium)}")


def waiting_for(lang: Language, kind: TaskKind) -> str:
    """A noun phrase for "has been waiting for ...": Ukrainian in the accusative after "на"."""
    return COPY.t(lang, f"waiting.{kind.value}")


def status_word(lang: Language, status: PlantStatus) -> str:
    return COPY.t(lang, f"status.{status.value}")


def light_word(lang: Language, band: LightBand) -> str:
    return COPY.t(lang, f"light.{band.value}")


def action_word(lang: Language, action: DecisionAction, medium: GrowingMedium | None = None) -> str:
    if action is DecisionAction.check_first and medium is GrowingMedium.bark:
        return COPY.t(lang, "action.check_first_bark")
    if action is DecisionAction.check_first and medium is GrowingMedium.clay_pebbles_reservoir:
        return COPY.t(lang, "action.check_first_reservoir")
    return COPY.t(lang, f"action.{action.value}")


def chore_word(lang: Language, kind: TaskKind) -> str:
    """A chore as the bot words it in a sentence: "rotate", "clean leaves" (an infinitive in Ukrainian)."""
    return COPY.t(lang, f"chore.{kind.value}")


def cadence_word(lang: Language, cadence: ChoreCadence) -> str:
    return COPY.t(lang, f"cadence.{cadence.value}")


def estimate_word(lang: Language) -> str:
    return COPY.t(lang, "word.estimate")


def no_room_word(lang: Language) -> str:
    return COPY.t(lang, "word.no_room")


def on_off(lang: Language, on: bool) -> str:
    return COPY.t(lang, "word.on" if on else "word.off")
