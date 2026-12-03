"""The output check (art.md rule 11) and what it cannot see."""

from __future__ import annotations

import io

import pytest
from PIL import Image, features

from plantnurse.art.imagecheck import check_image
from tests.art import images

SIZE = (256, 320)


def test_a_varied_picture_passes_in_every_accepted_format() -> None:
    assert check_image(images.good(SIZE, "a"), SIZE) is not None
    jpeg = check_image(images.good(SIZE, "a", "JPEG"), SIZE)
    assert jpeg is not None
    assert jpeg.extension == "jpg"
    if features.check("webp"):
        webp = check_image(images.good(SIZE, "a", "WEBP"), SIZE)
        assert webp is not None
        assert webp.extension == "webp"
    png = check_image(images.good(SIZE, "a"), SIZE)
    assert png is not None
    assert (png.extension, png.width, png.height) == ("png", 256, 320)


@pytest.mark.parametrize(
    "data",
    [b"", b"not an image at all", images.good(SIZE, "t")[:200]],
    ids=["empty", "garbage", "truncated"],
)
def test_an_empty_or_undecodable_result_is_rejected(data: bytes) -> None:
    assert check_image(data, SIZE) is None


def test_a_wrong_size_is_rejected() -> None:
    assert check_image(images.good((64, 64), "a"), SIZE) is None
    assert check_image(images.good((320, 256), "a"), SIZE) is None


def test_a_nearly_uniform_picture_is_rejected_at_the_documented_threshold() -> None:
    assert check_image(images.uniform(SIZE), SIZE) is None
    assert check_image(images.two_tone(SIZE, 100, 107), SIZE) is None  # stdev 3.5
    assert check_image(images.two_tone(SIZE, 100, 109), SIZE) is not None  # stdev 4.5


def test_a_format_outside_png_jpeg_webp_is_rejected() -> None:
    out = io.BytesIO()
    Image.effect_noise(SIZE, 60).save(out, format="GIF")
    assert check_image(out.getvalue(), SIZE) is None


def test_drawn_letters_pass_the_check() -> None:
    """The documented limit: the check cannot see lettering. Approval is the gate."""
    assert check_image(images.lettered(SIZE), SIZE) is not None
