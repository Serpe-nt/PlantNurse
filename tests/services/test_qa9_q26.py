"""QA9 Q26: photo intake keeps accepting the phone-sized pictures 1.0.0 accepted."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from plantnurse.services.common.constants import MAX_IMAGE_PIXELS
from plantnurse.services.photos import images


def test_a_decodable_42_megapixel_jpeg_is_accepted_at_intake() -> None:
    buf = io.BytesIO()
    Image.new("L", (7500, 5600), 128).save(buf, format="JPEG", quality=30)
    encoded = images.clean_original(buf.getvalue())
    assert encoded.media_type == images.JPEG
    assert encoded.width * encoded.height == 42_000_000


def test_the_cap_still_covers_a_48_megapixel_phone_photo_and_still_bounds_memory() -> None:
    assert 8000 * 6000 <= MAX_IMAGE_PIXELS < 200_000_000


def test_a_picture_over_the_cap_is_still_refused_before_decoding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (300, 200), (1, 2, 3)).save(buf, format="PNG")
    monkeypatch.setattr(images, "MAX_IMAGE_PIXELS", 300 * 200 - 1)
    with pytest.raises(images.NotAnImage):
        images.clean_original(buf.getvalue())
