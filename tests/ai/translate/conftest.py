"""Fixtures of the translation tests: the real store and job on a migrated SQLite database, the shared fake
Claude client behind the real gateway, and the app container with the services fakes for the wiring tests.
The chat rig of tests/ai/chat is reused for the chat-language tests."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

import pytest

from plantnurse.ai.gateway import Gateway
from plantnurse.ai.translations import SqlTranslations
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Container, Database
from plantnurse.domain.ai import TranslateItem, TranslateOutput
from plantnurse.domain.enums import Language
from plantnurse.domain.services import Household, Users
from tests.ai.chat.conftest import rig, wired  # noqa: F401  (fixtures reused by the chat-language tests)
from tests.fakes.claude_client import FakeClaudeClient, Ok, Usage, ok
from tests.fakes.plugin_core import FakeWorld

UK = Language.uk


def answer(*texts: str, ids: Sequence[int] | None = None, usage: Usage | None = None) -> Ok:
    """A scripted translate answer: item i (1-based, or the given ids) carries texts[i - 1]."""
    numbers = ids if ids is not None else range(1, len(texts) + 1)
    items = tuple(TranslateItem(id=n, text=t) for n, t in zip(numbers, texts, strict=True))
    return ok(TranslateOutput(items=items), usage)


@pytest.fixture
def translations(db: Database, gateway: Gateway, manual_clock: ManualClock) -> SqlTranslations:
    return SqlTranslations(db=db, gateway=gateway, clock=manual_clock)


@pytest.fixture
async def container(
    migrated_db: Settings,
    manual_clock: ManualClock,
    fake_services: FakeWorld,
    fake: FakeClaudeClient,
) -> AsyncIterator[Container]:
    """The real ai wiring on a migrated database; Household and Users from the services fakes."""
    app = build_app(migrated_db, manual_clock, None, fake, packages=["plantnurse.ai"])
    app.container.provide(Household, fake_services.services.household)
    app.container.provide(Users, fake_services.services.users)
    yield app.container
    await app.container.db.close()
