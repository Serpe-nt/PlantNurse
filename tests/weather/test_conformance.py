"""Acceptance 15: the Weather conformance suite (geocoding included) against the real implementation."""

from __future__ import annotations

import pytest

from plantnurse.clock import ManualClock
from plantnurse.domain.light_weather import Weather
from tests.contracts.light_weather import WeatherConformance
from tests.contracts.subject import Subject
from tests.weather.arrange import WeatherWorldArrange
from tests.weather.conftest import World


class TestRealWeatherConformance(WeatherConformance):
    @pytest.fixture
    def subject(self, world: World, manual_clock: ManualClock) -> Subject[Weather]:
        return Subject(impl=world.service, clock=manual_clock, arrange=WeatherWorldArrange(world))
