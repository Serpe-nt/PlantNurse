"""Typed sizes: the table of what is accepted for a pot and for the plant itself."""

from __future__ import annotations

import math

import pytest

from plantnurse.bot.plants.sizes import parse_cm, parse_pot


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("18", (18.0, None)),
        ("18 cm", (18.0, None)),
        ("18 x 16", (18.0, 16.0)),
        ("18x16", (18.0, 16.0)),
        ("18X16", (18.0, 16.0)),
        ("18 × 16", (18.0, 16.0)),  # noqa: RUF001
        ("18*16", (18.0, 16.0)),
        ("  18 * 16  ", (18.0, 16.0)),
        ("18,5 x 16.5", (18.5, 16.5)),
        ("1", (1.0, None)),
        ("200 x 200", (200.0, 200.0)),
        ("18 \u0445 16", (18.0, 16.0)),  # Cyrillic kha as the sign
        ("18\u042516", (18.0, 16.0)),
        ("18 \u0441\u043c", (18.0, None)),
        ("18 × 16 \u0441\u043c", (18.0, 16.0)),  # noqa: RUF001
        ("18\u0441\u043c", (18.0, None)),
    ],
)
def test_a_round_pot_is_a_width_and_an_optional_height(
    typed: str, expected: tuple[float, float | None]
) -> None:
    assert parse_pot(typed) == expected


@pytest.mark.parametrize(
    ("typed", "width", "height"), [("20 x 20 x 15", 22.6, 15.0), ("20x15x10", 19.5, 10.0)]
)
def test_a_square_or_rectangular_pot_becomes_the_round_width_of_equal_area(
    typed: str, width: float, height: float
) -> None:
    parsed = parse_pot(typed)
    assert parsed == (width, height)
    side_a, side_b, _ = (float(n) for n in typed.replace(" ", "").split("x"))
    assert math.pi * (width / 2) ** 2 == pytest.approx(side_a * side_b, rel=0.01)


@pytest.mark.parametrize(
    "typed",
    [
        "",
        "abc",
        "x",
        "18 x",
        "x 16",
        "0",
        "0.5",
        "-5",
        "201",
        "18 x 201",
        "18 x 16 x 201",
        "1 x 2 x 3 x 4",
        "18 y 16",
        "nan",
        "inf",
        "18..5",
        "200 x 200 x 10",  # 225.7 cm round: past the services' limit
    ],
)
def test_a_pot_size_outside_one_to_two_hundred_or_not_a_size_is_refused(typed: str) -> None:
    assert parse_pot(typed) is None


@pytest.mark.parametrize(
    ("typed", "maximum", "expected"),
    [
        ("60", 1000, 60.0),
        ("1", 1000, 1.0),
        ("1000", 1000, 1000.0),
        ("45,5", 500, 45.5),
        ("1001", 1000, None),
        ("0", 1000, None),
        ("501", 500, None),
        ("abc", 500, None),
        ("nan", 500, None),
    ],
)
def test_one_number_of_centimetres(typed: str, maximum: float, expected: float | None) -> None:
    assert parse_cm(typed, maximum) == expected
