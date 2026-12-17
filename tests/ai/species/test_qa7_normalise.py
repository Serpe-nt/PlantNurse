"""QA7 species keys: symbols never become letters, guillemets quote cultivars, a cut key has no trailing space."""

from __future__ import annotations

import pytest

from plantnurse.ai.species import normalise
from plantnurse.ai.species_seed import load_seed

TM, NUMERO, REG = chr(0x2122), chr(0x2116), chr(0xAE)
LOW9, LEFT, RIGHT = chr(0x201E), chr(0xAB), chr(0xBB)


@pytest.mark.parametrize("sign", [TM, NUMERO, REG])
def test_a_symbol_is_not_folded_into_letters(sign: str) -> None:
    assert normalise(f"Monstera{sign} deliciosa") == "monstera deliciosa"
    assert normalise(f"Pothos{sign} Marble Queen") == normalise("Pothos Marble Queen")


def test_a_superscript_digit_is_a_separator_not_part_of_a_token() -> None:
    assert normalise("Ficus" + chr(0xB2) + " lyrata") == normalise("Ficus lyrata") == "ficus lyrata"
    assert normalise("Ficus lyrata" + chr(0xB9)) == "ficus lyrata"


def test_the_trademark_key_reaches_the_genus_seed_row() -> None:
    seed = load_seed()
    assert seed.profile_key(normalise(f"Monstera{TM} deliciosa")) == seed.profile_key(
        normalise("Monstera deliciosa")
    )


@pytest.mark.parametrize(
    ("name", "key"),
    [
        (f"Монстера {LEFT}Таї{RIGHT}", "монстера"),
        (f"Ficus {LEFT}Audrey{RIGHT}", "ficus"),
        (f"Кактус {LEFT}зелений{RIGHT} опунція", "кактус опунція"),
        (f"Ficus {LOW9}Audrey{chr(0x201C)}", "ficus"),
    ],
)
def test_guillemets_and_low_quotes_drop_the_cultivar(name: str, key: str) -> None:
    assert normalise(name) == key == normalise(name.replace(LEFT, "'").replace(RIGHT, "'"))


def test_a_cut_key_equals_its_own_normalisation() -> None:
    key = normalise("Ж" * 63 + " абв")
    assert key == key.strip() and normalise(key) == key
