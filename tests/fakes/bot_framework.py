"""Fakes for the bot-framework.md protocols: FakeBotExtensions, FakeBotRegistry and FakeBotDrain.

The registry enforces every rule of BotExtensions and BotRegistry (§2 and §5 of the contract): key and prefix
grammars, namespaces, reserved prefixes, the 64-byte worst case, duplicates, ordering, single slots, action
shapes and the finalize checks. Each refusal is `ValidationFailed(field=<slot name>, reason=<code>)`; after
finalize every change is `ValidationFailed(field="registry", reason="after_finalize")`. The reason codes below
are the fake's own (the contract says they live in the bot constants module, which does not exist yet).

`FakeBotRegistry(container=None)`: pass a container (or a stand-in) when a test reads `ext.container`.
`FakeBotDrain` records its calls and does nothing else; it never moves the clock.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from aiogram import Router
from aiogram.filters.callback_data import CallbackData

from plantnurse.domain.bot_framework import (
    BotExtensions,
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

if TYPE_CHECKING:
    from plantnurse.clock import Clock
    from plantnurse.container import Container

NAMESPACE_LETTERS = {
    "core": "c",
    "flows": "f",
    "plants": "p",
    "nudges": "n",
    "chat": "h",
    "insights": "i",
}
TEST_NAMESPACE = "t"  # any other package name (bot-framework.md section 2)
RESERVED_PREFIXES = ("cgo", "cbk", "cun", "cnp")  # core callback forms, section 5 rule 7
CALLBACK_MAX_BYTES = 64
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
SCREEN_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
CODE_RE = re.compile(r"^[cfpnhit][a-z0-9]{1,3}$")
START_PREFIX_RE = re.compile(r"^[a-z]{1,8}_$")

KEYED = (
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
ORDERED_BY_PRIORITY = ("text_fallbacks", "photo_fallbacks")
ACTIONS = ("card_actions", "room_actions", "today_actions")
SINGLE = ("card_image", "task_sheet", "start_screen")


def namespace_letter(package: str) -> str:
    return NAMESPACE_LETTERS.get(package, TEST_NAMESPACE)


def _refuse(slot: str, reason: str) -> ValidationFailed:
    return ValidationFailed(field=slot, reason=reason)


@dataclass
class _Stored:
    seq: int
    entry: Any


class _FakeSlot:
    def __init__(self, registry: FakeBotRegistry, view: FakeBotExtensions, name: str) -> None:
        self._r, self._v, self._name = registry, view, name

    def add(self, entry: Any) -> None:
        r = self._r
        r._ensure_open()
        r._check(self._name, self._v.package, entry)
        r._slots[self._name].append(_Stored(r._next_seq(), entry))

    def entries(self) -> tuple[Any, ...]:
        stored = self._r._slots[self._name]
        if self._name in ORDERED_BY_PRIORITY:
            stored = sorted(stored, key=lambda s: (s.entry.priority, s.seq))
        elif self._name in KEYED and self._name not in ORDERED_BY_PRIORITY:
            stored = sorted(stored, key=lambda s: (s.entry.order, s.seq))
        return tuple(s.entry for s in stored)


class _FakeSingle:
    def __init__(self, registry: FakeBotRegistry, name: str) -> None:
        self._r, self._name = registry, name

    def set(self, entry: Any) -> None:
        self._r._ensure_open()
        if self._name in self._r._single:
            raise _refuse(self._name, "already_set")
        self._r._single[self._name] = entry

    def get(self) -> Any:
        return self._r._single.get(self._name)


class FakeBotExtensions:
    """One package's view of the shared registry."""

    def __init__(self, registry: FakeBotRegistry, package: str) -> None:
        self._r = registry
        self._package = package
        self._slots = {
            n: _FakeSlot(registry, self, n)
            for n in ("routers", "callbacks", "screens", "start_payload", *KEYED)
        }
        self._single = {n: _FakeSingle(registry, n) for n in SINGLE}

    @property
    def package(self) -> str:
        return self._package

    @property
    def container(self) -> Container:
        if self._r._container is None:
            raise RuntimeError("FakeBotRegistry was built without a container")
        return self._r._container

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


