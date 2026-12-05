"""Fixtures of the end-to-end tests: e2e (a started harness with the household loaded) and e2e_factory."""

from __future__ import annotations

import os

# One BLAS thread: the light model's matrix work gains nothing from 32 spinning threads (a run used 44 s of
# CPU for 12 s of work) and they starve every other test process on the machine. Must be set before numpy loads.
for _name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_name, "1")

from collections.abc import AsyncIterator, Callable  # noqa: E402
from contextlib import AbstractAsyncContextManager  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any  # noqa: E402

import pytest  # noqa: E402

from tests.e2e.harness import Harness, start_harness  # noqa: E402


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
