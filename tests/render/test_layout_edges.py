"""Acceptance 4 and 7: edge cases lay out without overflow or overlap (asserted on the layout spec), and
the light words are exactly the four verdicts with scorch as a separate warning."""

from __future__ import annotations

from datetime import timedelta

import pytest

from plantnurse.domain.enums import (
    CareKind,
    LightBand,
    PlantStatus,
    StandingRiskKind,
    UnavailableReason,
)
from plantnurse.domain.render import (
    CareTick,
    LastWatering,
    LightSummary,
    SpeciesLabel,
    StatusMark,
    TimelinePhoto,
)
from plantnurse.render import theme
from plantnurse.render.card import PANEL_BOX, build_plant_card
from plantnurse.render.chart import build_sun_chart
from plantnurse.render.layout import clean_text
from plantnurse.render.roommap import MARKER_R, build_room_map
from plantnurse.render.timeline import build_health_timeline
from tests.render import factories as f

FORTY = "Extraordinarily Long Plant Nick Name!!"  # 38+ characters, one long word group


def test_forty_character_name_fits_the_card() -> None:
    name = "Bartholomew the Fifth of Windowsill Lane!"
    assert len(name) >= 40
    spec = build_plant_card(f.card(nickname=name))
    assert spec.problems() == []
    drawn = " ".join(t.text for t in spec.texts if t.role == "name")
    assert drawn.replace("…", "").split()[0] == "Bartholomew"
    assert all(t.box.y1 <= PANEL_BOX.y1 for t in spec.texts if t.role != "status")


def test_a_name_without_spaces_is_still_contained() -> None:
    spec = build_plant_card(f.card(nickname="W" * 40))
    assert spec.problems() == []


def test_card_without_photo_draws_the_placeholder() -> None:
    spec = build_plant_card(f.card())
    assert [s.ref.type for s in spec.slots if s.role == "photo"] == ["placeholder"]
    assert spec.of_role("placeholder")
    assert spec.problems() == []


def test_unknown_species_card() -> None:
    spec = build_plant_card(
        f.card(
            species=SpeciesLabel(name=None, state="not_identified"),
            light=LightSummary(band=None, no_species=True),
        )
    )
    texts = [t.text for t in spec.texts]
    assert "Species not identified" in texts
    assert theme.NEEDS_SPECIES_TEXT in texts
    assert spec.problems() == []


def test_five_risks_show_three_and_the_rest_as_a_count() -> None:
    spec = build_plant_card(f.card(risks=tuple(f.ALL_RISKS[:5]), nickname=FORTY))
    chips = [t.text for t in spec.texts if t.role == "risk"]
    assert chips == [
        theme.RISK_LABEL[StandingRiskKind.no_drainage],
        theme.RISK_LABEL[StandingRiskKind.pot_too_large],
        theme.RISK_LABEL[StandingRiskKind.too_dark],
        "+2 more",
    ]
    assert spec.problems() == []
    assert all(t.box.y1 <= PANEL_BOX.y1 for t in spec.texts if t.role != "status")


def test_worst_case_card_stays_inside_the_panel() -> None:
    spec = build_plant_card(
        f.card(
            nickname="Wilhelmina of the Seven Windows and Other Plants",
            risks=tuple(f.ALL_RISKS),
            light=LightSummary(band=LightBand.very_bright, scorch=True),
            status=PlantStatus.critical,
        )
    )
    assert spec.problems() == []
    assert all(t.box.y1 <= PANEL_BOX.y1 for t in spec.texts if t.role != "status")


@pytest.mark.parametrize("reason", list(UnavailableReason))
def test_card_with_light_not_available(reason: UnavailableReason) -> None:
    spec = build_plant_card(f.card(light=LightSummary(band=None, unavailable=reason)))
    assert theme.UNAVAILABLE_TEXT[reason] in [t.text for t in spec.texts]
    assert spec.problems() == []


def test_room_with_no_windows() -> None:
    spec = build_room_map(f.room(plants=(f.plant(1),)))
    assert spec.problems() == []
    assert not [i for i in spec.items if getattr(i, "role", "").startswith("window:")]
    assert "No windows entered" in [t.text for t in spec.texts]


