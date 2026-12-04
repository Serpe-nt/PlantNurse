"""A reference harness on the fake client, for the audit and injection tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from tests.ai.reference.harness import Harness


@pytest.fixture
async def harness() -> AsyncIterator[Harness]:
    async with Harness() as h:
        yield h
