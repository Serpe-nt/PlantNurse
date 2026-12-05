"""The genus seed table and the synonym list (ai-routes.md SpeciesKnowledge rules 2, 6, 7 and 13).

`ai/data/genus_seed.csv` grounds and cross-checks generated profiles; every row is `reviewed = true`:
the owner reviewed all of them as they stand on 2026-12-04 (recorded in each row's source column). A key with two words is a species row, allowed only for a genus whose row says
care differs by species. `ai/data/synonyms.csv` maps renamed genera and species to one key.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from importlib import resources
from types import MappingProxyType

from plantnurse.domain.enums import LightClass, SunTolerance, ToxicityLevel, WateringSensitivity

_DATA = resources.files("plantnurse.ai") / "data"
_KEY = re.compile(r"^[a-z]+(?: [a-z]+(?:-[a-z]+)?)?$")


class SeedError(ValueError):
    """The seed table or the synonym list is malformed (a packaging bug, caught by a test)."""


@dataclass(frozen=True)
class SeedRow:
    key: str  # a genus, or "genus epithet" for a species row
    light_class: LightClass
    sun_tolerance: SunTolerance
    watering_sensitivity: WateringSensitivity
    toxicity_cats: ToxicityLevel
    toxicity_dogs: ToxicityLevel
    toxicity_children: ToxicityLevel
    care_differs: bool
    source: str
    reviewed: bool

    @property
    def genus(self) -> str:
        return self.key.split(" ")[0]


@dataclass(frozen=True)
class SynonymRow:
    synonym: str
    species_key: str
    source: str


def _bool(text: str) -> bool:
    if text not in ("true", "false"):
        raise SeedError("a boolean column holds true or false")
    return text == "true"


def _rows(name: str) -> list[dict[str, str]]:
    text = (_DATA / name).read_text(encoding="utf-8")
    return list(csv.DictReader(io.StringIO(text)))


class SeedTable:
    def __init__(self, rows: Iterable[SeedRow]) -> None:
        by_key: dict[str, SeedRow] = {}
        for row in rows:
            if row.key in by_key or not _KEY.match(row.key):
                raise SeedError("seed keys are unique lower-case genus or genus-epithet names")
            if not row.source.strip():
                raise SeedError("every seed row cites a source")
            by_key[row.key] = row
        for row in by_key.values():
            genus_row = by_key.get(row.genus)
            if " " in row.key and (genus_row is None or not genus_row.care_differs):
                raise SeedError("a species row needs a genus row that says care differs by species")
        self.rows: Mapping[str, SeedRow] = MappingProxyType(by_key)

    def row_for(self, key: str) -> SeedRow | None:
        """The species row for `key` when one exists, else its genus row, else None."""
        return self.rows.get(key) or self.rows.get(key.split(" ")[0])

    def profile_key(self, key: str) -> str:
        """The key a profile is stored under: the genus, unless its seed row says care differs by species."""
        genus, _, rest = key.partition(" ")
        row = self.rows.get(genus)
        return key if rest and row is not None and row.care_differs else genus


def parse_seed(text: str) -> SeedTable:
    rows = [
        SeedRow(
            key=r["genus"],
            light_class=LightClass(r["light_class"]),
            sun_tolerance=SunTolerance(r["sun_tolerance"]),
            watering_sensitivity=WateringSensitivity(r["watering_sensitivity"]),
            toxicity_cats=ToxicityLevel(r["toxicity_cats"]),
            toxicity_dogs=ToxicityLevel(r["toxicity_dogs"]),
            toxicity_children=ToxicityLevel(r["toxicity_children"]),
            care_differs=_bool(r["care_differs_by_species"]),
            source=r["source"],
            reviewed=_bool(r["reviewed"]),
        )
        for r in csv.DictReader(io.StringIO(text))
    ]
    return SeedTable(rows)


@cache
def load_seed() -> SeedTable:
    return parse_seed((_DATA / "genus_seed.csv").read_text(encoding="utf-8"))


@cache
def load_synonym_rows() -> tuple[SynonymRow, ...]:
    rows = tuple(
        SynonymRow(r["synonym"], r["species_key"], r["source"]) for r in _rows("synonyms.csv")
    )
    if len({r.synonym for r in rows}) != len(rows) or not all(
        _KEY.match(r.synonym) and _KEY.match(r.species_key) and r.source for r in rows
    ):
        raise SeedError("synonyms are unique normalised keys with a source")
    return rows
