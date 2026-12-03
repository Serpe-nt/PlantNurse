"""Acceptance 19: the Chat conformance suite (tests/contracts/ai_routes.py) against the real chat on a migrated
SQLite file, with the shared fake Claude client behind the real gateway."""

from __future__ import annotations

import pytest

from plantnurse.ai.ledger_queries import SqlLedgerQueries
from plantnurse.domain.ai import Chat
from tests.ai.chat.conftest import ChatArrange, Rig
from tests.contracts.ai_routes import ChatConformance
from tests.contracts.subject import Subject


class TestChatConformance(ChatConformance):
    @pytest.fixture
    def subject(self, rig: Rig, queries: SqlLedgerQueries) -> Subject[Chat]:
        return Subject(impl=rig.chat, clock=rig.clock, arrange=ChatArrange(rig, queries))
