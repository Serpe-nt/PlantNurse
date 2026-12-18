"""QA round 9, Q27: a real 48 MP phone photo is accepted; a picture past the cap is still refused."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from plantnurse.services.common.constants import MAX_IMAGE_PIXELS
from plantnurse.services.photos import images


def _jpeg(width: int, height: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), (30, 120, 40)).save(out, format="JPEG", quality=50)
    return out.getvalue()


def test_a_48_megapixel_phone_photo_is_accepted() -> None:
    data = _jpeg(8064, 6048)
    assert len(data) < 20 * 1024 * 1024  # inside the Bot API download limit
    encoded = images.clean_original(data)
    assert (encoded.width, encoded.height) == (8064, 6048)


def test_a_picture_past_the_cap_is_still_refused_from_its_header() -> None:
    assert MAX_IMAGE_PIXELS >= 8064 * 6048
    with pytest.raises(images.NotAnImage):
        images.clean_original(_jpeg(8200, 8200))
