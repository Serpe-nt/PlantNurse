"""The registry against the bot-framework conformance suites, and the drain (section 4)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

import pytest

from plantnurse.bot.registry import BotRegistryImpl
from plantnurse.clock import ManualClock
from plantnurse.container import Container
from plantnurse.domain.bot_framework import BotDrain, BotExtensions, BotRegistry
from tests.bot.conftest import Harness
from tests.contracts.bot_framework import (
    BotDrainConformance,
    BotExtensionsConformance,
    BotRegistryConformance,
)
from tests.contracts.subject import Subject
from tests.fakes.plugin_core import START


def new_registry() -> BotRegistryImpl:
    # the registry only hands the container to extension views; the suites never read it
    return BotRegistryImpl(cast(Container, None))


class TestBotExtensions(BotExtensionsConformance):
    @pytest.fixture
    def subject(self) -> Subject[BotExtensions]:
        registry = new_registry()
        return Subject(
            impl=registry.extensions("plants"), clock=ManualClock(START), arrange=registry
        )


class TestBotRegistry(BotRegistryConformance):
    @pytest.fixture
    def subject(self) -> Subject[BotRegistry]:
        registry: BotRegistry = new_registry()
        return Subject(impl=registry, clock=ManualClock(START), arrange=None)


class TestBotDrain(BotDrainConformance):
    @pytest.fixture
    async def subject(self, make_harness: Callable[..., Any]) -> Subject[BotDrain]:
        h: Harness = await make_harness()
        return Subject(impl=h.drain, clock=h.clock, arrange=None)
