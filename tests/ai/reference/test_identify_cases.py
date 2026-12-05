"""The identification cases of an adopted manifest run through the real identifier on the fake client."""

from __future__ import annotations

from pathlib import Path

import pytest

from plantnurse.ai.evaluation.cases import IdentifyCase, SyntheticImage
from plantnurse.ai.evaluation.recordings import Recordings
from tests.ai.reference.harness import Harness, synthetic_jpeg
from tests.fakes.factories_edges import identify_output

CASE = IdentifyCase(
    id="identify-ficus-1",
    title="A potted ficus",
    source={
        "name": "Wikimedia Commons",
        "ref": "File:A.jpg",
        "url": "https://commons.wikimedia.org/wiki/File:A.jpg",
    },
    image_files=("ficus/A.jpg",),
    genus="ficus",
    licence="CC0",
)


def recording(*names: str) -> Recordings:
    answer = identify_output(0.9, 0.5, names=list(names)).model_dump(mode="json")
    return Recordings({CASE.id: {"identify": answer}})


async def graded(tmp_path: Path, *names: str) -> bool:
    folder = tmp_path / "ficus"
    folder.mkdir()
    (folder / "A.jpg").write_bytes(synthetic_jpeg(SyntheticImage(pattern="noise", seed=1)))
    async with Harness(recordings=recording(*names), image_dir=tmp_path) as h:
        h._script(recording(*names).of(CASE.id))  # what run() does before it hands over a case
        grade = await h._identify(CASE)
    (check,) = grade.checks
    return check.before


async def test_the_true_genus_among_the_top_three_scores(tmp_path: Path) -> None:
    assert await graded(tmp_path, "Ficus lyrata", "Monstera deliciosa") is True


async def test_another_genus_scores_wrong(tmp_path: Path) -> None:
    assert await graded(tmp_path, "Monstera deliciosa", "Philodendron hederaceum") is False


async def test_a_missing_image_file_says_how_to_fetch_it(tmp_path: Path) -> None:
    async with Harness(
        recordings=recording("Ficus lyrata", "Monstera deliciosa"), image_dir=tmp_path
    ) as h:
        with pytest.raises(FileNotFoundError, match="fetch_reference_images"):
            await h._identify(CASE)
