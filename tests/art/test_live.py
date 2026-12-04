"""Live check of Meta's Muse Image: one image, real money ($0.01). Skipped unless --run-live is given.

Run it once the owner has approved spending credit (see the T43 report):

    META_API_KEY=<key> uv run pytest tests/art/test_live.py --run-live -s

It makes one generation request for the backdrop subject, prints the pixel size Meta returned for the
4:5 aspect ratio and checks that it decodes. It stores nothing and touches no database.
"""

from __future__ import annotations

import io
import os
from collections.abc import Iterator

import pytest
from PIL import Image

from plantnurse.art.imagecheck import check_image
from plantnurse.art.probe import check_meta_key
from plantnurse.art.prompts import prompt_for
from plantnurse.art.provider import MetaProvider
from plantnurse.domain.art import ART_SIZES
from plantnurse.domain.enums import ArtKind

pytestmark = pytest.mark.live


@pytest.fixture(autouse=True)
def _no_network() -> Iterator[None]:
    # Shadows the autouse fixture of tests/conftest.py for this module only: a live test needs the network.
    yield


async def test_one_real_image_and_the_key_check() -> None:
    key = os.environ.get("META_API_KEY")
    if not key:
        pytest.skip("META_API_KEY is not set")
    import httpx

    async with httpx.AsyncClient() as client:
        print("key check:", await check_meta_key(key, client))
    provider = MetaProvider(key)
    try:
        size = ART_SIZES[ArtKind.card_backdrop]
        data = await provider.generate(prompt_for("backdrop:1"), size)
    finally:
        await provider.aclose()
    returned = Image.open(io.BytesIO(data)).size
    print(f"asked {size[0]}x{size[1]}, Meta returned {returned[0]}x{returned[1]}")
    assert check_image(data, returned) is not None
    assert returned == size, (
        "Meta's native size differs from ART_SIZES: report it to the Chief (art.md)"
    )