@pytest.mark.parametrize("spread", [True, False])
def test_thirty_plants_in_one_room_never_overlap(spread: bool) -> None:
    plants = tuple(
        f.plant(
            n,
            x=0.4 + (n % 6) * 0.7 if spread else 2.5,
            y=0.5 + (n // 6) * 0.6 if spread else 2.0,
            band=list(LightBand)[n % 4],
            name=f"A rather long plant name number {n}",
            scorch=n % 7 == 0,
        )
        for n in range(1, 31)
    )
    spec = build_room_map(
        f.room(plants=plants, windows=(f.window(),), sun_path=f.sun((90, 5), (180, 20), (270, 5)))
    )
    assert spec.problems() == []
    markers = [i for i in spec.of_role("marker")]
    assert len(markers) == 30
    centres = [m.box.center for m in markers]  # type: ignore[union-attr]
    for i, a in enumerate(centres):
        for b in centres[i + 1 :]:
            assert ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 >= 2 * MARKER_R - 0.5


def test_thirty_plants_some_without_position() -> None:
    plants = tuple(
        f.plant(n, x=None if n % 3 == 0 else 1.0 + n / 10, y=None if n % 3 == 0 else 1.0)
        for n in range(1, 31)
    )
    spec = build_room_map(f.room(plants=plants))
    assert spec.problems() == []
    assert "Position not set" in [t.text for t in spec.texts]


def test_more_plants_than_legend_slots_say_how_many_more() -> None:
    spec = build_room_map(f.room(plants=tuple(f.plant(n, x=1 + n / 20, y=1) for n in range(1, 41))))
    assert spec.problems() == []
    assert any(t.text.startswith("+") and t.text.endswith(" more") for t in spec.texts)


def test_chart_with_all_zero_light() -> None:
    spec = build_sun_chart(f.chart(months=f.months([0.0] * 12, [0.0] * 12, [0.0] * 12)))
    assert spec.problems() == []
    assert not spec.of_role("bar") and not spec.of_role("bar_season")


def test_timeline_edge_cases() -> None:
    day = f.TODAY
    full = f.timeline(
        photos=tuple(
            TimelinePhoto(on=day - timedelta(days=i * 9), photo=f.photo(i + 1))
            for i in range(8, -1, -1)
        ),
        care_ticks=tuple(
            CareTick(on=day - timedelta(days=i), kind=k) for i, k in enumerate(CareKind)
        ),
        status_changes=(
            StatusMark(on=day - timedelta(days=60), status=PlantStatus.stressed),
            StatusMark(on=day - timedelta(days=59), status=PlantStatus.critical),
            StatusMark(on=day, status=PlantStatus.healthy),
        ),
        nickname=FORTY,
    )
    for spec in (build_health_timeline(full), build_health_timeline(f.timeline())):
        assert spec.problems() == []
    assert "No photos in this period" in [t.text for t in build_health_timeline(f.timeline()).texts]
    assert "No care logged in this period" in [
        t.text for t in build_health_timeline(f.timeline()).texts
    ]
    one_day = f.timeline(start_on=day, end_on=day)
    assert build_health_timeline(one_day).problems() == []


# -- acceptance 7: the light words ----------------------------------------------------------------


@pytest.mark.parametrize("band", list(LightBand))
def test_the_light_line_uses_exactly_the_verdict_word(band: LightBand) -> None:
    spec = build_plant_card(f.card(light=LightSummary(band=band)))
    (line,) = [t.text for t in spec.texts if t.role == "light"]
    assert line == f"Light: {theme.VERDICT_WORD[band]} (estimate)"


def test_only_four_verdict_words_exist() -> None:
    assert set(theme.VERDICT_WORD.values()) == {"too dark", "low", "good", "very bright"}


@pytest.mark.parametrize("band", list(LightBand))
def test_scorch_is_a_separate_warning_never_a_fifth_band(band: LightBand) -> None:
    plain = build_plant_card(f.card(light=LightSummary(band=band)))
    hot = build_plant_card(f.card(light=LightSummary(band=band, scorch=True)))
    assert not [t for t in plain.texts if t.role == "scorch"]
    assert [t.text for t in hot.texts if t.role == "scorch"] == ["Scorch risk"]
    assert [t.text for t in hot.texts if t.role == "light"] == [
        t.text for t in plain.texts if t.role == "light"
    ]
    assert hot.problems() == []


# QA L1 bug 1: raqm cannot measure a newline or control character; they are drawn as spaces.
BAD_CHARS = ["\n", "\r", "\x1c", "\x1d", "\x1e", "\x85", chr(0x2029), "\t", "\x00"]


@pytest.mark.parametrize("ch", BAD_CHARS)
def test_control_characters_in_any_name_still_lay_out(ch: str) -> None:
    name = f"a{ch}b"
    specs = [
        build_plant_card(
            f.card(
                nickname=name,
                species=SpeciesLabel(name=name, state="estimate"),
                room_name=name,
                last_watering=LastWatering(on=f.TODAY, member_name=name, reported=False),
            )
        ),
        build_room_map(
            f.room(
                name=name,
                windows=(f.window(),),
                plants=(f.plant(1, name=name), f.plant(2, None, None, name=name)),
            )
        ),
        build_sun_chart(f.chart(nickname=name)),
        build_health_timeline(f.timeline(nickname=name)),
    ]
    for spec in specs:
        assert spec.problems() == []
        assert not any(c in t.text for t in spec.texts for c in BAD_CHARS)
        assert any("a b" in t.text for t in spec.texts)


def test_clean_text_leaves_ordinary_names_alone() -> None:
    assert clean_text("Monstera 'Thai' - u 🌿") == "Monstera 'Thai' - u 🌿"
