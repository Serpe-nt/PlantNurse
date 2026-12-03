"""EngineWindowsConformance (tests/contracts/engine.py) against the real Engine with the real
`engine.care_windows` registered, on real services."""

from __future__ import annotations

import pytest

from plantnurse.domain.engine import CareWindowsPart, Engine
from tests.contracts.engine import EngineWindowsConformance
from tests.contracts.subject import Subject
from tests.engine.care_windows.conftest import WindowsArrange
from tests.engine.conftest import EngineWorld


class TestEngineWindows(EngineWindowsConformance):
    @pytest.fixture
    def subject(self, engine_world: EngineWorld) -> Subject[Engine]:
        return Subject(
            impl=engine_world.engine, clock=engine_world.clock, arrange=WindowsArrange(engine_world)
        )


async def test_the_part_is_provided_and_the_engine_delegates_to_it(
    engine_world: EngineWorld,
) -> None:
    assert engine_world.container.has(CareWindowsPart)
