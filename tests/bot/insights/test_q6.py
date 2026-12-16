"""QA round 6 regressions of the insights screens."""

from __future__ import annotations

import re
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from plantnurse.bot.insights.art_settings import ArtParams, asset_label
from plantnurse.bot.insights.callbacks import ArtAct, ArtCb
from plantnurse.bot.insights.copy import COPY
from plantnurse.bot.insights.health_report import ReportParams
from plantnurse.bot.insights.light import LightScreen
from plantnurse.bot.insights.stats import StatsParams
from plantnurse.domain.actor import member_actor
from plantnurse.domain.art import UI_ASSETS, ArtLibrary
from plantnurse.domain.enums import HeightSource, Language, LightBand, StatusSource
from plantnurse.domain.ids import PlantId
from tests.bot.insights.conftest import ADMIN, ALL, Harness, labels, open_screen, press
from tests.bot.insights.scenes import report, script_report
from tests.bot.insights.test_card import MONSTERA, arrange_suggestion, open_card
from tests.bot.insights.test_stats import PELARGONIUM, fixture_ledger

LATIN = re.compile("[A-Za-z]")


@pytest.mark.parametrize("lang", list(Language))
def test_every_interface_picture_has_a_catalog_label(lang: Language) -> None:
    for area, name in UI_ASSETS:
        label = asset_label(f"ui:{area}.{name}", lang)
        assert label != f"ui {area}.{name}" and "ui:" not in label and "." not in label
        if lang is Language.uk:
            assert not LATIN.search(label), label


def test_ukrainian_counts_agree_with_the_number() -> None:
    uk = Language.uk
    assert "1 чекає на" in COPY.n(uk, "art.pending", 1)
    assert "21 чекає на" in COPY.n(uk, "art.pending", 21)
    assert "2 чекають" in COPY.n(uk, "art.pending", 2)
    assert "5 чекають" in COPY.n(uk, "art.pending", 5)
    assert "до 1 нової картинки" in COPY.n(uk, "art.confirm_generate", 1)
    assert "до 3 нових картинок" in COPY.n(uk, "art.confirm_generate", 3)
    assert "1 картинку. Вона чекає" in COPY.n(uk, "art.generated", 1)
    assert "2 картинки. Вони чекають" in COPY.n(uk, "art.generated", 2)
    assert "5 картинок. Вони чекають" in COPY.n(uk, "art.generated", 5)
    assert "1 picture. It waits" in COPY.n(Language.en, "art.generated", 1)
    assert "3 pictures. They wait" in COPY.n(Language.en, "art.generated", 3)


@pytest.fixture
async def keyed(make_harness: Callable[..., Any]) -> Harness:
    h: Harness = await make_harness(subpackages=ALL, meta_api_key="test-key-not-real")
    return h


async def test_regenerate_at_the_cap_is_hidden_and_a_crafted_tap_rejects_nothing(
    keyed: Harness,
) -> None:
    art: Any = keyed.app.container.get(ArtLibrary)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    await keyed.tap_and_pump(ADMIN, "Generate missing")
    await keyed.tap_and_pump(ADMIN, "Yes, spend the credit")
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    assert any("Regenerate this one" in x for x in labels(keyed, ADMIN))
    pending = await art.pending()
    art.arrange.cap((await art.usage()).generated)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    assert not any("Regenerate" in x for x in labels(keyed, ADMIN))
    data = ArtCb(act=ArtAct.regenerate_ok, asset_id=int(pending[0].asset.asset_id)).pack()
    await press(keyed, ADMIN, data)
    assert len(await art.pending()) == len(pending)  # a refusal changes nothing
    assert "limit is reached" in keyed.screen(ADMIN).text


async def test_the_report_has_no_trend_count_line_to_disagree_with_its_headline(
    ih: Harness,
) -> None:
    full = report(ih)
    script_report(ih, full.model_copy(update={"plants": full.plants[:1]}))  # as after a purge
    await open_screen(ih, ADMIN, "ir", ReportParams())
    lines = ih.screen(ADMIN).text.splitlines()
    assert not [x for x in lines if re.match(r"^(📈|▫️|📉) \d", x)]
    assert full.headline.split(":")[0] in ih.screen(ADMIN).text


@pytest.mark.parametrize(
    ("source", "estimate"),
    [(HeightSource.entered, False), (HeightSource.preset, False), (HeightSource.default, True)],
)
async def test_only_a_default_height_is_called_an_estimate(
    source: HeightSource, estimate: bool
) -> None:
    async def species_get(key: str) -> Any:
        return SimpleNamespace(light_class=None, sun_tolerance=None, reviewed=True)

    async def light_verdict(plant_id: Any, light_class: Any, sun_tolerance: Any) -> Any:
        return SimpleNamespace(
            band=LightBand.good, scorch_risk=False, growing_season_dli=5.0, height_source=source
        )

    deps = SimpleNamespace(
        species=SimpleNamespace(get=species_get),
        light=SimpleNamespace(light_verdict=light_verdict),
    )
    ctx = SimpleNamespace(deps=deps, lang=Language.en)
    plant = SimpleNamespace(
        id="p1", species_key="fern", nickname="Fern", placement=SimpleNamespace(canopy_height_m=0.9)
    )
    lines = await LightScreen._verdict(ctx, plant)  # type: ignore[arg-type]
    assert ("nobody entered it" in "\n".join(lines)) is estimate


async def test_an_archived_plants_cost_keeps_its_name(ih: Harness) -> None:
    await fixture_ledger(ih)
    await ih.world.services.inventory.archive(await ih.world.admin(), PlantId(PELARGONIUM))
    await open_screen(ih, ADMIN, "is", StatsParams())
    assert "Pelargonium: " in ih.screen(ADMIN).text
    assert "Removed plant" not in ih.screen(ADMIN).text


async def test_an_upgrade_tapped_by_a_ukrainian_admin_stores_the_english_text(ih: Harness) -> None:
    await arrange_suggestion(ih)
    advisor = ih.world.advisor
    composed = advisor.upgrade_suggestion

    async def by_language(plant_id: PlantId, *, lang: Language = Language.en) -> Any:
        found = await composed(plant_id, lang=lang)
        return None if found is None else found.model_copy(update={"text": f"text in {lang.value}"})

    advisor.upgrade_suggestion = by_language  # type: ignore[method-assign]
    member = await ih.world.services.users.member_by_telegram_id(ADMIN)
    assert member is not None
    await ih.world.services.users.set_language(member_actor(member.id, member.role), Language.uk)
    await open_card(ih, ADMIN, MONSTERA)
    button = COPY.t(Language.uk, "upgrade.label")
    data = next(b.callback_data for b in ih.buttons(ADMIN) if b.text == button)
    assert data is not None
    await press(ih, ADMIN, data)
    (latest,) = (await ih.world.services.health.status_history(PlantId(MONSTERA)))[:1]
    assert latest.reason == "text in en" and latest.source is StatusSource.suggestion
