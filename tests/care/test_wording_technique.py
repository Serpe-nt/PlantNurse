# ruff: noqa: RUF001  (the normative strings of care-advisor.md use en dashes)
"""Check wording (section 4) and watering technique (section 3), against the contract's own strings."""

from __future__ import annotations

from typing import Any

import pytest

from plantnurse.domain.care_advisor import CheckWording
from plantnurse.domain.enums import (
    CheckKind,
    Drainage,
    GrowingMedium,
    IssueKey,
    PestType,
    PotSize,
    ReadingLevel,
    ReadingMeaning,
    WateringMethod,
    WateringSensitivity,
)
from tests.care.conftest import CareWorld

S = WateringSensitivity
M = GrowingMedium
L = ReadingLevel
R = ReadingMeaning
WET = (L.wet, R.veto, "Wet", "Not yet: wet")

# (medium, class) -> kind, short, question, answers (level, meaning, label, not_yet_label)
TABLE = {
    (M.soil, S.moisture_loving): (
        CheckKind.top_2cm, "Top 2 cm", "How does the top 2 cm of soil feel?",
        [(L.dry, R.ready, "Dry", None), (L.still_moist, R.not_ready, "Still moist", "Not yet: still moist"), WET],
    ),
    (M.soil, S.average): (
        CheckKind.finger_depth, "A finger deep",
        "How does the soil feel a finger deep (the top third of the pot)?",
        [(L.dry, R.ready, "Dry", None), (L.moist, R.not_ready, "Moist", "Not yet: moist"), WET],
    ),
    (M.soil, S.drought_tolerant): (
        CheckKind.whole_pot, "Whole pot", "Is the soil dry all the way to the bottom of the pot?",
        [
            (L.dry_through, R.ready, "Dry through", None),
            (L.moist_below, R.not_ready, "Moist below", "Not yet: moist below"),
            WET,
        ],
    ),
    (M.bark, S.average): (
        CheckKind.bark_weight, "Pot weight and roots",
        "How heavy is the pot, and what colour are the roots?",
        [
            (L.light_silvery, R.ready, "Light and silvery", None),
            (L.heavy_or_green, R.not_ready, "Still heavy or green", "Not yet: still heavy or green"),
            WET,
        ],
    ),
    (M.clay_pebbles_reservoir, S.average): (
        CheckKind.reservoir, "Reservoir", "How full is the reservoir?",
        [
            (L.empty, R.ready, "Empty", None),
            (L.low, R.ready, "Low", None),
            (L.fine, R.veto, "Fine", "Not yet: reservoir fine"),
        ],
    ),
}  # fmt: skip


def shown(wording: CheckWording) -> tuple[Any, ...]:
    return (
        wording.check_kind,
        wording.short,
        wording.question,
        [(a.level, a.meaning, a.label, a.not_yet_label) for a in wording.answers],
    )


def wording_of(
    w: CareWorld, medium: M, sensitivity: S | None, diameter: float | None = None
) -> CheckWording:
    found = w.advisor.check_wording_for(medium, sensitivity, pot_diameter_cm=diameter)
    assert found is not None
    return found


@pytest.mark.parametrize(("medium", "sensitivity"), list(TABLE))
async def test_every_row_of_the_table(world: CareWorld, medium: M, sensitivity: S) -> None:
    w = world
    expected = TABLE[(medium, sensitivity)]
    pure = w.advisor.check_wording_for(medium, sensitivity)
    assert pure is not None and shown(pure) == expected and pure.key == f"check.{expected[0].value}"
    assert pure.note is None
    pid = await w.plant(medium=medium, sensitivity=sensitivity)
    stored = await w.advisor.check_wording(pid)
    assert stored is not None and shown(stored) == expected


async def test_bark_and_pebbles_ignore_the_class_and_water_culture_is_never_checked(
    world: CareWorld,
) -> None:
    w = world
    for sensitivity in S:
        assert wording_of(w, M.bark, sensitivity).check_kind is CheckKind.bark_weight
        assert (
            wording_of(w, M.clay_pebbles_reservoir, sensitivity).check_kind is CheckKind.reservoir
        )
        assert w.advisor.check_wording_for(M.water_culture, sensitivity) is None
    pid = await w.plant(medium=M.water_culture)
    assert await w.advisor.check_wording(pid) is None