class FakeBotRegistry:
    def __init__(self, container: Container | None = None) -> None:
        self._container = container
        self._slots: dict[str, list[_Stored]] = {
            n: [] for n in ("routers", "callbacks", "screens", "start_payload", *KEYED)
        }
        self._single: dict[str, Any] = {}
        self._views: dict[str, FakeBotExtensions] = {}
        self._finalized = False
        self._seq = 0

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _ensure_open(self) -> None:
        if self._finalized:
            raise ValidationFailed(field="registry", reason="after_finalize")

    # --- BotRegistry -----------------------------------------------------------------------
    def extensions(self, package: str) -> BotExtensions:
        self._ensure_open()
        view = self._views.get(package)
        if view is None:
            view = self._views[package] = FakeBotExtensions(self, package)
        return view

    @property
    def finalized(self) -> bool:
        return self._finalized

    def screen(self, name: str) -> Screen[Any] | None:
        return next((s.entry for s in self._slots["screens"] if s.entry.name == name), None)

    def screen_by_code(self, code: str) -> Screen[Any] | None:
        return next((s.entry for s in self._slots["screens"] if s.entry.code == code), None)

    def finalize(self) -> None:
        self._ensure_open()
        named: list[tuple[str, str]] = []
        for slot in (
            "home_menu",
            "card_actions",
            "room_actions",
            "today_actions",
            "settings_sections",
        ):
            named += [
                (slot, s.entry.screen) for s in self._slots[slot] if s.entry.screen is not None
            ]
        sheet = self._single.get("task_sheet")
        if sheet is not None:
            named.append(("task_sheet", sheet))
        for slot, screen_name in named:
            if self.screen(screen_name) is None:
                raise _refuse(slot, "unknown_screen")
        wanted: dict[str, tuple[str, ...]] = {
            "card_actions": ("plant_id",),
            "room_actions": ("room_id",),
            "task_sheet": ("occurrence_id",),
            "home_menu": (),
            "today_actions": (),
            "settings_sections": (),
        }
        for slot, screen_name in named:
            screen = self.screen(screen_name)
            assert screen is not None
            required = tuple(
                n for n, f in screen.params_model.model_fields.items() if f.is_required()
            )
            if required != wanted[slot]:
                raise _refuse(slot, "bad_params")
        self._finalized = True

    # --- checks ----------------------------------------------------------------------------
    def _all(self, slot: str) -> list[Any]:
        return [s.entry for s in self._slots[slot]]

    def _check(self, slot: str, package: str, entry: Any) -> None:
        letter = namespace_letter(package)
        if slot == "routers":
            if not isinstance(entry, Router):
                raise _refuse(slot, "bad_entry")
            if any(r is entry for r in self._all(slot)):
                raise _refuse(slot, "duplicate_router")
        elif slot == "callbacks":
            self._check_callback(slot, letter, entry)
        elif slot == "screens":
            self._check_screen(slot, letter, entry)
        elif slot == "start_payload":
            if not START_PREFIX_RE.fullmatch(entry.prefix):
                raise _refuse(slot, "bad_prefix")
            if any(e.prefix == entry.prefix for e in self._all(slot)):
                raise _refuse(slot, "duplicate_prefix")
        else:
            if not KEY_RE.fullmatch(entry.key):
                raise _refuse(slot, "bad_key")
            if any(e.key == entry.key for e in self._all(slot)):
                raise _refuse(slot, "duplicate_key")
            if slot in ACTIONS:
                if (entry.screen is None) == (entry.callback is None):
                    raise _refuse(slot, "action_target")
                if entry.intent is ButtonIntent.unavailable:
                    raise _refuse(slot, "bad_intent")

    def _check_callback(self, slot: str, letter: str, factory: type[CallbackData]) -> None:
        prefix = factory.__prefix__
        if not CODE_RE.fullmatch(prefix):
            raise _refuse(slot, "bad_prefix")
        if prefix in RESERVED_PREFIXES:
            raise _refuse(slot, "reserved_prefix")
        if prefix[0] != letter:
            raise _refuse(slot, "wrong_namespace")
        if any(f.__prefix__ == prefix for f in self._all(slot)):
            raise _refuse(slot, "duplicate_prefix")
        try:
            size = max_callback_bytes(factory)
        except ValidationFailed as exc:
            raise _refuse(slot, exc.reason) from exc
        if size > CALLBACK_MAX_BYTES:
            raise _refuse(slot, "callback_too_long")

    def _check_screen(self, slot: str, letter: str, screen: Screen[Any]) -> None:
        if not SCREEN_NAME_RE.fullmatch(screen.name):
            raise _refuse(slot, "bad_name")
        if not CODE_RE.fullmatch(screen.code):
            raise _refuse(slot, "bad_code")
        if screen.code[0] != letter:
            raise _refuse(slot, "wrong_namespace")
        if not (
            isinstance(screen.params_model, type) and issubclass(screen.params_model, ScreenParams)
        ):
            raise _refuse(slot, "bad_params_model")
        if any(s.name == screen.name for s in self._all(slot)):
            raise _refuse(slot, "duplicate_name")
        if any(s.code == screen.code for s in self._all(slot)):
            raise _refuse(slot, "duplicate_code")
        try:
            size = max_screen_callback_bytes(screen.code, screen.params_model)
        except ValidationFailed as exc:
            raise _refuse(slot, exc.reason) from exc
        if size > CALLBACK_MAX_BYTES:
            raise _refuse(slot, "callback_too_long")


class FakeBotDrain:
    """Records calls; there is nothing to flush. Never touches the clock."""

    def __init__(self, clock: Clock | None = None) -> None:
        self._clock = clock
        self.calls = 0

    async def drain(self) -> None:
        self.calls += 1
