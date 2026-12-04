"""Fixtures of the reference-set tests: the committed set and recordings, and a replay helper."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from plantnurse.ai.evaluation.cases import IdentifyCase, ReferenceSet, load_set
from plantnurse.ai.evaluation.recordings import Recordings, load_recordings
from plantnurse.ai.reference import DEFAULT_IMAGE_DIR
from tests.ai.reference.harness import Harness

REFERENCE_DIR = Path(__file__).parent
RECORDED_DIR = REFERENCE_DIR / "recorded"
SET_DIR = REFERENCE_DIR / "set"
NO_IMAGES = (
    REFERENCE_DIR / "no-images-here"
)  # never exists: replay tests do not depend on fetched photographs


# The folder a replay reads photographs from: the fetched one when every photograph of the manifest is in it,
# else a folder that does not exist, so the identify kind is skipped cleanly (a checkout without data/).
FETCHED = all(
    (DEFAULT_IMAGE_DIR / f).is_file()
    for c in load_set(SET_DIR).cases
    if isinstance(c, IdentifyCase)
    for f in c.image_files
)
IMAGES = DEFAULT_IMAGE_DIR if FETCHED else NO_IMAGES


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
