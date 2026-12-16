"""Helpers of the language end-to-end tests (i18n.md section 8): what the bot ever sent to one chat, the
Latin-letter sweep, and a walk over the navigation screens of one member."""

from __future__ import annotations

import html
import re
from collections import deque
from collections.abc import Iterable

from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageCaption,
    EditMessageMedia,
    EditMessageReplyMarkup,
    EditMessageText,
    SendMessage,
    SendPhoto,
    SetChatMenuButton,
    SetMyCommands,
)
from aiogram.types import InlineKeyboardMarkup

from plantnurse.domain.light_weather import ATTRIBUTION_COPERNICUS, ATTRIBUTION_OPEN_METEO
from tests.e2e.harness import Harness, Member
from tests.fakes.household import CANONICAL_HOUSEHOLD

LATIN_WORD = re.compile(r"[A-Za-z]+")
CYRILLIC = re.compile("[а-яА-ЯіїєґІЇЄҐ]")
TAG = re.compile(r"<[^>]*>")
OPEN_PREFIX = "cgo:"  # a button that only opens a screen (plantnurse.bot.ui.callbacks.OPEN_PREFIX)
# Words that may stay Latin in a Ukrainian text: "OK", the wall codes A-D and the units the household's
# texts carry (cm, mm, ml, m, h, l, kg, mol, "°C" and the like). Names come from the household itself.
UNITS = frozenset({"OK", "A", "B", "C", "D", "cm", "mm", "ml", "m", "h", "l", "kg", "mol", "UTC"})
MODEL_IDS = frozenset(
    {"claude", "haiku", "sonnet", "opus"}
)  # codes: the Stats screen names the models by id
# Names of the product, the services the data goes to, and the language picker ("English" is written in its
# own language); the weather attributions are licence text that every surface shows verbatim
# (light-weather.md section 6), so they stay English in a Ukrainian text too.
BRANDS = ("PlantNurse", "Anthropic", "Open-Meteo", "Meta", "Pl@ntNet", "English")
VERBATIM = (ATTRIBUTION_OPEN_METEO, ATTRIBUTION_COPERNICUS)


def household_names() -> frozenset[str]:
    """The Latin words of every name the household's data carries (plants, species, rooms, members):
    names are never translated (i18n.md section 5 rule 6)."""
    data = CANONICAL_HOUSEHOLD
    names: list[str | None] = [data.location.city, data.location.region, data.location.country]
    names += [name for _, name, _ in data.members]
    names += [room.name for room in data.rooms]
    for plant in data.plants:
        names += [plant.nickname, plant.species_name or "", plant.species_key or ""]
    return frozenset(w for name in names for w in LATIN_WORD.findall(name or ""))


def shown(text: str) -> str:
    """What a reader sees of an HTML-mode text: tags gone, entities decoded."""
    return html.unescape(TAG.sub("", text))


def without_names(text: str) -> str:
    """The text with the brand names and the verbatim attributions taken out."""
    text = shown(text)
    for part in (*VERBATIM, *BRANDS):
        text = text.replace(part, " ")
    return text


def latin_offenders(texts: Iterable[str], extra: Iterable[str] = ()) -> dict[str, str]:
    """Every Latin-letter word outside the allow-list, with the first text it stands in."""
    allowed = household_names() | UNITS | MODEL_IDS | frozenset(extra)
    found: dict[str, str] = {}
    for text in texts:
        for word in LATIN_WORD.findall(without_names(text)):
            if word not in allowed:
                found.setdefault(word, shown(text)[:160])
    return found


def _labels(markup: object) -> list[str]:
    if not isinstance(markup, InlineKeyboardMarkup):
        return []
    return [button.text for row in markup.inline_keyboard for button in row]


def sent_to(h: Harness, member: Member) -> list[str]:
    """Every text the bot ever sent or edited in this member's chat, with the button labels of each send
    and edit, the answers to the member's callbacks, and the member's commands and menu button."""
    chat = member.telegram_id
    own_callbacks = {
        u.callback_query.id
        for u in h.issued
        if u.callback_query is not None and u.callback_query.from_user.id == chat
    }
    out: list[str] = []
    for call in h.session.calls:
        if isinstance(call, SendMessage | EditMessageText) and call.chat_id == chat:
            out += [call.text or "", *_labels(call.reply_markup)]
        elif isinstance(call, SendPhoto | EditMessageCaption) and call.chat_id == chat:
            out += [call.caption or "", *_labels(call.reply_markup)]
        elif isinstance(call, EditMessageMedia) and call.chat_id == chat:
            out += [getattr(call.media, "caption", None) or "", *_labels(call.reply_markup)]
        elif isinstance(call, EditMessageReplyMarkup) and call.chat_id == chat:
            out += _labels(call.reply_markup)
        elif isinstance(call, AnswerCallbackQuery) and call.callback_query_id in own_callbacks:
            out.append(call.text or "")
        elif isinstance(call, SetMyCommands) and getattr(call.scope, "chat_id", None) == chat:
            out += [c.description for c in call.commands]
        elif isinstance(call, SetChatMenuButton) and call.chat_id == chat:
            out.append(getattr(call.menu_button, "text", None) or "")
    return [t for t in out if t]


def open_data(member: Member) -> list[str]:
    """The screen-opening buttons of the newest message the bot sent this member."""
    return [
        b.callback_data
        for b in member.buttons(member.screen())
        if b.callback_data and b.callback_data.startswith(OPEN_PREFIX)
    ]


CRAWL_LIMIT = 400  # more screens than the household has: a walk that reaches it did not finish


async def crawl(h: Harness, member: Member, limit: int = CRAWL_LIMIT) -> int:
    """Open every screen reachable from Home through screen-opening buttons only (nothing that records or
    changes a thing is tapped). Returns how many screens were opened."""
    await member.send_text("/home")
    queue = deque(open_data(member))
    seen: set[str] = set()
    while queue and len(seen) < limit:
        data = queue.popleft()
        if data in seen:
            continue
        seen.add(data)
        await member.tap_data(member.screen(), data)
        queue.extend(d for d in open_data(member) if d not in seen)
    return len(seen)
