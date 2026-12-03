"""Acceptance 12: the ArtLibrary conformance suite against the real implementation."""

from __future__ import annotations

import pytest

from plantnurse.domain.art import ArtLibrary
from tests.art.arrange import ArtWorld
from tests.contracts.art import ArtLibraryConformance
from tests.contracts.subject import Subject


class TestRealArtLibraryConformance(ArtLibraryConformance):
    @pytest.fixture
    def subject(self, world: ArtWorld) -> Subject[ArtLibrary]:
        return Subject(impl=world.service, clock=world.clock, arrange=world.arrange)
