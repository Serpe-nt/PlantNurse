"""Acceptance 13: the Render conformance suite against the real implementation."""

from __future__ import annotations

import pytest

from plantnurse.domain.render import Render
from tests.contracts.render import RenderConformance
from tests.contracts.subject import Subject
from tests.render.conftest import RenderArrange, World


class TestRealRenderConformance(RenderConformance):
    @pytest.fixture
    def subject(self, world: World) -> Subject[Render]:
        return Subject(impl=world.render, clock=world.clock, arrange=RenderArrange(world))
