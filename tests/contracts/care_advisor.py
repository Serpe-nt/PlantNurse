# ruff: noqa: RUF001
"""Conformance suite of the CareAdvisor protocol (care-advisor.md section 12, T03).

CareAdvisorConformance tests through the protocol and the arrange helper only. The normative strings
of sections 3 and 4 are written out here, so a real implementation cannot drift from them.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Protocol, cast

import pytest

from plantnurse.domain.actor import SYSTEM, Actor
from plantnurse.domain.care_advisor import (
    CareAdvisor,
    CheckWording,
    StandingRisk,
    UpgradeSuggestion,
)
from plantnurse.domain.enums import (
    BestSpotOutcome,
    Drainage,
    GrowingMedium,
    IssueKey,
    PestPhase,
    PestType,
    PlantStatus,
    PositiveSign,
    PotSize,
    ReadingMeaning,
    RescueState,
    RiskCloseReason,
    Role,
    StandingRiskKind,
    UnavailableReason,
    WateringMethod,
    WateringSensitivity,
)
from plantnurse.domain.errors import NotFound, PermissionDenied, Refused, ValidationFailed
from plantnurse.domain.ids import DiagnosisId, PlantId, RiskId
from tests.contracts.subject import Subject

AVG = WateringSensitivity.average
DRY = WateringSensitivity.drought_tolerant
WET = WateringSensitivity.moisture_loving
SOIL = GrowingMedium.soil
DAY = timedelta(days=1)

GNAT_NOTE = "Fungus gnats: let the top 2–3 cm dry before watering."


class CareAdvisorArrange(Protocol):
    async def plant(
        self,
        *,
        medium: GrowingMedium = GrowingMedium.soil,
        sensitivity: WateringSensitivity | None = WateringSensitivity.average,
        pot_size: PotSize = PotSize.medium,
        pot_diameter_cm: float | None = None,
        pot_height_cm: float | None = None,
        drainage: Drainage = Drainage.yes,
        saucer: bool | None = None,
        canopy_width_m: float | None = None,
        crown_rot_prone: bool = False,
        water_quality_sensitive: bool = False,
        species_known: bool = True,
        new_to_home_on: date | None = None,
        status: PlantStatus = PlantStatus.healthy,
        outdoor: bool = False,
    ) -> PlantId: ...
    async def update_facts(self, plant_id: PlantId, **facts: object) -> None: ...
    async def set_status(self, plant_id: PlantId, status: PlantStatus) -> None: ...
    async def diagnose(
        self,
        plant_id: PlantId,
        *,
        issue_key: IssueKey,
        pest_type: PestType | None = None,
        risks_noticed: tuple[StandingRiskKind, ...] = (),
    ) -> DiagnosisId: ...
    async def member(self, role: Role) -> Actor: ...
    async def archive(self, plant_id: PlantId) -> None: ...
    async def repot(
        self, plant_id: PlantId, *, happened_at: datetime | None = None
    ) -> None: ...  # logs a repot (happened_at None: now) and settles
    async def undo_repot(
        self, plant_id: PlantId
    ) -> None: ...  # voids the latest repot, then settles
    async def settle(self) -> None: ...
    async def record_symptom(
        self, plant_id: PlantId, *, observed_at: datetime | None = None
    ) -> None: ...  # observed_at None: now
    async def record_growth(self, plant_id: PlantId) -> None: ...
    async def answer_worse(self, plant_id: PlantId) -> None: ...
    async def run_daily(self) -> None: ...  # the daily job: suggests upgrades, among other things
    def set_today(self, local_date: date) -> None: ...


def arr_of(subject: Subject[Any]) -> CareAdvisorArrange:
    return cast(CareAdvisorArrange, subject.arrange)


# (medium, sensitivity) -> check_kind, short, question, ((level, meaning, label, not_yet_label) x 3)
R, N, V = ReadingMeaning.ready, ReadingMeaning.not_ready, ReadingMeaning.veto
WORDING: dict[tuple[GrowingMedium, WateringSensitivity | None], tuple[Any, ...]] = {
    (SOIL, WET): (
        "top_2cm",
        "Top 2 cm",
        "How does the top 2 cm of soil feel?",
        (
            ("dry", R, "Dry", None),
            ("still_moist", N, "Still moist", "Not yet: still moist"),
            ("wet", V, "Wet", "Not yet: wet"),
        ),
    ),
    (SOIL, AVG): (
        "finger_depth",
        "A finger deep",
        "How does the soil feel a finger deep (the top third of the pot)?",
        (
            ("dry", R, "Dry", None),
            ("moist", N, "Moist", "Not yet: moist"),
            ("wet", V, "Wet", "Not yet: wet"),
        ),
    ),
    (SOIL, DRY): (
        "whole_pot",
        "Whole pot",
        "Is the soil dry all the way to the bottom of the pot?",
        (
            ("dry_through", R, "Dry through", None),
            ("moist_below", N, "Moist below", "Not yet: moist below"),
            ("wet", V, "Wet", "Not yet: wet"),
        ),
    ),
    (GrowingMedium.bark, AVG): (
        "bark_weight",
        "Pot weight and roots",
        "How heavy is the pot, and what colour are the roots?",
        (
            ("light_silvery", R, "Light and silvery", None),
            ("heavy_or_green", N, "Still heavy or green", "Not yet: still heavy or green"),
            ("wet", V, "Wet", "Not yet: wet"),
        ),
    ),
    (GrowingMedium.clay_pebbles_reservoir, AVG): (
        "reservoir",
        "Reservoir",
        "How full is the reservoir?",
        (
            ("empty", R, "Empty", None),
            ("low", R, "Low", None),
            ("fine", V, "Fine", "Not yet: reservoir fine"),
        ),
    ),
}
DEFAULT_HINTS = {
    10: "Use a finger.",
    15: "Use a wooden skewer.",
    30: "Use a wooden skewer, or lift the pot.",
    None: "Use a finger, or a wooden skewer in a deep pot.",
}
FIXED_HINTS = {
    "whole_pot": "Push a wooden skewer to the bottom, or lift the pot.",
    "bark_weight": "Lift the pot and look at the roots through the clear pot.",
    "reservoir": "Look at the water level indicator.",
}


def assert_wording(
    got: CheckWording | None,
    key: tuple[GrowingMedium, WateringSensitivity | None],
    diameter: float | None,
) -> None:
    check_kind, short, question, answers = WORDING[key]
    assert got is not None
    assert (got.check_kind.value, got.key, got.short, got.question) == (
        check_kind,
        f"check.{check_kind}",
        short,
        question,
    )
    assert [(a.level.value, a.meaning, a.label, a.not_yet_label) for a in got.answers] == [
        tuple(a) for a in answers
    ]
    assert got.method_hint == FIXED_HINTS.get(
        check_kind, DEFAULT_HINTS[int(diameter) if diameter else None]
    )


class CareAdvisorConformance:
    # -- 1. check wording ------------------------------------------------------------------------

    @pytest.mark.parametrize("key", list(WORDING))
    async def test_check_wording_rows(
        self, subject: Subject[CareAdvisor], key: tuple[GrowingMedium, WateringSensitivity | None]
    ) -> None:
        medium, sensitivity = key
        pid = await arr_of(subject).plant(
            medium=medium, sensitivity=sensitivity, pot_diameter_cm=15
        )
        assert_wording(await subject.impl.check_wording(pid), key, 15)
        assert_wording(
            subject.impl.check_wording_for(medium, sensitivity, pot_diameter_cm=15), key, 15
        )
        plain = subject.impl.check_wording_for(medium, sensitivity)
        assert plain is not None and plain.note is None

    async def test_water_culture_is_never_checked(self, subject: Subject[CareAdvisor]) -> None:
        pid = await arr_of(subject).plant(medium=GrowingMedium.water_culture)
        assert await subject.impl.check_wording(pid) is None
        assert subject.impl.check_wording_for(GrowingMedium.water_culture, AVG) is None

    async def test_unknown_class_is_average_and_unknown_medium_is_soil(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        arr = arr_of(subject)
        unknown_class = await arr.plant(sensitivity=None, pot_diameter_cm=15)
        assert_wording(await subject.impl.check_wording(unknown_class), (SOIL, AVG), 15)
        assert_wording(
            subject.impl.check_wording_for(SOIL, None, pot_diameter_cm=15), (SOIL, AVG), 15
        )
        unknown_medium = await arr.plant(
            medium=GrowingMedium.unknown, sensitivity=DRY, pot_diameter_cm=15
        )
        assert_wording(await subject.impl.check_wording(unknown_medium), (SOIL, DRY), 15)
        assert_wording(
            subject.impl.check_wording_for(GrowingMedium.unknown, WET, pot_diameter_cm=15),
            (SOIL, WET),
            15,
        )

    @pytest.mark.parametrize("diameter", [10, 15, 30, None])
    async def test_method_hint_by_pot_diameter(
        self, subject: Subject[CareAdvisor], diameter: float | None
    ) -> None:
        for sensitivity, key in ((WET, (SOIL, WET)), (AVG, (SOIL, AVG))):
            wording = subject.impl.check_wording_for(SOIL, sensitivity, pot_diameter_cm=diameter)
            assert_wording(wording, key, diameter)

    # -- 2. technique ----------------------------------------------------------------------------

    @pytest.mark.parametrize(
        ("size", "low", "high"),
        [
            (PotSize.small, 100, 200),
            (PotSize.medium, 400, 650),
            (PotSize.large, 1250, 2100),
            (PotSize.extra_large, 3200, 5300),
        ],
    )
    async def test_soak_and_drain_amounts_by_pot_size(
        self, subject: Subject[CareAdvisor], size: PotSize, low: int, high: int
    ) -> None:
        pid = await arr_of(subject).plant(pot_size=size)
        technique = await subject.impl.technique_for(pid)
        assert (
            technique.method is WateringMethod.soak_and_drain
            and technique.key == "technique.soak_and_drain"
        )
        assert (technique.amount_min_ml, technique.amount_max_ml) == (low, high)
        assert (
            not technique.amount_is_estimate
            and not technique.empty_saucer
            and technique.notes == ()
        )
        assert technique.text == f"About {low}–{high} ml, soak and drain."

    @pytest.mark.parametrize(
        ("sensitivity", "diameter", "height", "drainage", "low", "high"),
        [
            (AVG, 15, None, Drainage.yes, 400, 650),
            (WET, 15, None, Drainage.yes, 500, 800),
            (DRY, 15, None, Drainage.yes, 300, 550),
            (None, 15, None, Drainage.yes, 400, 650),  # no profile: factor 1.0
            (AVG, 18, 16, Drainage.yes, 600, 1000),  # V is about 4,070 ml
            (AVG, 18, 18, Drainage.yes, 700, 1150),  # a pot as tall as wide: the old cube rule
            (AVG, 15, None, Drainage.no, 250, 250),
            (WET, 15, None, Drainage.no, 300, 300),
            (DRY, 15, None, Drainage.no, 200, 200),
        ],
    )
    async def test_amounts_follow_pot_volume_and_watering_sensitivity(
        self,
        subject: Subject[CareAdvisor],
        sensitivity: WateringSensitivity | None,
        diameter: float,
        height: float | None,
        drainage: Drainage,
        low: int,
        high: int,
    ) -> None:
        pid = await arr_of(subject).plant(
            sensitivity=sensitivity,
            pot_diameter_cm=diameter,
            pot_height_cm=height,
            drainage=drainage,
        )
        technique = await subject.impl.technique_for(pid)
        assert (technique.amount_min_ml, technique.amount_max_ml) == (low, high)
        assert not technique.amount_is_estimate

    async def test_a_measured_diameter_overrides_the_pot_size(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        pid = await arr_of(subject).plant(pot_size=PotSize.small, pot_diameter_cm=15)
        assert (await subject.impl.technique_for(pid)).amount_min_ml == 400

    async def test_no_drainage_is_measured_small(self, subject: Subject[CareAdvisor]) -> None:
        pid = await arr_of(subject).plant(drainage=Drainage.no)
        technique = await subject.impl.technique_for(pid)
        assert technique.method is WateringMethod.measured_small
        assert technique.amount_min_ml == technique.amount_max_ml == 250
        assert technique.text == "About 250 ml, poured slowly in small amounts."
        assert [n.key for n in technique.notes] == ["technique.note.no_drainage"]
        assert technique.notes[0].text == "This pot has no drainage hole: see its standing risk."

    async def test_unknown_drainage_adds_its_note(self, subject: Subject[CareAdvisor]) -> None:
        pid = await arr_of(subject).plant(drainage=Drainage.unknown)
        technique = await subject.impl.technique_for(pid)
        assert technique.method is WateringMethod.soak_and_drain
        assert [n.key for n in technique.notes] == ["technique.note.drainage_unknown"]
        assert technique.notes[0].text == "If the pot has no drainage hole, give only about 265 ml."

    async def test_saucer_crown_rot_and_water_quality(self, subject: Subject[CareAdvisor]) -> None:
        arr = arr_of(subject)
        saucer = await subject.impl.technique_for(await arr.plant(saucer=True))
        assert saucer.empty_saucer and [n.key for n in saucer.notes] == ["technique.note.saucer"]
        assert saucer.notes[0].text == "Empty the saucer after 15 minutes."
        bottom = await subject.impl.technique_for(await arr.plant(crown_rot_prone=True))
        assert bottom.method is WateringMethod.bottom
        assert (
            bottom.text
            == "About 400–650 ml, water from below: stand the pot in water for 15 minutes, then drain."
        )
        quality = await subject.impl.technique_for(
            await arr.plant(water_quality_sensitive=True, saucer=True)
        )
        assert [n.key for n in quality.notes] == [
            "technique.note.saucer",
            "technique.note.water_quality",
        ]
        assert quality.notes[1].text == "Use rainwater or filtered water at room temperature."

    async def test_bark_clay_and_water_culture_have_no_amount(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        arr = arr_of(subject)
        expected = {
            GrowingMedium.bark: (
                WateringMethod.bark_soak,
                "Soak for 10–15 minutes, then drain, when the roots look light and silvery.",
            ),
            GrowingMedium.clay_pebbles_reservoir: (
                WateringMethod.reservoir_refill,
                "Refill the reservoir to a third with dilute nutrients; flush it monthly.",
            ),
            GrowingMedium.water_culture: (
                WateringMethod.water_change,
                "Change or top up the water.",
            ),
        }
        for medium, (method, text) in expected.items():
            technique = await subject.impl.technique_for(await arr.plant(medium=medium))
            assert technique.method is method and technique.text == text
            assert technique.amount_min_ml is None and technique.amount_max_ml is None

    async def test_unknown_pot_size_is_an_estimate(self, subject: Subject[CareAdvisor]) -> None:
        pid = await arr_of(subject).plant(pot_size=PotSize.unknown)
        technique = await subject.impl.technique_for(pid)
        assert technique.amount_is_estimate
        assert (
            technique.amount_min_ml == 400
            and technique.text == "About 400–650 ml (estimate), soak and drain."
        )

    # -- 3. risks --------------------------------------------------------------------------------

    def _kinds(self, risks: tuple[StandingRisk, ...]) -> set[StandingRiskKind]:
        return {r.kind for r in risks}

    async def test_no_drainage_opens_only_for_no(self, subject: Subject[CareAdvisor]) -> None:
        arr = arr_of(subject)
        no = await arr.plant(drainage=Drainage.no)
        yes = await arr.plant(drainage=Drainage.yes)
        unknown = await arr.plant(drainage=Drainage.unknown)
        assert StandingRiskKind.no_drainage in self._kinds(await subject.impl.evaluate_risks(no))
        assert StandingRiskKind.no_drainage not in self._kinds(
            await subject.impl.evaluate_risks(yes)
        )
        assert StandingRiskKind.no_drainage not in self._kinds(
            await subject.impl.evaluate_risks(unknown)
        )
        risk = next(
            r
            for r in await subject.impl.standing_risks(no)
            if r.kind is StandingRiskKind.no_drainage
        )
        assert risk.key == "risk.no_drainage" and not risk.is_estimate and risk.closed_at is None
        assert (
            risk.explanation == "Water cannot drain out of this pot, so the roots can sit in water."
        )
        assert (
            risk.fix == "Repot into a pot with a drainage hole, or water in small measured amounts."
        )

    async def test_unknown_never_closes_a_risk(self, subject: Subject[CareAdvisor]) -> None:
        arr = arr_of(subject)
        pid = await arr.plant(drainage=Drainage.no)
        await subject.impl.evaluate_risks(pid)
        await arr.update_facts(pid, drainage=Drainage.unknown)
        assert StandingRiskKind.no_drainage in self._kinds(await subject.impl.evaluate_risks(pid))
        await arr.update_facts(pid, drainage=Drainage.yes)
        assert StandingRiskKind.no_drainage not in self._kinds(
            await subject.impl.evaluate_risks(pid)
        )

    async def test_pot_too_large(self, subject: Subject[CareAdvisor]) -> None:
        arr = arr_of(subject)
        big = await arr.plant(pot_diameter_cm=30, canopy_width_m=0.12)
        fits = await arr.plant(pot_diameter_cm=20, canopy_width_m=0.12)
        unknown = await arr.plant(pot_diameter_cm=30)
        assert StandingRiskKind.pot_too_large in self._kinds(await subject.impl.evaluate_risks(big))
        assert StandingRiskKind.pot_too_large not in self._kinds(
            await subject.impl.evaluate_risks(fits)
        )
        assert StandingRiskKind.pot_too_large not in self._kinds(
            await subject.impl.evaluate_risks(unknown)
        )
        risk = next(
            r
            for r in await subject.impl.standing_risks(big)
            if r.kind is StandingRiskKind.pot_too_large
        )
        assert risk.is_estimate

    async def test_outgrown_pot(self, subject: Subject[CareAdvisor]) -> None:
        """Rule 12 (owner decision 2026-12-13): plant height over 3 times the pot diameter."""
        arr = arr_of(subject)
        tall = await arr.plant(pot_size=PotSize.medium)
        short = await arr.plant(pot_size=PotSize.medium)
        unknown = await arr.plant(pot_size=PotSize.unknown)
        await arr.update_facts(tall, plant_height_cm=50)
        await arr.update_facts(short, plant_height_cm=40)
        await arr.update_facts(unknown, plant_height_cm=200)
        assert StandingRiskKind.outgrown_pot in self._kinds(await subject.impl.evaluate_risks(tall))
        assert StandingRiskKind.outgrown_pot not in self._kinds(
            await subject.impl.evaluate_risks(short)
        )
        assert StandingRiskKind.outgrown_pot not in self._kinds(
            await subject.impl.evaluate_risks(unknown)
        )
        risk = next(
            r
            for r in await subject.impl.standing_risks(tall)
            if r.kind is StandingRiskKind.outgrown_pot
        )
        assert risk.is_estimate and risk.fix_occurrence_id is not None

    async def test_a_backdated_repot_does_not_close_outgrown_pot(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        """§2.1 (owner decision 2026-12-14): a repot counts when it happened on or after the day the risk opened."""
        arr = arr_of(subject)
        old = await arr.plant(pot_size=PotSize.medium)
        fresh = await arr.plant(pot_size=PotSize.medium)
        for pid in (old, fresh):
            await arr.update_facts(pid, plant_height_cm=50)
            assert StandingRiskKind.outgrown_pot in self._kinds(
                await subject.impl.evaluate_risks(pid)
            )
        subject.clock.advance(timedelta(hours=1))
        await arr.repot(old, happened_at=subject.clock.now() - 365 * DAY)  # logged now, a year ago
        await arr.repot(fresh)
        assert StandingRiskKind.outgrown_pot in self._kinds(await subject.impl.evaluate_risks(old))
        assert StandingRiskKind.outgrown_pot not in self._kinds(
            await subject.impl.evaluate_risks(fresh)
        )

    async def test_an_undone_repot_lets_outgrown_pot_open_again(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        """§2.1 (QA round 3): the hold that follows a repot stands only while the repot is not voided."""
        arr = arr_of(subject)
        pid = await arr.plant(pot_size=PotSize.medium)
        await arr.update_facts(pid, plant_height_cm=50)
        assert StandingRiskKind.outgrown_pot in self._kinds(await subject.impl.evaluate_risks(pid))
        subject.clock.advance(timedelta(hours=1))
        await arr.repot(pid)
        assert StandingRiskKind.outgrown_pot not in self._kinds(
            await subject.impl.evaluate_risks(pid)
        )
        subject.clock.advance(timedelta(minutes=1))
        await arr.undo_repot(pid)
        assert StandingRiskKind.outgrown_pot in self._kinds(await subject.impl.evaluate_risks(pid))

    async def test_no_risk_means_no_learned_amount_and_no_room_pattern(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        """Rule 12 (owner decision 2026-12-13)."""
        pid = await arr_of(subject).plant()
        technique = await subject.impl.technique_for(pid)
        assert technique.amount_factor == 1.0 and technique.amount_note is None
        assert await subject.impl.room_patterns() == ()

    async def test_species_unknown_opens_and_closes_with_condition_gone(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        arr = arr_of(subject)
        pid = await arr.plant(species_known=False)
        risks = await subject.impl.evaluate_risks(pid)
        risk = next(r for r in risks if r.kind is StandingRiskKind.species_unknown)
        await arr.update_facts(pid, species_key="monstera deliciosa")
        assert StandingRiskKind.species_unknown not in self._kinds(
            await subject.impl.evaluate_risks(pid)
        )
        closed = await subject.impl.dismiss_risk(
            await arr.member(Role.admin), risk.risk_id, "x"
        )  # a closed risk is returned unchanged
        assert closed.close_reason is RiskCloseReason.condition_gone and closed.closed_by is None

    async def test_new_to_home_opens_within_fourteen_days_and_closes_after(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        arr = arr_of(subject)
        arr.set_today(date(2026, 12, 1))
        pid = await arr.plant(new_to_home_on=date(2026, 11, 25))
        opened = next(
            r
            for r in await subject.impl.evaluate_risks(pid)
            if r.kind is StandingRiskKind.new_to_home
        )
        assert opened.fix_occurrence_id is not None  # the first pest-watch inspection
        arr.set_today(date(2026, 12, 8))
        assert StandingRiskKind.new_to_home in self._kinds(await subject.impl.evaluate_risks(pid))
        arr.set_today(date(2026, 12, 9))
        assert StandingRiskKind.new_to_home not in self._kinds(
            await subject.impl.evaluate_risks(pid)
        )

    async def test_evaluation_is_idempotent_and_every_risk_has_one_fix(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        arr = arr_of(subject)
        pid = await arr.plant(
            drainage=Drainage.no, species_known=False, pot_diameter_cm=30, canopy_width_m=0.12
        )
        first = await subject.impl.evaluate_risks(pid)
        second = await subject.impl.evaluate_risks(pid)
        assert [r.risk_id for r in first] == [r.risk_id for r in second]
        assert {
            StandingRiskKind.no_drainage,
            StandingRiskKind.species_unknown,
            StandingRiskKind.pot_too_large,
        } <= self._kinds(first)
        assert [r.fix_occurrence_id for r in first] == [r.fix_occurrence_id for r in second]
        fixes = [r.fix_occurrence_id for r in first]
        assert all(f is not None for f in fixes) and len(set(fixes)) == len(fixes)
        assert await subject.impl.standing_risks(pid) == second
        order = list(StandingRiskKind)
        assert [order.index(r.kind) for r in second] == sorted(order.index(r.kind) for r in second)

    # -- 4. dismissal ----------------------------------------------------------------------------

    async def _risk(self, subject: Subject[CareAdvisor]) -> tuple[PlantId, StandingRisk]:
        arr = arr_of(subject)
        pid = await arr.plant(drainage=Drainage.no)
        risk = next(
            r
            for r in await subject.impl.evaluate_risks(pid)
            if r.kind is StandingRiskKind.no_drainage
        )
        return pid, risk

    async def test_dismissal_is_admin_only_and_validated(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        arr = arr_of(subject)
        _, risk = await self._risk(subject)
        for actor in (await arr.member(Role.helper), SYSTEM):
            with pytest.raises(PermissionDenied):
                await subject.impl.dismiss_risk(actor, risk.risk_id, "fine")
        admin = await arr.member(Role.admin)
        with pytest.raises(NotFound):
            await subject.impl.dismiss_risk(admin, RiskId(99999), "fine")
        for reason in ("", "   ", "x" * 201):
            with pytest.raises(ValidationFailed) as err:
                await subject.impl.dismiss_risk(admin, risk.risk_id, reason)
            assert err.value.field == "reason"

    async def test_dismissal_closes_once_and_the_hold_lasts_while_the_trigger_does(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        arr = arr_of(subject)
        pid, risk = await self._risk(subject)
        admin = await arr.member(Role.admin)
        closed = await subject.impl.dismiss_risk(admin, risk.risk_id, "  I know this pot  ")
        assert (
            closed.close_reason is RiskCloseReason.dismissed and closed.closed_by == admin.member_id
        )
        assert closed.close_note == "I know this pot" and closed.closed_at is not None
        assert await subject.impl.dismiss_risk(admin, risk.risk_id, "again") == closed
        assert await subject.impl.standing_risks(pid) == ()
        assert StandingRiskKind.no_drainage not in self._kinds(
            await subject.impl.evaluate_risks(pid)
        )  # the hold
        await arr.update_facts(pid, drainage=Drainage.yes)
        await subject.impl.evaluate_risks(pid)  # the trigger lapses
        await arr.update_facts(pid, drainage=Drainage.no)
        reopened = next(
            r
            for r in await subject.impl.evaluate_risks(pid)
            if r.kind is StandingRiskKind.no_drainage
        )
        assert reopened.risk_id != risk.risk_id

    async def test_a_diagnosis_never_opens_outgrown_pot(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        """Rule 4 (owner decision 2026-12-13): outgrown_pot is measured only."""
        arr = arr_of(subject)
        pid = await arr.plant()  # no plant height: the trigger is unknown
        await arr.diagnose(
            pid, issue_key=IssueKey.other, risks_noticed=(StandingRiskKind.outgrown_pot,)
        )
        await arr.settle()
        assert StandingRiskKind.outgrown_pot not in self._kinds(
            await subject.impl.standing_risks(pid)
        )

    async def test_a_diagnosis_does_not_reopen_a_dismissed_risk_after_an_evaluation(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        """Rule 6 (owner decision 2026-12-13, final QA round): 90 days, whatever an evaluation finds."""
        arr = arr_of(subject)
        arr.set_today(date(2027, 6, 7))
        pid = await arr.plant()
        kind = StandingRiskKind.dries_too_fast
        await arr.diagnose(pid, issue_key=IssueKey.other, risks_noticed=(kind,))
        await arr.settle()
        [risk] = [r for r in await subject.impl.standing_risks(pid) if r.kind is kind]
        await subject.impl.dismiss_risk(await arr.member(Role.admin), risk.risk_id, "no")
        await subject.impl.evaluate_risks(pid)
        arr.set_today(date(2027, 6, 8))
        await arr.diagnose(pid, issue_key=IssueKey.other, risks_noticed=(kind,))
        await arr.settle()
        assert kind not in self._kinds(await subject.impl.standing_risks(pid))
        technique = await subject.impl.technique_for(pid)
        assert technique.amount_factor == 1.0 and technique.amount_note is None
        arr.set_today(date(2027, 9, 6))  # 91 days after the dismissal: the hold is over
        await arr.diagnose(pid, issue_key=IssueKey.other, risks_noticed=(kind,))
        await arr.settle()
        assert kind in self._kinds(await subject.impl.standing_risks(pid))

    async def test_the_drainage_unknown_note_is_never_tuned_up(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        """Rule 2b: a pot that may have no drainage is never advised more because of a risk."""
        arr = arr_of(subject)
        fast = await arr.plant(drainage=Drainage.unknown)
        await arr.diagnose(
            fast, issue_key=IssueKey.other, risks_noticed=(StandingRiskKind.dries_too_fast,)
        )
        wet = await arr.plant(drainage=Drainage.unknown)
        await arr.diagnose(
            wet, issue_key=IssueKey.other, risks_noticed=(StandingRiskKind.chronically_wet,)
        )
        await arr.settle()
        up = await subject.impl.technique_for(fast)
        down = await subject.impl.technique_for(wet)
        assert up.amount_factor == 1.15 and down.amount_factor == 0.85
        assert up.notes[0].text == "If the pot has no drainage hole, give only about 265 ml."
        assert down.notes[0].text == "If the pot has no drainage hole, give only about 225 ml."

    async def test_open_risks_are_those_of_active_plants_in_plant_order(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        arr = arr_of(subject)
        first = await arr.plant(drainage=Drainage.no)
        second = await arr.plant(drainage=Drainage.no)
        await subject.impl.evaluate_risks(second)
        await subject.impl.evaluate_risks(first)
        ours = [r for r in await subject.impl.open_risks() if r.plant_id in (first, second)]
        assert [r.plant_id for r in ours] == [first, second]
        await arr.archive(first)
        await arr.settle()
        assert [
            r.plant_id for r in await subject.impl.open_risks() if r.plant_id in (first, second)
        ] == [second]

    # -- 6. pests --------------------------------------------------------------------------------

    @pytest.mark.parametrize(
        ("pest", "rounds", "phase"),
        [
            (PestType.spider_mites, 3, PestPhase.rounds),
            (PestType.mealybug, 4, PestPhase.rounds),
            (PestType.fungus_gnats, 0, PestPhase.traps),
        ],
    )
    async def test_a_pest_diagnosis_starts_its_protocol(
        self, subject: Subject[CareAdvisor], pest: PestType, rounds: int, phase: PestPhase
    ) -> None:
        arr = arr_of(subject)
        pid = await arr.plant(pot_diameter_cm=15)
        assert await subject.impl.active_pest_protocol(pid) is None
        await arr.diagnose(pid, issue_key=IssueKey.pests, pest_type=pest)
        await arr.settle()
        view = await subject.impl.active_pest_protocol(pid)
        assert view is not None and view.pest_type is pest
        assert (
            view.rounds_total == rounds and view.phase is phase and view.key == f"pest.{pest.value}"
        )
        wording = await subject.impl.check_wording(pid)
        technique = await subject.impl.technique_for(pid)
        has_note = "technique.note.fungus_gnats" in [n.key for n in technique.notes]
        if pest is PestType.fungus_gnats:
            assert wording is not None and wording.note == GNAT_NOTE and has_note
            assert (
                next(n for n in technique.notes if n.key == "technique.note.fungus_gnats").text
                == GNAT_NOTE
            )
        else:
            assert wording is not None and wording.note is None and not has_note

    # -- 7. recovery -----------------------------------------------------------------------------

    async def test_recovery_follows_the_status(self, subject: Subject[CareAdvisor]) -> None:
        arr = arr_of(subject)
        pid = await arr.plant()
        assert await subject.impl.recovery_episode(pid) is None
        await arr.set_status(pid, PlantStatus.stressed)
        await arr.settle()
        episode = await subject.impl.recovery_episode(pid)
        assert episode is not None and episode.plant_id == pid
        assert episode.hold_in_place_until == episode.started_on + 14 * DAY
        await arr.set_status(pid, PlantStatus.critical)
        await arr.settle()
        critical = await subject.impl.recovery_episode(pid)
        assert critical is not None and critical.rescue is not RescueState.not_requested
        await arr.set_status(pid, PlantStatus.stressed)
        await arr.set_status(pid, PlantStatus.healthy)
        await arr.settle()
        assert await subject.impl.recovery_episode(pid) is None

    async def _suggested(self, subject: Subject[CareAdvisor]) -> tuple[PlantId, UpgradeSuggestion]:
        """A critical plant with growth and 14 clean days, after the daily job: one suggestion."""
        arr = arr_of(subject)
        pid = await arr.plant(status=PlantStatus.critical)
        await arr.settle()
        subject.clock.advance(DAY)
        await arr.record_growth(pid)
        subject.clock.advance(15 * DAY)
        await arr.run_daily()
        first = await subject.impl.upgrade_suggestion(pid)
        assert first is not None and first.to_status is PlantStatus.stressed
        assert first.positive_sign is PositiveSign.growth
        return pid, first

    async def test_a_symptom_recorded_after_the_suggestion_withdraws_it_though_observed_before(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        arr = arr_of(subject)
        pid, first = await self._suggested(subject)
        subject.clock.advance(DAY)
        await arr.record_symptom(pid, observed_at=first.suggested_at - 3 * DAY)
        assert await subject.impl.upgrade_suggestion(pid) is None
        await arr.run_daily()
        assert await subject.impl.upgrade_suggestion(pid) is None  # not made again at once

    @pytest.mark.parametrize("source", ["symptom", "worse_answer"])
    async def test_a_suggestion_is_withdrawn_by_a_symptom_or_a_worse_answer_and_made_anew(
        self, subject: Subject[CareAdvisor], source: str
    ) -> None:
        arr = arr_of(subject)
        pid, first = await self._suggested(subject)
        subject.clock.advance(
            timedelta(hours=3)
        )  # the same day: read time, before the next daily run
        if source == "symptom":
            await arr.record_symptom(pid)
        else:
            await arr.answer_worse(pid)
        at = subject.clock.now()
        assert await subject.impl.upgrade_suggestion(pid) is None
        await arr.run_daily()
        assert await subject.impl.upgrade_suggestion(pid) is None  # no sign yet, no clean period
        subject.clock.advance(timedelta(hours=1))
        await arr.record_growth(pid)  # a fresh positive sign after it
        subject.clock.set(at + timedelta(days=14, minutes=-1))
        await arr.run_daily()
        assert await subject.impl.upgrade_suggestion(pid) is None  # 13 days 23 h 59 min
        subject.clock.set(at + timedelta(days=14))
        await arr.run_daily()
        again = await subject.impl.upgrade_suggestion(pid)
        assert again is not None and again.to_status is PlantStatus.stressed
        assert again.suggested_at == at + timedelta(days=14) and again.suggested_at > at
        assert again.positive_sign_at > first.positive_sign_at
        await arr.run_daily()
        assert await subject.impl.upgrade_suggestion(pid) == again  # one suggestion, kept

    # -- 8. report -------------------------------------------------------------------------------

    async def test_the_report_of_an_ended_month_is_stable(
        self, subject: Subject[CareAdvisor]
    ) -> None:
        arr = arr_of(subject)
        await arr.plant()
        first = await subject.impl.build_report("2026-11")
        assert await subject.impl.build_report("2026-11") == first
        assert first.month == "2026-11"
        assert await subject.impl.latest_report() == first
        with pytest.raises(Refused) as running:
            await subject.impl.build_report("2026-12")
        assert running.value.code == "month_not_over"
        for bad in ("2026-13", "November", "2026-1", ""):
            with pytest.raises(ValidationFailed) as err:
                await subject.impl.build_report(bad)
            assert err.value.field == "month"

    async def test_announcing_and_seeing_a_report(self, subject: Subject[CareAdvisor]) -> None:
        arr = arr_of(subject)
        admin, helper = await arr.member(Role.admin), await arr.member(Role.helper)
        assert admin.member_id is not None and helper.member_id is not None
        assert await subject.impl.report_ready() is None
        await subject.impl.build_report("2026-11")
        notice = await subject.impl.report_ready()
        assert notice is not None and notice.month == "2026-11"
        assert await subject.impl.report_ready() == notice  # until it is announced
        await subject.impl.mark_announced("2026-11")
        assert await subject.impl.report_ready() is None
        with pytest.raises(NotFound):
            await subject.impl.mark_announced("2026-10")
        assert await subject.impl.report_unseen(
            admin.member_id
        ) and await subject.impl.report_unseen(helper.member_id)
        await subject.impl.mark_seen(admin.member_id)
        assert not await subject.impl.report_unseen(admin.member_id)
        assert await subject.impl.report_unseen(helper.member_id)

    # -- 9. best spot ----------------------------------------------------------------------------

    async def test_best_spot_without_a_location(self, subject: Subject[CareAdvisor]) -> None:
        pid = await arr_of(subject).plant()
        advice = await subject.impl.best_spot(pid)
        assert advice.outcome is BestSpotOutcome.not_available
        assert advice.unavailable_reason is UnavailableReason.no_location and advice.spots == ()
        assert advice.key == "spot.not_available"

    async def test_best_spot_of_an_outdoor_plant(self, subject: Subject[CareAdvisor]) -> None:
        pid = await arr_of(subject).plant(outdoor=True)
        advice = await subject.impl.best_spot(pid)
        assert advice.outcome is BestSpotOutcome.not_available and advice.spots == ()
        assert advice.unavailable_reason is UnavailableReason.outdoor
        assert advice.text == "Spot comparison is for indoor plants."

    # -- 10, 11. unknown plants and the AI -------------------------------------------------------

    async def test_every_plant_method_raises_not_found(self, subject: Subject[CareAdvisor]) -> None:
        gone = PlantId(99999)
        impl = subject.impl
        for call in (
            impl.standing_risks,
            impl.evaluate_risks,
            impl.technique_for,
            impl.check_wording,
            impl.best_spot,
            impl.active_pest_protocol,
            impl.recovery_episode,
            impl.upgrade_suggestion,
            impl.current_plan,
        ):
            with pytest.raises(NotFound):
                await call(gone)

    async def test_no_method_calls_the_ai(self, subject: Subject[CareAdvisor]) -> None:
        arr = arr_of(subject)
        pid = await arr.plant(status=PlantStatus.critical)
        await arr.settle()
        await subject.impl.technique_for(pid)
        await subject.impl.best_spot(pid)
        await subject.impl.build_report("2026-11")
        calls = getattr(arr, "ai_calls", None)
        if callable(
            calls
        ):  # a subject that can count AI calls exposes ai_calls(); the fake never makes one
            assert calls() == 0
