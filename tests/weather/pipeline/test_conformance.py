"""Acceptance 12: the Light conformance suite against the real implementation."""

from __future__ import annotations

import pytest

from plantnurse.clock import ManualClock
from plantnurse.domain.light_weather import Light
from tests.contracts.light_weather import LightConformance
from tests.contracts.subject import Subject
from tests.weather.pipeline.arrange import LightWorldArrange
from tests.weather.pipeline.support import Lab


class TestRealLightConformance(LightConformance):
    @pytest.fixture
    def subject(self, lab: Lab, manual_clock: ManualClock) -> Subject[Light]:
        return Subject(impl=lab.svc, clock=manual_clock, arrange=LightWorldArrange(lab))
