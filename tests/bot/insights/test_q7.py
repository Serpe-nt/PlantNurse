"""QA round 7 regressions of the insights screens."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from plantnurse.bot.insights.art_settings import ArtParams
from plantnurse.bot.insights.callbacks import ArtAct, ArtCb
from plantnurse.bot.insights.copy import COPY
from plantnurse.bot.insights.health_report import ReportParams
from plantnurse.bot.insights.help import HelpParams, HelpTopic
from plantnurse.bot.insights.history import entry_parts
from plantnurse.bot.insights.stats import count
from plantnurse.domain.actor import member_actor
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.enums import (
    CheckKind,
    Language,
    ReadingLevel,
    ReadingMeaning,
    Role,
)
from plantnurse.domain.ids import MemberId, PlantId, ReadingId
from plantnurse.domain.services import PlantFactsUpdate, Reading
from tests.bot.insights.conftest import ADMIN, ALL, Harness, labels, open_screen, press
from tests.bot.insights.scenes import report, script_report


@pytest.fixture
async def keyed(make_harness: Callable[..., Any]) -> Harness:
    h: Harness = await make_harness(subpackages=ALL, meta_api_key="test-key-not-real")
    return h


def library(h: Harness) -> Any:
    return h.app.container.get(ArtLibrary)


async def generated(h: Harness) -> Any:
    art = library(h)
    await open_screen(h, ADMIN, "ia", ArtParams())
    await h.tap_and_pump(ADMIN, "Generate missing")
    await h.tap_and_pump(ADMIN, "Yes, spend the credit")
    await open_screen(h, ADMIN, "ia", ArtParams())
    return art


async def regenerate_first(h: Harness) -> tuple[Any, list[Any]]:
    art = await generated(h)
    pending = list(await art.pending())
    await h.tap_and_pump(ADMIN, "Regenerate this one")
    await h.tap_and_pump(ADMIN, "Yes, spend the credit")
    return art, pending


async def test_a_regenerate_during_a_run_refuses_and_keeps_the_picture(keyed: Harness) -> None:
    art = await generated(keyed)
    pending = list(await art.pending())
    art.arrange.running(True)
    await keyed.tap_and_pump(ADMIN, "Regenerate this one")
    await keyed.tap_and_pump(ADMIN, "Yes, spend the credit")
    assert "already under way" in keyed.screen(ADMIN).text
    assert [p.asset.asset_id for p in await art.pending()] == [p.asset.asset_id for p in pending]
    assert all(p.path.exists() for p in await art.pending())


async def test_a_stale_regenerate_confirm_during_a_run_rejects_nothing(keyed: Harness) -> None:
    art = await generated(keyed)
    first = (await art.pending())[0]
    art.arrange.running(True)
    data = ArtCb(act=ArtAct.regenerate_ok, asset_id=int(first.asset.asset_id)).pack()
    await press(keyed, ADMIN, data)
    assert first.asset.asset_id in [p.asset.asset_id for p in await art.pending()]


async def test_a_regenerate_that_works_still_replaces_the_waiting_picture(keyed: Harness) -> None:
    art, before = await regenerate_first(keyed)
    assert "A new picture was generated" in keyed.screen(ADMIN).text
    after = {p.asset.key: p.asset.version for p in await art.pending()}
    assert after[before[0].asset.key] == before[0].asset.version + 1


async def test_a_regenerate_the_provider_cannot_draw_does_not_claim_a_new_picture(
    keyed: Harness,
) -> None:
    art = await generated(keyed)
    pending = list(await art.pending())
    art.arrange.script_provider("empty", "empty")
    await keyed.tap_and_pump(ADMIN, "Regenerate this one")
    await keyed.tap_and_pump(ADMIN, "Yes, spend the credit")
    text = keyed.screen(ADMIN).text
    assert "No new picture could be made" in text and "A new picture was generated" not in text
    assert len(await art.pending()) == len(pending) - 1  # the old one was rejected


async def test_a_missing_pending_file_does_not_break_the_art_screen(keyed: Harness) -> None:
    art = await generated(keyed)
    first = (await art.pending())[0]
    first.path.unlink()
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    text = keyed.screen(ADMIN).text
    assert "file is missing" in text and "Something went wrong" not in text
    shown = labels(keyed, ADMIN)
    assert any("Reject" in x for x in shown) and any("Turn art" in x for x in shown)
    await keyed.tap_and_pump(ADMIN, "Reject")
    assert first.asset.asset_id not in [p.asset.asset_id for p in await art.pending()]


async def test_generate_is_not_offered_when_it_would_be_refused(keyed: Harness) -> None:
    art = library(keyed)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    assert any("Generate missing" in x for x in labels(keyed, ADMIN))
    art.arrange.cap((await art.usage()).generated)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    assert not any("Generate missing" in x for x in labels(keyed, ADMIN))
    art.arrange.cap(500)
    art.arrange.art_on(False)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    assert not any("Generate missing" in x for x in labels(keyed, ADMIN))


async def test_the_ukrainian_confirmation_prices_a_picture_with_a_decimal_comma(
    keyed: Harness,
) -> None:
    member = await keyed.world.services.users.member_by_telegram_id(ADMIN)
    assert member is not None
    await keyed.world.services.users.set_language(member_actor(member.id, member.role), Language.uk)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    await keyed.tap_and_pump(ADMIN, COPY.t(Language.uk, "art.generate", n=1).split(" (")[0])
    text = keyed.screen(ADMIN).text
    assert "$0,01" in text and "$0.01" not in text


async def test_a_generate_run_that_made_nothing_says_why(keyed: Harness) -> None:
    library(keyed).arrange.script_provider(*["error"] * 12)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    await keyed.tap_and_pump(ADMIN, "Generate missing")
    await keyed.tap_and_pump(ADMIN, "Yes, spend the credit")
    text = keyed.screen(ADMIN).text
    assert "No pictures were made" in text and "kept failing" in text
    assert "wait for your decision" not in text.split("Pictures generated")[0]


async def test_a_generate_run_stopped_at_the_cap_says_so(keyed: Harness) -> None:
    art = library(keyed)
    art.arrange.cap(2)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    await keyed.tap_and_pump(ADMIN, "Generate missing")
    await keyed.tap_and_pump(ADMIN, "Yes, spend the credit")
    text = keyed.screen(ADMIN).text
    assert "Generated 2 pictures" in text and "limit was reached" in text


def test_the_new_art_notices_have_every_plural_form() -> None:
    assert COPY.n(Language.en, "art.failed", 1) == "1 picture could not be made."
    assert "1 картинку" in COPY.n(Language.uk, "art.failed", 1)
    assert "3 картинки" in COPY.n(Language.uk, "art.failed", 3)
    assert "5 картинок" in COPY.n(Language.uk, "art.failed", 5)


async def test_help_names_species_and_shows_the_art_disclosure(ih: Harness) -> None:
    text = (await help_data(ih)).replace("&#x27;", "'")
    assert "Species names and scenery descriptions are sent to Meta" in text
    library(ih).arrange.art_on(False)
    text = await help_data(ih)
    assert "Species names and scenery prompts go to Meta only while art is on" in text
    assert "sent to Meta to generate" not in text


async def help_data(h: Harness) -> str:
    await open_screen(h, ADMIN, "it", HelpParams(topic=HelpTopic.data))
    return h.screen(ADMIN).text


def test_english_counts_of_one_are_singular() -> None:
    assert COPY.n(Language.en, "calls", 1) == "1 call"
    assert COPY.n(Language.en, "calls_of", 1) == "1 call"
    assert COPY.n(Language.en, "calls_unknown", 1) == "1 call had an unknown price."
    assert COPY.n(Language.en, "calls", 2) == "2 calls"


@pytest.mark.parametrize("lang", list(Language))
def test_stats_figures_have_no_thousands_separator(lang: Language) -> None:
    assert count(1234567, lang) == "1234567"


async def test_the_report_shows_the_name_it_was_built_with(ih: Harness) -> None:
    built = report(ih)
    script_report(ih, built)
    admin = member_actor(MemberId(ih.ids["alex"]), Role.admin)
    await ih.world.services.inventory.update_facts(
        admin, PlantId(ih.ids["monstera"]), PlantFactsUpdate(nickname="Renamed Fig")
    )
    await open_screen(ih, ADMIN, "ir", ReportParams())
    text = ih.screen(ADMIN).text
    assert "Monstera" in text and "Renamed Fig" not in text


@pytest.mark.parametrize(
    ("check", "level", "lang", "word", "absent"),
    [
        (CheckKind.reservoir, ReadingLevel.low, Language.uk, "резервуара", "ґрунт"),
        (CheckKind.bark_weight, ReadingLevel.light_silvery, Language.uk, "коріння", "ґрунт"),
        (CheckKind.reservoir, ReadingLevel.low, Language.en, "Reservoir check", "Soil"),
        (CheckKind.bark_weight, ReadingLevel.light_silvery, Language.en, "Pot and roots", "Soil"),
        (CheckKind.top_2cm, ReadingLevel.dry, Language.en, "Soil check", "Reservoir"),
        (CheckKind.finger_depth, ReadingLevel.dry, Language.uk, "ґрунту", "резервуара"),
    ],
)
async def test_a_reading_is_named_by_its_own_check(
    check: CheckKind, level: ReadingLevel, lang: Language, word: str, absent: str
) -> None:
    at = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    reading = Reading(
        id=ReadingId(1),
        plant_id=PlantId(1),
        check_kind=check,
        level=level,
        meaning=ReadingMeaning.ready,
        meter_value=None,
        happened_at=at,
        recorded_at=at,
        member_id=MemberId(1),
        recorded_by=MemberId(1),
        occurrence_id=None,
        voided_at=None,
        voided_by=None,
        void_reason=None,
    )

    async def member(_id: Any) -> Any:
        return SimpleNamespace(display_name="Anna")

    async def wording(*_a: Any, **_k: Any) -> Any:
        return None

    deps = SimpleNamespace(
        users=SimpleNamespace(member=member), care_advisor=SimpleNamespace(check_wording=wording)
    )
    what, _text = await entry_parts(deps, PlantId(1), (at, "read", reading), "Europe/Kyiv", lang)  # type: ignore[arg-type]
    assert word in what and absent not in what
