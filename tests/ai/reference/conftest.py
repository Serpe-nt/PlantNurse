"""Fixtures of the reference-set tests: the committed set and recordings, and a replay helper."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from plantnurse.ai.evaluation.cases import ReferenceSet, load_set
from plantnurse.ai.evaluation.recordings import Recordings, load_recordings
from tests.ai.reference.harness import Harness

REFERENCE_DIR = Path(__file__).parent
RECORDED_DIR = REFERENCE_DIR / "recorded"
SET_DIR = REFERENCE_DIR / "set"


@pytest.fixture(scope="session")
def reference_set() -> ReferenceSet:
    return load_set(SET_DIR)


@pytest.fixture(scope="session")
def recordings() -> Recordings:
    return load_recordings(RECORDED_DIR)


@pytest.fixture
async def harness() -> AsyncIterator[Harness]:
    async with Harness() as h:
        yield h
