"""The bot registry: slots, namespaces and finalize checks (bot-framework.md sections 2 to 5).

Each package gets a view (BotExtensions) on one shared set of entries. Every refusal is a
ValidationFailed(field=<slot>, reason=<code>); the codes are in plantnurse.bot.ui.constants.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Final

from aiogram import Router
from aiogram.filters.callback_data import CallbackData

from plantnurse.bot.ui import constants as k
from plantnurse.container import Container
from plantnurse.domain.bot_framework import (
    BotExtensions,
    BotRegistry,
    ButtonIntent,
    CardAction,
    CardImageProvider,
    CardLinesEntry,
    CareMessageLinesEntry,
    ChecklistEntry,
    HomeMenuEntry,
    PhotoFallbackEntry,
    RoomAction,
    Screen,
    ScreenParams,
    SettingsSection,
    SingleSlot,
    Slot,
    StartPayloadEntry,
    StartScreenResolver,
    TextFallbackEntry,
    TodayAction,
    TodayAnnotationsEntry,
    max_callback_bytes,
    max_screen_callback_bytes,
)
from plantnurse.domain.errors import ValidationFailed

NAMESPACE_LETTERS: Final = {
    "core": "c",
    "flows": "f",
    "plants": "p",
    "nudges": "n",
    "chat": "h",
    "insights": "i",
}
TEST_NAMESPACE: Final = "t"  # any other package name
RESERVED_PREFIXES: Final = ("cgo", "cbk", "cun", "cnp")  # the core callback forms
CALLBACK_MAX_BYTES: Final = 64
KEY_RE: Final = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
SCREEN_NAME_RE: Final = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
CODE_RE: Final = re.compile(r"^[cfpnhit][a-z0-9]{1,3}$")
START_PREFIX_RE: Final = re.compile(r"^[a-z]{1,8}_$")

KEYED: Final = (
    "home_menu",
    "home_checklist",
    "card_actions",
    "card_lines",
    "room_actions",
    "today_annotations",
    "today_actions",
    "text_fallbacks",
    "photo_fallbacks",
    "care_message_lines",
    "settings_sections",
)
BY_PRIORITY: Final = ("text_fallbacks", "photo_fallbacks")
ACTIONS: Final = ("card_actions", "room_actions", "today_actions")
SINGLE: Final = ("card_image", "task_sheet", "start_screen")
SLOT_NAMES: Final = ("routers", "callbacks", "screens", "start_payload", *KEYED)
# finalize: the screen a slot opens must take only these required params
REQUIRED_PARAMS: Final = {
    "card_actions": ("plant_id",),
    "room_actions": ("room_id",),
    "task_sheet": ("occurrence_id",),
    "home_menu": (),
    "today_actions": (),
    "settings_sections": (),
}


def registry_of(container: Container) -> BotRegistryImpl:
    """The registry provided by plantnurse.bot.register (late lookup: never at registration)."""
    registry = container.get(BotRegistry)
    assert isinstance(registry, BotRegistryImpl)
    return registry


def namespace_letter(package: str) -> str:
    return NAMESPACE_LETTERS.get(package, TEST_NAMESPACE)


def _refuse(slot: str, reason: str) -> ValidationFailed:
    return ValidationFailed(field=slot, reason=reason)


@dataclass
class _Stored:
    seq: int
    entry: Any


class _SlotView:
    def __init__(self, registry: BotRegistryImpl, package: str, name: str) -> None:
        self._r, self._package, self._name = registry, package, name

    def add(self, entry: Any) -> None:
        r = self._r
        r.ensure_open()
        r.check(self._name, self._package, entry)
        r.slots[self._name].append(_Stored(r.next_seq(), entry))

    def entries(self) -> tuple[Any, ...]:
        return self._r.entries(self._name)


class _SingleView:
    def __init__(self, registry: BotRegistryImpl, name: str) -> None:
        self._r, self._name = registry, name

    def set(self, entry: Any) -> None:
        self._r.ensure_open()
        if self._name in self._r.single_values:
            raise _refuse(self._name, k.ALREADY_SET)
        self._r.single_values[self._name] = entry

    def get(self) -> Any:
        return self._r.single_values.get(self._name)


class BotExtensionsView:
    """One package's view of the shared registry."""

    def __init__(self, registry: BotRegistryImpl, package: str) -> None:
        self._r = registry
        self._package = package
        self._slots = {n: _SlotView(registry, package, n) for n in SLOT_NAMES}
        self._single = {n: _SingleView(registry, n) for n in SINGLE}

    @property
    def package(self) -> str:
        return self._package

    @property
    def container(self) -> Container:
        return self._r.container

    @property
    def routers(self) -> Slot[Router]:
        return self._slots["routers"]

    @property
    def callbacks(self) -> Slot[type[CallbackData]]:
        return self._slots["callbacks"]

    @property
    def screens(self) -> Slot[Screen[Any]]:
        return self._slots["screens"]

    @property
    def home_menu(self) -> Slot[HomeMenuEntry]:
        return self._slots["home_menu"]

    @property
    def home_checklist(self) -> Slot[ChecklistEntry]:
        return self._slots["home_checklist"]

    @property
    def card_actions(self) -> Slot[CardAction]:
        return self._slots["card_actions"]

    @property
    def card_lines(self) -> Slot[CardLinesEntry]:
        return self._slots["card_lines"]

    @property
    def card_image(self) -> SingleSlot[CardImageProvider]:
        return self._single["card_image"]

    @property
    def room_actions(self) -> Slot[RoomAction]:
        return self._slots["room_actions"]

    @property
    def today_annotations(self) -> Slot[TodayAnnotationsEntry]:
        return self._slots["today_annotations"]

    @property
    def today_actions(self) -> Slot[TodayAction]:
        return self._slots["today_actions"]

    @property
    def task_sheet(self) -> SingleSlot[str]:
        return self._single["task_sheet"]

    @property
    def start_payload(self) -> Slot[StartPayloadEntry]:
        return self._slots["start_payload"]

    @property
    def start_screen(self) -> SingleSlot[StartScreenResolver]:
        return self._single["start_screen"]

    @property
    def text_fallbacks(self) -> Slot[TextFallbackEntry]:
        return self._slots["text_fallbacks"]

    @property
    def photo_fallbacks(self) -> Slot[PhotoFallbackEntry]:
        return self._slots["photo_fallbacks"]

    @property
    def care_message_lines(self) -> Slot[CareMessageLinesEntry]:
        return self._slots["care_message_lines"]

    @property
    def settings_sections(self) -> Slot[SettingsSection]:
        return self._slots["settings_sections"]


