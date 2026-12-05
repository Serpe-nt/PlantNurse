"""Fixtures of the end-to-end tests: e2e (a started harness with the household loaded) and e2e_factory."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Any

import pytest

from tests.e2e.harness import Harness, start_harness


@pytest.fixture
async def e2e(tmp_path: Path) -> AsyncIterator[Harness]:
    async with start_harness(tmp_path) as harness:
        yield harness


@pytest.fixture
def e2e_factory(tmp_path: Path) -> Callable[..., AbstractAsyncContextManager[Harness]]:
    """start_harness bound to this test's temporary folder: use it for a non-default household or switches."""

    def make(**kwargs: Any) -> AbstractAsyncContextManager[Harness]:
        return start_harness(tmp_path, **kwargs)

    return make
