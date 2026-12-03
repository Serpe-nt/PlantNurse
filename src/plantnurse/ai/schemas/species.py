"""Route `species_profile`: the output model, bounds repair, the seed check and the built-in profiles.

Pure functions, no I/O. `Repair.postprocess` is the gateway `postprocess` of one call (it counts its changes
on the ledger row); the seed check and the profile builders run on the repaired output afterwards.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from plantnurse.ai import species_bounds as bounds
from plantnurse.ai.species_seed import SeedRow
from plantnurse.ai.structured import check_schema, schema_hash, wire_schema
from plantnurse.domain.ai import (
    ProfileFlag,
    ProfileFlagCode,
    SeasonalInterval,
    SpeciesProfile,
    SpeciesProfileOutput,
    Toxicity,
)
from plantnurse.domain.enums import (
    GrowthSeason,
    HumidityNeed,
    LightClass,
    ProfileLevel,
    ProfileSource,
    SunTolerance,
    ToxicityLevel,
    WateringSensitivity,
)
from plantnurse.domain.ids import SpeciesKey

OUTPUT_MODEL = SpeciesProfileOutput
GENERIC_KEY = "unknown houseplant"
_LIGHT_ORDER = list(LightClass)
_CAUTION = {  # milder is lower; unknown counts as toxic
    ToxicityLevel.non_toxic: 0,
    ToxicityLevel.mild: 1,
    ToxicityLevel.toxic: 2,
    ToxicityLevel.unknown: 2,
}


def wire() -> tuple[dict[str, Any], str]:
    schema = wire_schema(OUTPUT_MODEL)
    check_schema(schema)
    return schema, schema_hash(schema)


def level_of(key: str) -> ProfileLevel:
    return ProfileLevel.species if " " in key else ProfileLevel.genus


def generic_profile() -> SpeciesProfile:
    """The built-in conservative profile (SpeciesKnowledge rule 10); all values are starting values."""
    return SpeciesProfile(
        species_key=SpeciesKey(GENERIC_KEY),
        profile_id=None,
        version=0,
        level=ProfileLevel.genus,
        source=ProfileSource.generic,
        reviewed=False,
        flags=(),
        scientific_name=None,
        common_name=None,
        light_class=LightClass.bright_indirect,
        sun_tolerance=SunTolerance.low,
        watering_sensitivity=WateringSensitivity.average,
        base_intervals=_intervals(*bounds.GENERIC_BASE_INTERVALS),
        watering_method="Check the soil first; water when the top third is dry, then let it drain.",
        amount_guidance="",
        water_quality_sensitive=False,
        water_quality_note=None,
        humidity_need=HumidityNeed.medium,
        misting_helps=False,
        min_temperature_c=bounds.GENERIC_TEMPERATURES_C[0],
        max_temperature_c=bounds.GENERIC_TEMPERATURES_C[1],
        frost_tender=True,
        feeding_months=bounds.GENERIC_FEEDING_MONTHS,
        feeding_interval_days=bounds.GENERIC_FEEDING_INTERVAL_DAYS,
        repot_interval_months=bounds.GENERIC_REPOT_INTERVAL_MONTHS,
        dormancy_months=(),
        dormancy_signs=None,
        pests=(),
        toxicity=Toxicity(
            cats=ToxicityLevel.unknown,
            dogs=ToxicityLevel.unknown,
            children=ToxicityLevel.unknown,
            note=None,
        ),
        crown_rot_prone=False,
        common_problems=(),
        recovery_signs=(),
        created_at=None,
    )


def _intervals(growing: int, rest: int) -> tuple[SeasonalInterval, SeasonalInterval]:
    return (
        SeasonalInterval(season=GrowthSeason.growing, days=growing),
        SeasonalInterval(season=GrowthSeason.rest, days=rest),
    )


def fallback_profile(key: str, seed: SeedRow | None, code: ProfileFlagCode) -> SpeciesProfile:
    """The non-model profile: the seed row's classes and toxicity over the generic values
    (`source = seed`), or the generic values (`source = generic`) with no seed row or when the model
    did not recognise the name. Flagged with `code`; never reviewed."""
    update: dict[str, Any] = {
        "species_key": SpeciesKey(key),
        "level": level_of(key),
        "flags": (ProfileFlag(code=code, field=None),),
    }
    if seed is not None and code != "not_recognised":
        update |= {
            "source": ProfileSource.seed,
            "light_class": seed.light_class,
            "sun_tolerance": seed.sun_tolerance,
            "watering_sensitivity": seed.watering_sensitivity,
            "base_intervals": _intervals(*bounds.CLASS_BASE_INTERVALS[seed.watering_sensitivity]),
            "toxicity": Toxicity(
                cats=seed.toxicity_cats,
                dogs=seed.toxicity_dogs,
                children=seed.toxicity_children,
                note=None,
            ),
        }
    return generic_profile().model_copy(update=update)


@dataclass
class Repair:
    """Bounds and month cleaning of one generated profile (rules 5 and 6 of SpeciesKnowledge; ai-routes.md 10).

    A value outside its bound is rejected, replaced by the seed-class or generic value and flagged
    `out_of_bounds`; months outside 1 to 12 are dropped, the list sorted and de-duplicated (counted, and
    flagged when something was outside). Every change is a clamp on the ledger row.
    """

    seed: SeedRow | None
    flags: list[ProfileFlag] = field(default_factory=list)

    def _flag(self, name: str) -> None:
        flag = ProfileFlag(code="out_of_bounds", field=name)
        if flag not in self.flags:
            self.flags.append(flag)

    def postprocess(self, parsed: BaseModel) -> tuple[BaseModel, tuple[str, ...]]:
        assert isinstance(parsed, SpeciesProfileOutput)
        changes: dict[str, Any] = {}
        clamped: list[str] = []

        def reject(name: str, flag: str) -> None:
            clamped.append(name)
            self._flag(flag)

        growing, rest = (
            bounds.CLASS_BASE_INTERVALS[self.seed.watering_sensitivity]
            if self.seed
            else bounds.GENERIC_BASE_INTERVALS
        )
        for name, replacement in (("growing_interval_days", growing), ("rest_interval_days", rest)):
            if not bounds.within(getattr(parsed, name), bounds.BASE_INTERVAL_DAYS):
                changes[name] = replacement
                reject(name, "base_intervals")
        low, high = parsed.min_temperature_c, parsed.max_temperature_c
        if not bounds.within(low, bounds.MIN_TEMPERATURE_C):
            low = changes["min_temperature_c"] = bounds.GENERIC_TEMPERATURES_C[0]
            reject("min_temperature_c", "min_temperature_c")
        if not bounds.within(high, bounds.MAX_TEMPERATURE_C):
            high = changes["max_temperature_c"] = bounds.GENERIC_TEMPERATURES_C[1]
            reject("max_temperature_c", "max_temperature_c")
        if low >= high:  # each in bounds but impossible together: take the generic pair
            changes["min_temperature_c"], changes["max_temperature_c"] = (
                bounds.GENERIC_TEMPERATURES_C
            )
            for name in ("min_temperature_c", "max_temperature_c"):
                if name not in clamped:
                    reject(name, name)
        for name, limits, replacement in (
            (
                "feeding_interval_days",
                bounds.FEEDING_INTERVAL_DAYS,
                bounds.GENERIC_FEEDING_INTERVAL_DAYS,
            ),
            (
                "repot_interval_months",
                bounds.REPOT_INTERVAL_MONTHS,
                bounds.GENERIC_REPOT_INTERVAL_MONTHS,
            ),
        ):
            value = getattr(parsed, name)
            if value is not None and not bounds.within(value, limits):
                changes[name] = replacement
                reject(name, name)
        for name in ("feeding_months", "dormancy_months"):
            months: tuple[int, ...] = getattr(parsed, name)
            cleaned = tuple(sorted({m for m in months if bounds.within(m, bounds.MONTHS)}))
            if cleaned != months:
                changes[name] = cleaned
                clamped.append(name)
                if len(cleaned) != len(
                    set(months)
                ):  # something outside 1 to 12, not only a reordering
                    self._flag(name)
        return parsed.model_copy(update=changes), tuple(clamped)


def seed_check(
    out: SpeciesProfileOutput, seed: SeedRow | None
) -> tuple[SpeciesProfileOutput, tuple[ProfileFlag, ...]]:
    """Compare a generated profile with its seed row (rule 6): flag a different watering class, a light
    class more than one step away, and raise any milder toxicity to the seed's."""
    if seed is None:
        return out, ()
    flags: list[ProfileFlag] = []
    if out.watering_sensitivity is not seed.watering_sensitivity:
        flags.append(ProfileFlag(code="seed_watering_differs", field="watering_sensitivity"))
    if abs(_LIGHT_ORDER.index(out.light_class) - _LIGHT_ORDER.index(seed.light_class)) > 1:
        flags.append(ProfileFlag(code="seed_light_differs", field="light_class"))
    levels = {
        "cats": (out.toxicity.cats, seed.toxicity_cats),
        "dogs": (out.toxicity.dogs, seed.toxicity_dogs),
        "children": (out.toxicity.children, seed.toxicity_children),
    }
    kept = {
        who: seeded if _CAUTION[seeded] > _CAUTION[model] else model
        for who, (model, seeded) in levels.items()
    }
    if any(kept[who] is not levels[who][0] for who in levels):
        flags.append(ProfileFlag(code="toxicity_raised_to_seed", field="toxicity"))
        out = out.model_copy(
            update={
                "toxicity": Toxicity(
                    cats=kept["cats"],
                    dogs=kept["dogs"],
                    children=kept["children"],
                    note=out.toxicity.note,
                )
            }
        )
    return out, tuple(flags)


