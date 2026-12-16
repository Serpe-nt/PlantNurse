"""Labels of slot entries in both languages, found by slot and entry key (not by reading the English label).

A slot entry (home menu, card action, room action, Today action, settings section) carries one English label.
The framework draws it with slot_label(): English is the entry's own label; another language looks up
"<slot>.<key>" here and falls back to the entry's label when this catalog has no such key.
"""

from __future__ import annotations

from typing import Final

from plantnurse.domain.enums import Language
from plantnurse.i18n import Catalog

_EN: Final = {
    "home_menu.today": "📅 Today",
    "home_menu.plants": "🪴 Plants",
    "home_menu.rooms": "🏠 Rooms",
    "home_menu.add_plant": "🌱 Add plant",
    "home_menu.triage": "🩺 Triage",
    "home_menu.health_report": "📋 Health report",
    "home_menu.my_nudges": "🔔 My nudges",
    "home_menu.settings": "⚙️ Settings",
    "home_menu.stats": "📊 Stats",
    "home_menu.help": "❓ Help",
    "card_actions.check_soil": "👆 Check soil",
    "card_actions.log_care": "📝 Log care",
    "card_actions.diagnose": "🩺 Diagnose",
    "card_actions.new_photo": "📷 New photo",
    "card_actions.photos": "🖼 Photos",
    "card_actions.edit_plant": "✏️ Edit",
    "card_actions.second_opinion": "🔎 Second opinion",
    "card_actions.light": "☀️ Light",
    "card_actions.upgrade": "💡 Apply suggestion",
    "card_actions.history": "🕘 History",
    "card_actions.wrong_profile": "🧐 This profile looks wrong",
    "card_actions.ask": "💬 Ask",
    "room_actions.soil_walk": "🧭 Soil walk",
    "room_actions.room_map": "🗺 Map",
    "today_actions.soil_walk": "🧭 Soil walk",
    "settings_sections.city": "📍 City",
    "settings_sections.times": "🕗 Times",
    "settings_sections.care_days": "📆 Care days",
    "settings_sections.quiet_week": "🌙 Quiet-week note",
    "settings_sections.plantnet": "🌿 Pl@ntNet",
    "settings_sections.members": "👥 Members",
    "settings_sections.art": "🖼 Art",
    "settings_sections.spend": "💸 Spend alert",
    "settings_sections.language": "🌐 Language",
}
_UK: Final = {
    "home_menu.today": "📅 Сьогодні",
    "home_menu.plants": "🪴 Рослини",
    "home_menu.rooms": "🏠 Кімнати",
    "home_menu.add_plant": "🌱 Додати рослину",
    "home_menu.triage": "🩺 Огляд рослин",
    "home_menu.health_report": "📋 Звіт про здоровʼя",
    "home_menu.my_nudges": "🔔 Мої нагадування",
    "home_menu.settings": "⚙️ Налаштування",
    "home_menu.stats": "📊 Статистика",
    "home_menu.help": "❓ Допомога",
    "card_actions.check_soil": "👆 Перевірити ґрунт",
    "card_actions.log_care": "📝 Записати догляд",
    "card_actions.diagnose": "🩺 Діагностика",
    "card_actions.new_photo": "📷 Нове фото",
    "card_actions.photos": "🖼 Фото",
    "card_actions.edit_plant": "✏️ Змінити",
    "card_actions.second_opinion": "🔎 Друга думка",
    "card_actions.light": "☀️ Світло",
    "card_actions.upgrade": "💡 Застосувати пораду",
    "card_actions.history": "🕘 Історія",
    "card_actions.wrong_profile": "🧐 Профіль виглядає неправильно",
    "card_actions.ask": "💬 Запитати",
    "room_actions.soil_walk": "🧭 Обхід ґрунту",
    "room_actions.room_map": "🗺 Карта",
    "today_actions.soil_walk": "🧭 Обхід ґрунту",
    "settings_sections.city": "📍 Місто",
    "settings_sections.times": "🕗 Час",
    "settings_sections.care_days": "📆 Дні догляду",
    "settings_sections.quiet_week": "🌙 Нотатка тихого тижня",
    "settings_sections.plantnet": "🌿 Pl@ntNet",
    "settings_sections.members": "👥 Учасники",
    "settings_sections.art": "🖼 Ілюстрації",
    "settings_sections.spend": "💸 Ліміт витрат",
    "settings_sections.language": "🌐 Мова",
}
LABELS: Final = Catalog("bot.labels", _EN, _UK)
_KNOWN: Final = LABELS.keys()


def slot_label(lang: Language, slot: str, key: str, label: str) -> str:
    """The label of a slot entry in the reader's language; English (and an unknown key) keep the entry's own."""
    name = f"{slot}.{key}"
    if lang is Language.en or name not in _KNOWN:
        return label
    return LABELS.t(lang, name)