async def test_unknown_class_is_average_and_unknown_medium_is_soil(world: CareWorld) -> None:
    w = world
    assert wording_of(w, M.soil, None).check_kind is CheckKind.finger_depth
    assert wording_of(w, M.unknown, None).check_kind is CheckKind.finger_depth
    assert wording_of(w, M.unknown, S.drought_tolerant).check_kind is CheckKind.whole_pot
    nobody = await w.plant(species_known=False, medium=M.unknown)
    wording = await w.advisor.check_wording(nobody)
    assert wording is not None and wording.check_kind is CheckKind.finger_depth


@pytest.mark.parametrize(
    ("diameter", "hint"),
    [
        (8.0, "Use a finger."),
        (11.9, "Use a finger."),
        (12.0, "Use a wooden skewer."),
        (25.0, "Use a wooden skewer."),
        (25.1, "Use a wooden skewer, or lift the pot."),
        (None, "Use a finger, or a wooden skewer in a deep pot."),
    ],
)
async def test_method_hint_follows_the_pot_depth(
    world: CareWorld, diameter: float | None, hint: str
) -> None:
    w = world
    for medium in (S.moisture_loving, S.average):
        assert wording_of(w, M.soil, medium, diameter).method_hint == hint
    assert wording_of(w, M.soil, S.drought_tolerant, diameter).method_hint == (
        "Push a wooden skewer to the bottom, or lift the pot."
    )
    assert wording_of(w, M.bark, None, diameter).method_hint == (
        "Lift the pot and look at the roots through the clear pot."
    )
    assert wording_of(w, M.clay_pebbles_reservoir, None).method_hint == (
        "Look at the water level indicator."
    )


async def test_the_plants_own_pot_sets_the_hint_and_gnats_add_the_note(world: CareWorld) -> None:
    w = world
    pid = await w.plant(pot_diameter_cm=30)
    wording = await w.advisor.check_wording(pid)
    assert wording is not None and wording.method_hint == "Use a wooden skewer, or lift the pot."
    assert wording.note is None
    await w.diagnose(pid, issue_key=IssueKey.pests, pest_type=PestType.fungus_gnats)
    await w.drain()
    noted = await w.advisor.check_wording(pid)
    assert (
        noted is not None and noted.note == "Fungus gnats: let the top 2–3 cm dry before watering."
    )


# -- technique --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("size", "low", "high"),
    [
        (PotSize.small, 100, 200),
        (PotSize.medium, 400, 650),
        (PotSize.large, 1250, 2100),
        (PotSize.extra_large, 3200, 5300),
    ],
)
async def test_worked_amounts_for_each_pot_size_with_drainage(
    world: CareWorld, size: PotSize, low: int, high: int
) -> None:
    w = world
    pid = await w.plant(pot_size=size)
    t = await w.advisor.technique_for(pid)
    assert (t.method, t.amount_min_ml, t.amount_max_ml) == (
        WateringMethod.soak_and_drain,
        low,
        high,
    )
    assert (
        t.text == f"About {low}–{high} ml, soak and drain." and t.key == "technique.soak_and_drain"
    )
    assert not t.amount_is_estimate and t.notes == () and not t.empty_saucer


@pytest.mark.parametrize(
    ("sensitivity", "diameter", "height", "note_ml"),
    [
        (WateringSensitivity.average, 15, None, 265),
        (WateringSensitivity.moisture_loving, 15, None, 318),
        (WateringSensitivity.drought_tolerant, 15, None, 212),
        (None, 15, None, 265),
        (WateringSensitivity.average, 18, 16, 407),
    ],
)
async def test_the_drainage_unknown_note_uses_the_volume_and_the_sensitivity(
    world: CareWorld,
    sensitivity: WateringSensitivity | None,
    diameter: float,
    height: float | None,
    note_ml: int,
) -> None:
    pid = await world.plant(
        drainage=Drainage.unknown,
        sensitivity=sensitivity,
        pot_diameter_cm=diameter,
        pot_height_cm=height,
    )
    t = await world.advisor.technique_for(pid)
    assert t.notes[0].key == "technique.note.drainage_unknown"
    assert t.notes[0].text == f"If the pot has no drainage hole, give only about {note_ml} ml."


async def test_a_pot_height_alone_does_not_make_the_amount_a_measurement(world: CareWorld) -> None:
    pid = await world.plant(pot_size=PotSize.unknown, pot_height_cm=20)
    t = await world.advisor.technique_for(pid)
    assert (
        t.amount_is_estimate
    )  # the width is still the 15 cm nominal; the height is the entered 20
    assert (t.amount_min_ml, t.amount_max_ml) == (550, 900)
    assert t.text == "About 550–900 ml (estimate), soak and drain."


