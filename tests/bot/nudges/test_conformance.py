"""NudgeSinkConformance run against the bot's real sink and the recording transport."""

from __future__ import annotations

import pytest

from plantnurse.domain.nudges import NudgeSink
from tests.bot.nudges.conftest import BotArrange, Harness
from tests.contracts.nudges import NudgeSinkConformance
from tests.contracts.subject import Subject


class TestBotNudgeSink(NudgeSinkConformance):
    @pytest.fixture
    async def subject(self, nudge_harness: Harness) -> Subject[NudgeSink]:
        h = nudge_harness
        return Subject(impl=h.app.container.get(NudgeSink), clock=h.clock, arrange=BotArrange(h))