def profile_from_output(
    key: str, out: SpeciesProfileOutput, seed: SeedRow | None, flags: tuple[ProfileFlag, ...]
) -> SpeciesProfile:
    """The profile of a generated answer (already repaired and seed-checked); id, version and time are
    filled in when it is stored. `reviewed` only for a reviewed seed row and no flags (rule 7)."""
    return SpeciesProfile(
        species_key=SpeciesKey(key),
        profile_id=None,
        version=0,
        level=level_of(key),
        source=ProfileSource.generated,
        reviewed=bool(seed is not None and seed.reviewed and not flags),
        flags=flags,
        scientific_name=out.scientific_name,
        common_name=out.common_name,
        light_class=out.light_class,
        sun_tolerance=out.sun_tolerance,
        watering_sensitivity=out.watering_sensitivity,
        base_intervals=_intervals(out.growing_interval_days, out.rest_interval_days),
        watering_method=out.watering_method,
        amount_guidance=out.amount_guidance,
        water_quality_sensitive=out.water_quality_sensitive,
        water_quality_note=out.water_quality_note,
        humidity_need=out.humidity_need,
        misting_helps=out.misting_helps,
        min_temperature_c=out.min_temperature_c,
        max_temperature_c=out.max_temperature_c,
        frost_tender=out.frost_tender,
        feeding_months=out.feeding_months,
        feeding_interval_days=out.feeding_interval_days,
        repot_interval_months=out.repot_interval_months,
        dormancy_months=out.dormancy_months,
        dormancy_signs=out.dormancy_signs,
        pests=out.pests,
        toxicity=out.toxicity,
        crown_rot_prone=out.crown_rot_prone,
        common_problems=out.common_problems,
        recovery_signs=out.recovery_signs,
        created_at=None,
    )