async def test_a_pot_height_without_a_diameter_uses_the_size_nominal_width(
    world: CareWorld,
) -> None:
    # a large pot is 22 cm wide; 22 cm tall would be 1,250-2,100 ml, 11 cm tall is half of it
    t = await world.advisor.technique_for(
        await world.plant(pot_size=PotSize.large, pot_height_cm=11)
    )
    assert (t.amount_min_ml, t.amount_max_ml) == (650, 1050)
    assert not t.amount_is_estimate


async def test_no_drainage_gives_one_small_measured_amount_and_its_note(world: CareWorld) -> None:
    w = world
    t = await w.advisor.technique_for(await w.plant(drainage=Drainage.no))
    assert (t.method, t.amount_min_ml, t.amount_max_ml) == (WateringMethod.measured_small, 250, 250)
    assert t.text == "About 250 ml, poured slowly in small amounts."
    assert [(n.key, n.text) for n in t.notes] == [
        ("technique.note.no_drainage", "This pot has no drainage hole: see its standing risk.")
    ]


async def test_unknown_drainage_adds_the_small_amount_note(world: CareWorld) -> None:
    w = world
    t = await w.advisor.technique_for(await w.plant(drainage=Drainage.unknown))
    assert t.method is WateringMethod.soak_and_drain
    assert [(n.key, n.text) for n in t.notes] == [
        (
            "technique.note.drainage_unknown",
            "If the pot has no drainage hole, give only about 265 ml.",
        )
    ]


async def test_a_saucer_crown_rot_and_water_quality_in_order(world: CareWorld) -> None:
    w = world
    pid = await w.plant(
        saucer=True, crown_rot_prone=True, water_quality_sensitive=True, drainage=Drainage.unknown
    )
    t = await w.advisor.technique_for(pid)
    assert t.method is WateringMethod.bottom and t.empty_saucer
    assert t.text == (
        "About 400–650 ml, water from below: stand the pot in water for 15 minutes, then drain."
    )
    assert [n.key for n in t.notes] == [
        "technique.note.drainage_unknown",
        "technique.note.saucer",
        "technique.note.water_quality",
    ]
    assert t.notes[2].text == "Use rainwater or filtered water at room temperature."
    no_saucer = await w.plant(saucer=False)
    assert not (await w.advisor.technique_for(no_saucer)).empty_saucer


async def test_bark_pebbles_and_water_culture_have_no_amount(world: CareWorld) -> None:
    w = world
    bark = await w.advisor.technique_for(await w.plant(medium=M.bark, saucer=True))
    assert (bark.method, bark.amount_min_ml, bark.amount_max_ml) == (
        WateringMethod.bark_soak,
        None,
        None,
    )
    assert bark.text == "Soak for 10–15 minutes, then drain, when the roots look light and silvery."
    assert bark.empty_saucer
    pebbles = await w.advisor.technique_for(
        await w.plant(medium=M.clay_pebbles_reservoir, saucer=True)
    )
    assert pebbles.method is WateringMethod.reservoir_refill and pebbles.amount_min_ml is None
    assert (
        pebbles.text == "Refill the reservoir to a third with dilute nutrients; flush it monthly."
    )
    assert not pebbles.empty_saucer
    culture = await w.advisor.technique_for(await w.plant(medium=M.water_culture))
    assert (
        culture.method is WateringMethod.water_change
        and culture.text == "Change or top up the water."
    )
    assert not any(t.amount_is_estimate for t in (bark, pebbles, culture))


async def test_an_unknown_pot_size_is_an_estimate_and_says_so(world: CareWorld) -> None:
    w = world
    t = await w.advisor.technique_for(await w.plant(pot_size=PotSize.unknown))
    assert t.amount_is_estimate
    assert (t.amount_min_ml, t.amount_max_ml) == (400, 650)  # a 15 cm pot, nominal
    assert t.text == "About 400–650 ml (estimate), soak and drain."
    measured = await w.advisor.technique_for(
        await w.plant(pot_size=PotSize.unknown, pot_diameter_cm=15)
    )
    assert not measured.amount_is_estimate and "estimate" not in measured.text


async def test_gnats_add_the_last_note(world: CareWorld) -> None:
    w = world
    pid = await w.plant(saucer=True, water_quality_sensitive=True)
    await w.diagnose(pid, issue_key=IssueKey.pests, pest_type=PestType.fungus_gnats)
    await w.drain()
    t = await w.advisor.technique_for(pid)
    assert [n.key for n in t.notes][-1] == "technique.note.fungus_gnats"
    assert t.notes[-1].text == "Fungus gnats: let the top 2–3 cm dry before watering."