class BotRegistryImpl:
    """The registry. Reads (entries, single, screen) keep working after finalize."""

    def __init__(self, container: Container) -> None:
        self.container = container
        self.slots: dict[str, list[_Stored]] = {n: [] for n in SLOT_NAMES}
        self.single_values: dict[str, Any] = {}
        self._views: dict[str, BotExtensionsView] = {}
        self._finalized = False
        self._seq = 0

    def next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def ensure_open(self) -> None:
        if self._finalized:
            raise ValidationFailed(field="registry", reason=k.AFTER_FINALIZE)

    # -- BotRegistry ---------------------------------------------------------------------------
    def extensions(self, package: str) -> BotExtensions:
        self.ensure_open()
        view = self._views.get(package)
        if view is None:
            view = self._views[package] = BotExtensionsView(self, package)
        return view

    @property
    def finalized(self) -> bool:
        return self._finalized

    def screen(self, name: str) -> Screen[Any] | None:
        return next((s.entry for s in self.slots["screens"] if s.entry.name == name), None)

    def screen_by_code(self, code: str) -> Screen[Any] | None:
        return next((s.entry for s in self.slots["screens"] if s.entry.code == code), None)

    def finalize(self) -> None:
        self.ensure_open()
        named: list[tuple[str, str]] = []
        for slot in (
            "home_menu",
            "card_actions",
            "room_actions",
            "today_actions",
            "settings_sections",
        ):
            named += [
                (slot, s.entry.screen) for s in self.slots[slot] if s.entry.screen is not None
            ]
        sheet = self.single_values.get("task_sheet")
        if sheet is not None:
            named.append(("task_sheet", sheet))
        for slot, screen_name in named:
            if self.screen(screen_name) is None:
                raise _refuse(slot, k.UNKNOWN_SCREEN)
        for slot, screen_name in named:
            screen = self.screen(screen_name)
            assert screen is not None
            required = tuple(
                n for n, f in screen.params_model.model_fields.items() if f.is_required()
            )
            if required != REQUIRED_PARAMS[slot]:
                raise _refuse(slot, k.BAD_PARAMS)
        self._finalized = True

    # -- reads for the framework ---------------------------------------------------------------
    def entries(self, slot: str) -> tuple[Any, ...]:
        stored = self.slots[slot]
        if slot in BY_PRIORITY:
            stored = sorted(stored, key=lambda s: (s.entry.priority, s.seq))
        elif slot in KEYED:
            stored = sorted(stored, key=lambda s: (s.entry.order, s.seq))
        return tuple(s.entry for s in stored)

    def single(self, name: str) -> Any:
        return self.single_values.get(name)

    # -- checks --------------------------------------------------------------------------------
    def _all(self, slot: str) -> list[Any]:
        return [s.entry for s in self.slots[slot]]

    def check(self, slot: str, package: str, entry: Any) -> None:
        letter = namespace_letter(package)
        if slot == "routers":
            if not isinstance(entry, Router):
                raise _refuse(slot, k.BAD_ENTRY)
            if any(r is entry for r in self._all(slot)):
                raise _refuse(slot, k.DUPLICATE_ROUTER)
        elif slot == "callbacks":
            self._check_callback(slot, letter, entry)
        elif slot == "screens":
            self._check_screen(slot, letter, entry)
        elif slot == "start_payload":
            if not START_PREFIX_RE.fullmatch(entry.prefix):
                raise _refuse(slot, k.BAD_PREFIX)
            if any(e.prefix == entry.prefix for e in self._all(slot)):
                raise _refuse(slot, k.DUPLICATE_PREFIX)
        else:
            if not KEY_RE.fullmatch(entry.key):
                raise _refuse(slot, k.BAD_KEY)
            if any(e.key == entry.key for e in self._all(slot)):
                raise _refuse(slot, k.DUPLICATE_KEY)
            if slot in ACTIONS:
                if (entry.screen is None) == (entry.callback is None):
                    raise _refuse(slot, k.ACTION_TARGET)
                if entry.intent is ButtonIntent.unavailable:
                    raise _refuse(slot, k.BAD_INTENT)

    def _check_callback(self, slot: str, letter: str, factory: type[CallbackData]) -> None:
        prefix = factory.__prefix__
        if not CODE_RE.fullmatch(prefix):
            raise _refuse(slot, k.BAD_PREFIX)
        if prefix in RESERVED_PREFIXES:
            raise _refuse(slot, k.RESERVED_PREFIX)
        if prefix[0] != letter:
            raise _refuse(slot, k.WRONG_NAMESPACE)
        if any(f.__prefix__ == prefix for f in self._all(slot)):
            raise _refuse(slot, k.DUPLICATE_PREFIX)
        try:
            size = max_callback_bytes(factory)
        except ValidationFailed as exc:
            raise _refuse(slot, exc.reason) from exc
        if size > CALLBACK_MAX_BYTES:
            raise _refuse(slot, k.CALLBACK_TOO_LONG)

    def _check_screen(self, slot: str, letter: str, screen: Screen[Any]) -> None:
        if not SCREEN_NAME_RE.fullmatch(screen.name):
            raise _refuse(slot, k.BAD_NAME)
        if not CODE_RE.fullmatch(screen.code):
            raise _refuse(slot, k.BAD_CODE)
        if screen.code[0] != letter:
            raise _refuse(slot, k.WRONG_NAMESPACE)
        if not (
            isinstance(screen.params_model, type) and issubclass(screen.params_model, ScreenParams)
        ):
            raise _refuse(slot, k.BAD_PARAMS_MODEL)
        if any(s.name == screen.name for s in self._all(slot)):
            raise _refuse(slot, k.DUPLICATE_NAME)
        if any(s.code == screen.code for s in self._all(slot)):
            raise _refuse(slot, k.DUPLICATE_CODE)
        try:
            size = max_screen_callback_bytes(screen.code, screen.params_model)
        except ValidationFailed as exc:
            raise _refuse(slot, exc.reason) from exc
        if size > CALLBACK_MAX_BYTES:
            raise _refuse(slot, k.CALLBACK_TOO_LONG)
