"""The seed table and the synonym list (acceptance 9, 10): loaded, validated, sourced, reviewed by the owner."""

from __future__ import annotations

import pytest

from plantnurse.ai.species_seed import (
    SeedError,
    SeedRow,
    SeedTable,
    load_seed,
    load_synonym_rows,
    parse_seed,
)
from plantnurse.domain.enums import LightClass, SunTolerance, ToxicityLevel, WateringSensitivity


def test_the_seed_table_loads_with_at_least_forty_rows() -> None:
    table = load_seed()
    assert len(table.rows) >= 40


def test_every_row_has_a_source_and_was_reviewed_by_the_owner() -> None:
    for row in load_seed().rows.values():
        assert row.reviewed is True, row.key
        assert "reviewed by the owner 2026-12-04" in row.source, row.key
        assert "RHS" in row.source and "ASPCA" in row.source, (
            row.key
        )  # one named reference per column


def test_every_row_has_typed_classes() -> None:
    for row in load_seed().rows.values():
        assert isinstance(row.light_class, LightClass) and isinstance(
            row.sun_tolerance, SunTolerance
        )
        assert isinstance(row.watering_sensitivity, WateringSensitivity)
        assert isinstance(row.toxicity_cats, ToxicityLevel)


def test_species_rows_exist_only_under_a_genus_that_differs_by_species() -> None:
    table = load_seed()
    species_rows = [r for r in table.rows.values() if " " in r.key]
    assert species_rows
    for row in species_rows:
        assert table.rows[row.genus].care_differs is True


def test_row_and_profile_key_lookups() -> None:
    table = load_seed()
    assert table.profile_key("ficus lyrata") == "ficus"
    assert table.profile_key("dracaena marginata") == "dracaena marginata"
    assert table.profile_key("ficus") == "ficus"
    assert table.row_for("dracaena trifasciata") is not table.row_for("dracaena marginata")
    assert table.row_for("dracaena marginata") is table.rows["dracaena"]
    assert table.row_for("nosuchgenus") is None


def test_synonyms_load_with_sources_and_point_at_normalised_keys() -> None:
    rows = load_synonym_rows()
    assert len(rows) >= 20
    assert len({r.synonym for r in rows}) == len(rows)
    assert all(r.source and r.synonym != r.species_key for r in rows)


def row(key: str, **changes: object) -> SeedRow:
    base: dict[str, object] = {
        "key": key,
        "light_class": LightClass.medium,
        "sun_tolerance": SunTolerance.low,
        "watering_sensitivity": WateringSensitivity.average,
        "toxicity_cats": ToxicityLevel.unknown,
        "toxicity_dogs": ToxicityLevel.unknown,
        "toxicity_children": ToxicityLevel.unknown,
        "care_differs": False,
        "source": "test",
        "reviewed": False,
    }
    return SeedRow(**{**base, **changes})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "rows",
    [
        [row("ficus"), row("ficus")],  # duplicate key
        [row("Ficus")],  # not normalised
        [row("ficus", source=" ")],  # no source
        [row("ficus lyrata")],  # a species row without its genus row
        [row("ficus"), row("ficus lyrata")],  # genus row does not say care differs
    ],
)
def test_a_malformed_table_is_rejected(rows: list[SeedRow]) -> None:
    with pytest.raises(SeedError):
        SeedTable(rows)


def test_a_bad_boolean_is_rejected() -> None:
    header = (
        "genus,light_class,sun_tolerance,watering_sensitivity,toxicity_cats,toxicity_dogs,"
        "toxicity_children,care_differs_by_species,source,reviewed\n"
    )
    with pytest.raises(SeedError):
        parse_seed(header + "ficus,medium,low,average,unknown,unknown,unknown,maybe,src,false\n")
