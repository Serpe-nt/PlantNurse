"""The output check (art.md rule 11) and what it cannot see."""

from __future__ import annotations

import io

import pytest
from PIL import Image, features

from plantnurse.art.imagecheck import check_image, fit_to_size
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


def test_a_wrong_ratio_or_a_smaller_picture_is_rejected() -> None:
    assert check_image(images.good((64, 64), "a"), SIZE) is None
    assert check_image(images.good((320, 256), "a"), SIZE) is None  # wrong ratio
    assert check_image(images.good((128, 160), "a"), SIZE) is None  # right ratio, too small
    assert check_image(images.good((256, 319), "a"), SIZE) is None  # one dimension too small


def test_a_larger_picture_passes_within_one_percent_of_the_ratio() -> None:
    assert check_image(images.good((512, 640), "a"), SIZE) is not None  # exact ratio
    assert check_image(images.good((512, 645), "a"), SIZE) is not None  # 0.8 % off
    assert check_image(images.good((512, 650), "a"), SIZE) is None  # 1.6 % off
    assert check_image(images.good((512, 630), "a"), SIZE) is None  # 1.6 % off the other way


def _png(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


def test_fit_to_size_gives_a_png_of_exactly_the_size_and_is_deterministic() -> None:
    for source in ((512, 645), (519, 640), (256, 320), (1024, 1280)):
        data = images.good(source, "fit", "JPEG")
        out = fit_to_size(data, SIZE)
        assert _png(out).format == "PNG"
        assert _png(out).size == SIZE
        assert fit_to_size(data, SIZE) == out


def test_fit_to_size_crops_the_centre_before_resizing() -> None:
    wide = Image.new("RGB", (400, 320), (0, 0, 255))  # 80 px of red either side of a blue centre
    wide.paste((255, 0, 0), (0, 0, 72, 320))
    wide.paste((255, 0, 0), (328, 0, 400, 320))
    out = io.BytesIO()
    wide.save(out, format="PNG")
    result = _png(fit_to_size(out.getvalue(), (256, 320))).convert("RGB")  # centre 256 x 320
    assert result.getpixel((0, 160)) == (0, 0, 255)
    assert result.getpixel((255, 160)) == (0, 0, 255)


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
