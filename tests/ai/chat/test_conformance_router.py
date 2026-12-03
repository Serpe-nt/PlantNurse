"""Acceptance 19: the Router conformance suite against the real router."""

from __future__ import annotations

import pytest

from plantnurse.ai.ledger_queries import SqlLedgerQueries
from plantnurse.domain.ai import Router
from tests.ai.chat.conftest import ChatArrange, Rig
from tests.contracts.ai_routes import RouterConformance
from tests.contracts.subject import Subject


class TestRouterConformance(RouterConformance):
    @pytest.fixture
    def subject(self, rig: Rig, queries: SqlLedgerQueries) -> Subject[Router]:
        return Subject(impl=rig.router, clock=rig.clock, arrange=ChatArrange(rig, queries))
