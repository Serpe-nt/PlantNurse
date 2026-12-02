"""Conformance suites for BotExtensions, BotRegistry and BotDrain (bot-framework.md section 15).

BotExtensionsConformance: `impl` = `registry.extensions("plants")` of a fresh registry, `arrange` = that
`BotRegistry`. BotRegistryConformance: `impl` = a fresh `BotRegistry`. BotDrainConformance: `impl` = a `BotDrain`.
The test screens and callback factories are defined here.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

import pytest
from aiogram import Router
from aiogram.filters.callback_data import CallbackData
from pydantic import Field

from plantnurse.domain.bot_framework import (
    BotDrain,
    BotExtensions,
    BotRegistry,
    ButtonIntent,
    CardAction,
    CardLinesEntry,
    CareMessageLinesEntry,
    ChecklistEntry,
    HomeMenuEntry,
    NoParams,
    OccurrenceParams,
    PagedPlantParams,
    PhotoFallbackEntry,
    PlantParams,
    PlantsListParams,
    RoomAction,
    RoomParams,
    Screen,
    ScreenParams,
    SettingsSection,
    StartPayloadEntry,
    TextFallbackEntry,
    TodayAction,
    TodayAnnotationsEntry,
    View,
    max_callback_bytes,
    max_screen_callback_bytes,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import PlantId
from tests.contracts.subject import Subject


# --- test screens and factories ------------------------------------------------------------------
def make_screen(name: str, code: str, params: type[ScreenParams] = NoParams) -> Screen[Any]:
    class _Screen(Screen[Any]):
        async def render(self, ctx: Any, params: Any) -> View:
            return View(text=name)

    _Screen.name = name
    _Screen.code = code
    _Screen.params_model = params
    return _Screen()


class FloatParams(ScreenParams):
    ratio: float = 0.5


class WideParams(ScreenParams):
    a_id: int = 0
    b_id: int = 0
    c_id: int = 0
    d_id: int = 0


class Pab(CallbackData, prefix="pab"):
    plant_id: PlantId


class Fab(CallbackData, prefix="fab"):
    plant_id: PlantId


class Cgo(CallbackData, prefix="cgo"):
    plant_id: PlantId


class P1(CallbackData, prefix="p"):
    plant_id: PlantId


class Pabcd(CallbackData, prefix="pabcd"):
    plant_id: PlantId


class Exact64(CallbackData, prefix="pex"):  # 3 + 3 * 17 + (1 + 9) = 64
    a_id: int
    b_id: int
    c_id: int
    note: str = Field(default="", max_length=9)


class Over64(CallbackData, prefix="pey"):  # 65
    a_id: int
    b_id: int
    c_id: int
    note: str = Field(default="", max_length=10)


class NoLimit(CallbackData, prefix="pnl"):
    note: str


class BadInt(CallbackData, prefix="pbi"):
    index: int


class IntNames(CallbackData, prefix="pin"):
    plant_id: int
    page: int
    rev: int


class FloatField(CallbackData, prefix="pfl"):
    ratio: float


async def _lines(*_: Any) -> tuple[str, ...]:
    return ()


async def _line(*_: Any) -> str | None:
    return None


async def _noop(*_: Any, **__: Any) -> Any:
    return True


async def _annotate(*_: Any) -> dict[Any, str]:
    return {}


Builder = Callable[[str, int, str], Any]
# slot name -> builder(key, order or priority, screen name)
KEYED_BUILDERS: dict[str, Builder] = {
    "home_menu": lambda k, o, s: HomeMenuEntry(key=k, label="x", screen=s, order=o),
    "home_checklist": lambda k, o, s: ChecklistEntry(key=k, order=o, lines=_lines),
    "card_actions": lambda k, o, s: CardAction(key=k, label="x", order=o, screen=s),
    "card_lines": lambda k, o, s: CardLinesEntry(key=k, order=o, lines=_lines),
    "room_actions": lambda k, o, s: RoomAction(key=k, label="x", order=o, screen=s),
    "today_annotations": lambda k, o, s: TodayAnnotationsEntry(key=k, order=o, annotate=_annotate),
    "today_actions": lambda k, o, s: TodayAction(key=k, label="x", order=o, screen=s),
    "text_fallbacks": lambda k, o, s: TextFallbackEntry(key=k, priority=o, handle=_noop),
    "photo_fallbacks": lambda k, o, s: PhotoFallbackEntry(key=k, priority=o, handle=_noop),
    "care_message_lines": lambda k, o, s: CareMessageLinesEntry(key=k, order=o, line=_line),
    "settings_sections": lambda k, o, s: SettingsSection(key=k, label="x", order=o, screen=s),
}
ACTION_SLOTS = ("card_actions", "room_actions", "today_actions")


def _key_of(entry: Any) -> str:
    return str(entry.key)


def _slot(ext: BotExtensions, name: str) -> Any:
    return getattr(ext, name)


def _view(subject: Subject[Any]) -> BotExtensions:
    ext: BotExtensions = subject.impl
    return ext


def _registry(subject: Subject[Any]) -> BotRegistry:
    reg: BotRegistry = subject.arrange
    return reg


def _refused(call: Callable[[], Any], field: str) -> None:
    with pytest.raises(ValidationFailed) as caught:
        call()
    assert caught.value.field == field


class BotExtensionsConformance:
    def test_package(self, subject: Subject[BotExtensions]) -> None:
        assert subject.impl.package == "plants"

    @pytest.mark.parametrize("name", sorted(KEYED_BUILDERS))
    def test_keyed_slots_sort_by_order_then_registration(
        self, subject: Subject[BotExtensions], name: str
    ) -> None:
        slot = _slot(_view(subject), name)
        for key, order in (("a", 30), ("b", 10), ("c", 20), ("d", 10)):
            slot.add(KEYED_BUILDERS[name](key, order, "s"))
        assert [_key_of(e) for e in slot.entries()] == ["b", "d", "c", "a"]

    def test_registration_ordered_slots(self, subject: Subject[BotExtensions]) -> None:
        ext = _view(subject)
        routers = [Router(name="r1"), Router(name="r2"), Router(name="r3")]
        for r in routers:
            ext.routers.add(r)
        assert list(ext.routers.entries()) == routers
        ext.callbacks.add(Pab)
        ext.callbacks.add(Exact64)
        assert ext.callbacks.entries() == (Pab, Exact64)
        screens = [make_screen("zeta", "pz"), make_screen("alpha", "pa")]
        for s in screens:
            ext.screens.add(s)
        assert list(ext.screens.entries()) == screens
        for prefix in ("zz_", "aa_"):
            ext.start_payload.add(StartPayloadEntry(prefix=prefix, handler=_noop))
        assert [e.prefix for e in ext.start_payload.entries()] == ["zz_", "aa_"]

    @pytest.mark.parametrize("name", sorted(KEYED_BUILDERS))
    def test_duplicate_keys_are_refused(self, subject: Subject[BotExtensions], name: str) -> None:
        slot = _slot(_view(subject), name)
        slot.add(KEYED_BUILDERS[name]("same", 1, "s"))
        before = slot.entries()
        _refused(lambda: slot.add(KEYED_BUILDERS[name]("same", 2, "s")), name)
        assert slot.entries() == before

    def test_duplicate_screens_prefixes_and_routers_are_refused(
        self, subject: Subject[BotExtensions]
    ) -> None:
        ext = _view(subject)
        ext.screens.add(make_screen("one", "pa"))
        _refused(lambda: ext.screens.add(make_screen("one", "pb")), "screens")
        _refused(lambda: ext.screens.add(make_screen("two", "pa")), "screens")
        assert len(ext.screens.entries()) == 1
        ext.start_payload.add(StartPayloadEntry(prefix="inv_", handler=_noop))
        _refused(
            lambda: ext.start_payload.add(StartPayloadEntry(prefix="inv_", handler=_noop)),
            "start_payload",
        )
        ext.callbacks.add(Pab)

        class Again(CallbackData, prefix="pab"):
            plant_id: PlantId

        _refused(lambda: ext.callbacks.add(Again), "callbacks")
        router = Router(name="same")
        ext.routers.add(router)
        _refused(lambda: ext.routers.add(router), "routers")
        assert ext.routers.entries() == (router,)

    @pytest.mark.parametrize("name", sorted(KEYED_BUILDERS))
    def test_bad_keys_are_refused(self, subject: Subject[BotExtensions], name: str) -> None:
        slot = _slot(_view(subject), name)
        for bad in ("Bad", "1a", "a-b", "", "a" * 33, "a b"):
            _refused(lambda bad=bad: slot.add(KEYED_BUILDERS[name](bad, 1, "s")), name)  # type: ignore[misc]
        assert slot.entries() == ()
        slot.add(KEYED_BUILDERS[name]("a" * 32, 1, "s"))
        assert len(slot.entries()) == 1

    @pytest.mark.parametrize("name", ["card_image", "task_sheet", "start_screen"])
    def test_single_slots(self, subject: Subject[BotExtensions], name: str) -> None:
        slot = _slot(_view(subject), name)
        assert slot.get() is None
        first: Any = "screen_a" if name == "task_sheet" else _noop
        second: Any = "screen_b" if name == "task_sheet" else _line
        slot.set(first)
        assert slot.get() is first
        _refused(lambda: slot.set(second), name)
        assert slot.get() is first

    @pytest.mark.parametrize("name", ACTION_SLOTS)
    def test_actions_need_exactly_one_target_and_a_real_intent(
        self, subject: Subject[BotExtensions], name: str
    ) -> None:
        slot = _slot(_view(subject), name)

        def make(**kw: Any) -> Any:
            cls = {
                "card_actions": CardAction,
                "room_actions": RoomAction,
                "today_actions": TodayAction,
            }[name]
            return cls(key="act", label="x", order=1, **kw)

        _refused(lambda: slot.add(make(screen="s", callback=lambda *_: "pab:1")), name)
        _refused(lambda: slot.add(make()), name)
        _refused(lambda: slot.add(make(screen="s", intent=ButtonIntent.unavailable)), name)
        assert slot.entries() == ()
        slot.add(make(callback=lambda *_: "pab:1"))
        assert len(slot.entries()) == 1

    def test_callback_prefixes_and_sizes(self, subject: Subject[BotExtensions]) -> None:
        ext = _view(subject)
        ext.callbacks.add(Pab)
        for bad in (Fab, Cgo, P1, Pabcd):
            _refused(lambda bad=bad: ext.callbacks.add(bad), "callbacks")  # type: ignore[misc]
        ext.callbacks.add(Exact64)
        _refused(lambda: ext.callbacks.add(Over64), "callbacks")
        _refused(lambda: ext.callbacks.add(NoLimit), "callbacks")
        _refused(lambda: ext.callbacks.add(BadInt), "callbacks")
        _refused(lambda: ext.callbacks.add(FloatField), "callbacks")
        ext.callbacks.add(IntNames)
        assert ext.callbacks.entries() == (Pab, Exact64, IntNames)

    def test_screens(self, subject: Subject[BotExtensions]) -> None:
        ext = _view(subject)
        ext.screens.add(make_screen("ok", "pz"))
        for screen in (
            make_screen("wrong_letter", "fz"),
            make_screen("Bad", "pb"),
            make_screen("x" * 25, "pc"),
            make_screen("has_float", "pd", FloatParams),
            make_screen("too_wide", "pe", WideParams),
            make_screen("long_code", "pabcd"),
        ):
            _refused(lambda screen=screen: ext.screens.add(screen), "screens")  # type: ignore[misc]
        assert len(ext.screens.entries()) == 1

    def test_start_payload_prefixes(self, subject: Subject[BotExtensions]) -> None:
        ext = _view(subject)
        ext.start_payload.add(StartPayloadEntry(prefix="inv_", handler=_noop))
        for bad in ("Inv_", "inv", "abcdefghi_", "_", "in1_"):
            _refused(
                partial(ext.start_payload.add, StartPayloadEntry(prefix=bad, handler=_noop)),
                "start_payload",
            )
        assert len(ext.start_payload.entries()) == 1

    def test_worst_case_sizes_match_hand_counts(self, subject: Subject[BotExtensions]) -> None:
        assert max_callback_bytes(Pab) == 3 + 17
        assert max_callback_bytes(Exact64) == 64
        assert max_callback_bytes(Over64) == 65
        assert max_callback_bytes(IntNames) == 3 + 3 * 17
        assert max_screen_callback_bytes("pz", NoParams) == len("cgo:pz")
        assert max_screen_callback_bytes("pz", PlantParams) == 4 + 2 + 17
        assert max_screen_callback_bytes("pz", PagedPlantParams) == 4 + 2 + 17 + 17
        assert (
            max_screen_callback_bytes("cp", PlantsListParams)
            == 4 + 2 + (1 + len("attention")) + 17 + 17
        )
        assert max_screen_callback_bytes("pz", WideParams) == 4 + 2 + 4 * 17
        with pytest.raises(ValidationFailed):
            max_callback_bytes(NoLimit)
        with pytest.raises(ValidationFailed):
            max_screen_callback_bytes("pz", FloatParams)


# =================================================================================================
class BotRegistryConformance:
    def test_views_share_entries_and_sequence(self, subject: Subject[BotRegistry]) -> None:
        reg = subject.impl
        nudges, plants = reg.extensions("nudges"), reg.extensions("plants")
        nudges.home_menu.add(HomeMenuEntry(key="x", label="x", screen="s", order=5))
        plants.home_menu.add(HomeMenuEntry(key="y", label="y", screen="s", order=5))
        plants.home_menu.add(HomeMenuEntry(key="z", label="z", screen="s", order=1))
        expected = ["z", "x", "y"]
        assert [e.key for e in plants.home_menu.entries()] == expected
        assert [e.key for e in nudges.home_menu.entries()] == expected
        assert reg.extensions("plants").home_menu.entries() == plants.home_menu.entries()

    def test_test_packages_share_one_prefix_space(self, subject: Subject[BotRegistry]) -> None:
        reg = subject.impl
        alpha, beta = reg.extensions("alpha"), reg.extensions("beta")

        class Tab(CallbackData, prefix="tab"):
            plant_id: PlantId

        class Tab2(CallbackData, prefix="tab"):
            plant_id: PlantId

        alpha.callbacks.add(Tab)
        _refused(lambda: beta.callbacks.add(Tab2), "callbacks")
        assert alpha.callbacks.entries() == (Tab,)

    @pytest.mark.parametrize("prefix", ["cgo", "cbk", "cun", "cnp"])
    def test_reserved_core_prefixes(self, subject: Subject[BotRegistry], prefix: str) -> None:
        class Reserved(CallbackData, prefix=prefix):
            plant_id: PlantId

        _refused(lambda: subject.impl.extensions("core").callbacks.add(Reserved), "callbacks")

    def _screens(self, reg: BotRegistry) -> BotExtensions:
        ext = reg.extensions("plants")
        ext.screens.add(make_screen("plain", "pa"))
        ext.screens.add(make_screen("plant_screen", "pb", PlantParams))
        ext.screens.add(make_screen("room_screen", "pc", RoomParams))
        ext.screens.add(make_screen("occ_screen", "pd", OccurrenceParams))
        return ext

    def test_finalize_names_the_failing_slot(self, subject: Subject[BotRegistry]) -> None:
        # each case builds its own registry through the subject's type: the fixture gives one, so reuse it by case
        reg = subject.impl
        ext = self._screens(reg)
        ext.home_menu.add(HomeMenuEntry(key="ghost", label="x", screen="missing", order=1))
        _refused(reg.finalize, "home_menu")
        assert reg.finalized is False

    @pytest.mark.parametrize(
        ("slot", "adder", "reason_field"),
        [
            (
                "card_actions",
                lambda e: e.card_actions.add(
                    CardAction(key="a", label="x", order=1, screen="occ_screen")
                ),
                "card_actions",
            ),
            (
                "room_actions",
                lambda e: e.room_actions.add(
                    RoomAction(key="a", label="x", order=1, screen="plant_screen")
                ),
                "room_actions",
            ),
            ("task_sheet", lambda e: e.task_sheet.set("plant_screen"), "task_sheet"),
            (
                "today_actions",
                lambda e: e.today_actions.add(
                    TodayAction(key="a", label="x", order=1, screen="plant_screen")
                ),
                "today_actions",
            ),
            (
                "settings_sections",
                lambda e: e.settings_sections.add(
                    SettingsSection(key="a", label="x", order=1, screen="room_screen")
                ),
                "settings_sections",
            ),
            (
                "home_menu",
                lambda e: e.home_menu.add(
                    HomeMenuEntry(key="a", label="x", screen="plant_screen", order=1)
                ),
                "home_menu",
            ),
        ],
    )
    def test_finalize_checks_params(
        self,
        subject: Subject[BotRegistry],
        slot: str,
        adder: Callable[[BotExtensions], None],
        reason_field: str,
    ) -> None:
        reg = subject.impl
        ext = self._screens(reg)
        adder(ext)
        _refused(reg.finalize, reason_field)
        assert reg.finalized is False

    def test_a_valid_registry_finalizes_and_freezes(self, subject: Subject[BotRegistry]) -> None:
        reg = subject.impl
        ext = self._screens(reg)
        ext.home_menu.add(HomeMenuEntry(key="home", label="x", screen="plain", order=1))
        ext.card_actions.add(CardAction(key="a", label="x", order=1, screen="plant_screen"))
        ext.room_actions.add(RoomAction(key="a", label="x", order=1, screen="room_screen"))
        ext.today_actions.add(TodayAction(key="a", label="x", order=1, screen="plain"))
        ext.settings_sections.add(SettingsSection(key="a", label="x", order=1, screen="plain"))
        ext.task_sheet.set("occ_screen")
        reg.finalize()
        assert reg.finalized is True
        _refused(
            lambda: ext.home_menu.add(
                HomeMenuEntry(key="late", label="x", screen="plain", order=2)
            ),
            "registry",
        )
        _refused(lambda: ext.task_sheet.set("plain"), "registry")
        _refused(lambda: reg.extensions("plants"), "registry")
        _refused(reg.finalize, "registry")
        assert [e.key for e in ext.home_menu.entries()] == ["home"]
        assert ext.task_sheet.get() == "occ_screen"
        assert len(ext.screens.entries()) == 4

    def test_screen_lookups(self, subject: Subject[BotRegistry]) -> None:
        reg = subject.impl
        ext = self._screens(reg)
        by_name = reg.screen("plant_screen")
        assert by_name is not None
        assert by_name.code == "pb"
        assert reg.screen_by_code("pb") is by_name
        assert reg.screen("nope") is None
        assert reg.screen_by_code("zz") is None
        assert reg.screen("plain") is ext.screens.entries()[0]


# =================================================================================================
class BotDrainConformance:
    async def test_drain_with_nothing_pending(self, subject: Subject[BotDrain]) -> None:
        await subject.impl.drain()

    async def test_two_drains_in_a_row(self, subject: Subject[BotDrain]) -> None:
        await subject.impl.drain()
        await subject.impl.drain()

    async def test_drain_does_not_move_the_clock(self, subject: Subject[BotDrain]) -> None:
        before = subject.clock.now()
        await subject.impl.drain()
        assert subject.clock.now() == before
