"""Fixtures of the pipeline tests: a Lab on T20's World (migrated database, event bus, fakes of
Household and Inventory, recorded-style Open-Meteo stand-in) and counters on the expensive builds."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from plantnurse import light
from plantnurse.light import integration as li
from tests.weather.conftest import World
from tests.weather.pipeline.support import Lab


@pytest.fixture
def lab(world: World) -> Lab:
    return Lab(world)


@dataclass
class Counts:
    """How often each expensive step ran since the last `reset`."""

    plant_tables: int = 0
    room_tables: int = 0
    monthly: int = 0
    evaluate: int = 0

    def reset(self) -> None:
        self.plant_tables = self.room_tables = self.monthly = self.evaluate = 0


@pytest.fixture
def counts(monkeypatch: pytest.MonkeyPatch) -> Counts:
    c = Counts()

    def wrap(module: Any, name: str, field: str) -> None:
        original: Callable[..., Any] = getattr(module, name)

        def counted(*args: Any, **kwargs: Any) -> Any:
            setattr(c, field, getattr(c, field) + 1)
            return original(*args, **kwargs)

        monkeypatch.setattr(module, name, counted)

    wrap(light, "build_plant_table", "plant_tables")
    wrap(light, "build_room_table", "room_tables")
    wrap(li, "monthly_light", "monthly")
    wrap(li, "evaluate_points", "evaluate")
    return c
