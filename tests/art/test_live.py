"""Live check of Meta's Muse Image: one image, real money ($0.01). Skipped unless --run-live is given.

Run it once the owner has approved spending credit (see the T43 report):

    META_API_KEY=<key> uv run pytest tests/art/test_live.py --run-live -s

It makes one generation request for the backdrop subject, prints the pixel size Meta returned for the
4:5 aspect ratio, then runs the library's own acceptance and resize (`check_image`, `fit_to_size`) and
checks the result is exactly the kind's size. It stores nothing and touches no database.
"""

from __future__ import annotations

import io
import os

import pytest
from PIL import Image

from plantnurse.art.imagecheck import check_image, fit_to_size
from plantnurse.art.probe import check_meta_key
from plantnurse.art.prompts import prompt_for
from plantnurse.art.provider import MetaProvider
from plantnurse.domain.art import ART_SIZES
from plantnurse.domain.enums import ArtKind

pytestmark = pytest.mark.live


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
    checked = check_image(data, size)  # the library's acceptance: ratio within 1 %, not smaller
    assert checked is not None, (
        f"Meta's {returned[0]}x{returned[1]} result is not accepted for {size}"
    )
    stored = data if returned == size else fit_to_size(data, size)  # as the library stores it
    assert Image.open(io.BytesIO(stored)).size == size
    assert check_image(stored, size) is not None
