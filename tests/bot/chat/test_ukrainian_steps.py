"""The chat steps the first Ukrainian walks do not reach, and the proof that every chat text is drawn.

Each area claims the catalog keys it must draw in Ukrainian; a claim is checked by recording what the
walk really rendered, and one static test checks that every key is claimed.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from aiogram.methods import GetFile

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.bot.chat.copy import COPY
from plantnurse.domain.ai import (
    CareEntryPayload,
    PlantFactPayload,
    RouterOutput,
    StatusPayload,
    SymptomPayload,
    TextDelta,
    TurnFinal,
    TurnRefused,
)
from plantnurse.domain.enums import (
    ActorKind,
    CareKind,
    Drainage,
    GrowingMedium,
    Language,
    PlantStatus,
    PotMaterial,
    PotSize,
    Role,
    Route,
    SuggestionKind,
    SymptomKind,
)
from plantnurse.domain.errors import PermissionDenied, ValidationFailed
from plantnurse.domain.ids import ChatMessageId, ConversationId
from plantnurse.i18n import Catalog
from tests.bot.chat.conftest import ADMIN, HELPER, ChatKit
from tests.bot.chat.test_answers import propose, suggestion
from tests.bot.chat.test_ukrainian import sweep, t, ukit
from tests.bot.snapshots.test_ukrainian import members_in_ukrainian
from tests.fakes.claude_client import ok
from tests.fakes.telegram import bad_request

_ = ukit  # the fixture, imported so that pytest finds it in this module

UKR = Language.uk
CLAIMS: dict[str, tuple[str, ...]] = {
    "routing": (
        "line.header",
        "line.left",
        "line.about",
        "line.pick",
        "label.general",
        "line.stale_pick",
        "label.save",
        "label.saved",
        "label.leave",
        "word.plant",
    ),
    "turns": ("line.refused", "line.outage", "line.cant_answer", "label.not_saved"),
    "photos": (
        "photo.",
        "line.photo_offer",
        "line.one_photo",
        "line.stale_photo",
        "line.ask_photo",
        "line.not_a_photo",
        "line.file_failed",
        "label.diagnose",
        "label.ask_photo",
    ),
    "suggestions": (
        "sug.",
        "fact.",
        "verb.",
        "potsize.",
        "material.",
        "medium.",
        "symptom.",
        "line.suggestion_done",
        "line.suggestion_failed",
        "line.admin_only",
        "label.confirm",
        "label.dismiss",
    ),
}
UNREACHABLE: dict[str, str] = {}  # key -> why a walk cannot draw it


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> set[str]:
    """The keys of the chat catalog drawn in Ukrainian since the test began."""
    drawn: set[str] = set()
    plain, plural = Catalog.t, Catalog.n

    def one(self: Catalog, lang: Language, key: str, /, **params: object) -> str:
        if lang is Language.uk and self.name == COPY.name:
            drawn.add(key)
        return plain(self, lang, key, **params)

    def many(self: Catalog, lang: Language, key: str, count: int, /, **params: object) -> str:
        if lang is Language.uk and self.name == COPY.name:
            drawn.add(key)
        return plural(self, lang, key, count, **params)

    monkeypatch.setattr(Catalog, "t", one)
    monkeypatch.setattr(Catalog, "n", many)
    return drawn


def assert_drawn(drawn: set[str], area: str) -> None:
    """The area drew every key it claims, except those another area claims by name."""
    elsewhere = tuple(p for other, ps in CLAIMS.items() if other != area for p in ps)
    claimed = {
        k
        for k in COPY.keys()  # noqa: SIM118 (a Catalog is not a mapping)
        if k.startswith(CLAIMS[area]) and not k.startswith(elsewhere)
    }
    missing = sorted(claimed - drawn - set(UNREACHABLE))
    assert not missing, missing


def newest(kit: ChatKit, user: int = ADMIN) -> Any:
    return kit.bot_messages(user)[-1]


def shown(kit: ChatKit, message: Any, user: int = ADMIN) -> Any:
    """The message as it is now (edited in place)."""
    return next(m for m in kit.bot_messages(user) if m.message_id == message.message_id)


async def test_routing_area(ukit: ChatKit, seen: set[str]) -> None:
    kit = ukit
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    header = newest(kit)
    kit.h.ai.arrange.script(Route.chat, ok("Відповідь моделі."))
    await kit.say(ADMIN, "що з нею?")
    answer = newest(kit)
    await kit.tap(ADMIN, answer, t("label.save"))
    assert t("label.saved") in [b.text for b in kit.buttons_of(shown(kit, answer))]
    await kit.tap(ADMIN, header, t("label.leave"))
    assert shown(kit, header).text == t("line.left", name="Monstera")
    # a plant that is gone by the time its header is left
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("basil")).pack())
    gone = newest(kit)
    await kit.h.world.services.inventory.purge(kit.actor("alex", Role.admin), kit.plant("basil"))
    await kit.tap(ADMIN, gone, t("label.leave"))
    assert shown(kit, gone).text == t("line.left", name=t("word.plant"))
    # no plant chosen: the router is unsure, so the member picks (or says it is about none)
    kit.h.ai.arrange.script(
        Route.router, ok(RouterOutput(choice="ask", plant_number=None)), repeat=True
    )
    await kit.say(ADMIN, "first question")
    old = newest(kit)
    await kit.say(ADMIN, "second question")
    pick = newest(kit)
    assert t("label.general") in [b.text for b in kit.buttons_of(pick)]
    await kit.tap(ADMIN, old, "Fern")
    assert shown(kit, old).text == t("line.stale_pick")
    kit.h.ai.arrange.script(Route.chat, ok("Добре."))
    first_plant = next(b.text for b in kit.buttons_of(pick) if b.text != t("label.general"))
    await kit.tap(ADMIN, pick, first_plant)
    assert any(
        m.text.startswith(t("line.about", name=first_plant)) for m in kit.bot_messages(ADMIN)
    )
    assert t("line.pick") in pick.text
    assert_drawn(seen, "routing")


async def test_turns_area(ukit: ChatKit, seen: set[str]) -> None:
    kit = ukit
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("basil")).pack())
    kit.script = [
        TextDelta(kind="delta", text="partial"),
        TurnRefused(kind="refused", refusal_category=None),
    ]
    await kit.say(ADMIN, "hi")
    assert newest(kit).text == t("line.refused")
    kit.h.ai.arrange.unavailable()
    await kit.say(ADMIN, "hi again")
    assert newest(kit).text == t("line.outage")
    kit.h.ai.arrange.unavailable(False)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    kit.script = [
        TurnFinal(
            kind="final",
            conversation_id=ConversationId(1),
            message_id=ChatMessageId(999),  # the Chat fake never stored it
            plant_id=kit.plant("monstera"),
            text="Відповідь.",
            correction_appended=False,
            served_model="claude-sonnet-5-5",
            fallback_served=False,
            session_ended=False,
            suggestions=(),
        )
    ]
    await kit.say(ADMIN, "hello")
    await kit.tap(ADMIN, newest(kit), t("label.save"))
    assert [b.text for b in kit.buttons_of(newest(kit))] == [t("label.not_saved")]
    for error in (ValidationFailed("text", "empty"), PermissionDenied("turn", ActorKind.none)):

        async def failing(request: Any, actor: Any, error: Exception = error) -> Any:
            raise error
            yield  # makes it an async generator

        kit.h.ai.chat.turn = failing  # type: ignore[method-assign]
        await kit.say(ADMIN, "hello")
        assert newest(kit).text == t("line.cant_answer")
    assert_drawn(seen, "turns")


async def test_photos_area(ukit: ChatKit, seen: set[str]) -> None:
    kit = ukit
    h = kit.h
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    h.session.photo(ADMIN)
    await kit.settle()
    offer = newest(kit)
    assert offer.text == t("line.photo_offer", name="Monstera")
    await kit.tap(ADMIN, offer, t("label.diagnose"))
    assert shown(kit, offer).text == t("photo.diagnosing", name="Monstera")
    # an album: the first photo is used, with a question of its own as the caption
    h.session.album(ADMIN, 2, caption="що це?")
    await kit.settle()
    h.ai.arrange.script(Route.chat, ok("Це бруньки."))
    await kit.tap(ADMIN, newest(kit), t("label.ask_photo"))
    # a photo with no caption: the next text is the question
    h.session.photo(ADMIN)
    await kit.settle()
    plain = newest(kit)
    await kit.tap(ADMIN, plain, t("label.ask_photo"))
    assert shown(kit, plain).text == t("line.ask_photo")
    # Telegram will not hand a photo over, and a file that is no image
    h.session.photo(ADMIN)
    await kit.settle()
    big = newest(kit)
    h.session.script_error(GetFile, bad_request("Bad Request: file is too big"))
    await kit.tap(ADMIN, big, t("label.ask_photo"))
    assert shown(kit, big).text == t("line.file_failed")
    h.session.photo(ADMIN)
    await kit.settle()
    odd = newest(kit)
    photos = h.world.services.photos

    async def not_an_image(*args: Any, **kwargs: Any) -> Any:
        raise ValidationFailed("photo", "not_an_image")

    real_add = photos.add
    photos.add = not_an_image  # type: ignore[method-assign]
    await kit.tap(ADMIN, odd, t("label.ask_photo"))
    photos.add = real_add  # type: ignore[method-assign]
    assert shown(kit, odd).text == t("line.not_a_photo")
    # an offer left for half an hour is out of date
    h.session.photo(ADMIN)
    await kit.settle()
    late = newest(kit)
    h.clock.advance(timedelta(minutes=31))
    await kit.tap(ADMIN, late, t("label.diagnose"))
    assert shown(kit, late).text == t("line.stale_photo")
    assert_drawn(seen, "photos")


async def test_suggestions_area(ukit: ChatKit, seen: set[str]) -> None:
    kit = ukit
    h = kit.h
    await members_in_ukrainian(h, HELPER)
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    # a status that changes nothing is refused, and the card says so
    unchanged = suggestion(
        SuggestionKind.status,
        payload=StatusPayload(status=PlantStatus.healthy, reason="усе гаразд"),
    )
    await propose(kit, "alex", "monstera", unchanged, ADMIN)
    card = newest(kit)
    await kit.tap(ADMIN, card, t("label.confirm"))
    assert t("line.suggestion_failed") in shown(kit, card).text
    # a card that was handled elsewhere: an old button says so
    await kit.tap(ADMIN, shown(kit, card), t("label.dismiss"))
    old = next(b.callback_data for b in kit.buttons_of(card) if b.text == t("label.confirm"))
    await kit.press(ADMIN, old or "", card.message_id)
    assert shown(kit, card).text == t("line.suggestion_done")
    # a helper cannot confirm a fact
    await kit.open_home(HELPER)
    await kit.press(HELPER, AskCb(plant_id=kit.plant("monstera")).pack())
    await propose(
        kit,
        "anna",
        "monstera",
        suggestion(SuggestionKind.plant_fact, payload=PlantFactPayload(drainage=Drainage.no)),
        HELPER,
    )
    assert t("line.admin_only") in newest(kit, HELPER).text
    # every phrase, verb and word a card can use
    today = h.clock.now().date()
    facts: tuple[dict[str, Any], ...] = (
        *({"drainage": d} for d in Drainage),
        {"saucer": True},
        {"saucer": False},
        {"near_radiator": True},
        {"near_radiator": False},
        {"rain_exposed": True},
        {"rain_exposed": False},
        *({"pot_size": s} for s in PotSize),
        {"pot_diameter_cm": 21.5},
        *({"pot_material": m} for m in PotMaterial),
        *({"medium": m} for m in GrowingMedium),
        {"canopy_width_m": 0.6},
        {},
    )
    payloads: list[Any] = [
        suggestion(SuggestionKind.plant_fact, payload=PlantFactPayload(**fact)) for fact in facts
    ]
    payloads += [
        suggestion(
            SuggestionKind.care_entry,
            payload=CareEntryPayload(care_kind=kind, happened_on=today, note=None),
        )
        for kind in CareKind
    ]
    payloads += [
        suggestion(SuggestionKind.symptom, payload=SymptomPayload(symptom=s, note=None))
        for s in SymptomKind
    ]
    payloads += [
        suggestion(SuggestionKind.status, payload=StatusPayload(status=s, reason="тому що"))
        for s in PlantStatus
    ]
    latin: list[str] = []
    for update in payloads:
        await propose(kit, "alex", "monstera", update, ADMIN)
        card = newest(kit)
        latin += await sweep(kit, card)
        await kit.tap(ADMIN, card, t("label.dismiss"))  # one card waits at a time
    assert not latin
    # and a fact the admin confirms
    await propose(
        kit,
        "alex",
        "monstera",
        suggestion(SuggestionKind.plant_fact, payload=PlantFactPayload(pot_diameter_cm=30.0)),
        ADMIN,
    )
    fact = newest(kit)
    await kit.tap(ADMIN, fact, t("label.confirm"))
    assert shown(kit, fact).text == t("sug.updated", phrase=t("fact.pot_diameter", value="30"))
    assert_drawn(seen, "suggestions")


def test_every_chat_key_is_claimed_by_an_area_or_listed_as_unreachable() -> None:
    claimed = tuple(prefix for prefixes in CLAIMS.values() for prefix in prefixes)
    keys = list(COPY.keys())
    stray = [k for k in keys if k not in UNREACHABLE and not k.startswith(claimed)]
    assert not stray, stray
    assert set(UNREACHABLE) <= set(keys)
    assert all(any(k.startswith(prefix) for k in keys) for prefix in claimed)
