"""Acceptance 6 and 9: the catalogue has no banners, and no prompt holds household data."""

from __future__ import annotations

import re

import pytest

from plantnurse.art import constants as C
from plantnurse.art.prompts import prompt_for, prompt_hash, subject_for
from plantnurse.domain.art import (
    AVATAR_CANDIDATES,
    BACKDROP_COUNT,
    SPLASH_CANDIDATES,
    UI_ASSETS,
    asset_kind,
)
from plantnurse.domain.enums import ArtKind
from plantnurse.domain.errors import ValidationFailed
from tests.art.arrange import ArtWorld
from tests.fakes.household import CANONICAL_HOUSEHOLD

FORBIDDEN = ("banner", "season", "weather", "nudge", "care_message", "care message")
FIXED_KEYS = (
    [f"ui:{a}.{n}" for a, n in UI_ASSETS]
    + [f"backdrop:{i}" for i in range(1, BACKDROP_COUNT + 1)]
    + [f"avatar:{i}" for i in range(1, AVATAR_CANDIDATES + 1)]
    + [f"splash:{i}" for i in range(1, SPLASH_CANDIDATES + 1)]
)
SPECIES_KEYS = sorted({p.species_key for p in CANONICAL_HOUSEHOLD.plants if p.species_key})


def test_the_catalogue_has_only_the_five_kinds_and_no_banner_of_any_kind() -> None:
    assert {k.value for k in ArtKind} == {
        "species_illustration",
        "interface_illustration",
        "card_backdrop",
        "avatar",
        "splash",
    }
    for key in [*FIXED_KEYS, *(f"species:{s}" for s in SPECIES_KEYS)]:
        kind = asset_kind(key)
        assert not any(w in key or w in kind.value for w in FORBIDDEN), key
        assert not any(w in subject_for(key).lower() for w in FORBIDDEN), key


@pytest.mark.parametrize(
    "key", ["banner:1", "season:1", "weather:1", "care_message:1", "nudge:1", "ui:care.banner"]
)
def test_a_banner_key_does_not_exist(key: str) -> None:
    with pytest.raises(ValidationFailed):
        asset_kind(key)


async def test_a_real_run_makes_no_asset_with_a_banner_key_or_kind(world: ArtWorld) -> None:
    world.arrange.add_plant("monstera deliciosa")
    report = await world.service.generate_missing(world.admin)
    assert report.generated
    for asset in report.generated:
        assert not any(w in asset.key or w in asset.kind.value for w in FORBIDDEN)


def household_values() -> list[str]:
    """Every name, place, nickname and note of the sample household."""
    h = CANONICAL_HOUSEHOLD
    values = [name for _, name, _ in h.members] + [key for key, _, _ in h.members]
    values += [str(telegram_id) for _, _, telegram_id in h.members]
    values += [h.location.city, h.location.region or "", h.location.country or ""]
    values += [room.name for room in h.rooms] + [room.horizon_note or "" for room in h.rooms]
    values += [p.nickname for p in h.plants] + [p.note for p in h.plants]
    return sorted({v for v in values if v})


def leaks(prompt: str, own_species: str | None = None) -> list[str]:
    """Household values found as whole words or phrases; the prompt's own species key is allowed."""
    text = prompt.replace(own_species, "") if own_species else prompt
    return [v for v in household_values() if re.search(rf"(?<!\w){re.escape(v)}(?!\w)", text, re.I)]


def test_the_scan_catches_a_leak() -> None:
    for value in household_values():
        assert value in leaks(f"A plant for {value} in the sun")


def test_no_prompt_holds_household_data() -> None:
    seen = 0
    for key in FIXED_KEYS:
        assert leaks(prompt_for(key)) == [], key
        seen += 1
    for species in SPECIES_KEYS:
        assert leaks(prompt_for(f"species:{species}"), species) == [], species
        seen += 1
    assert seen == len(FIXED_KEYS) + len(SPECIES_KEYS) > 20


def test_the_species_key_is_the_only_variable_part_and_is_cleaned() -> None:
    plain = prompt_for("species:monstera deliciosa")
    assert plain == f"{C.STYLE_PROMPT}\n\nSubject: " + C.SPECIES_SUBJECT.format(
        species="monstera deliciosa"
    )
    assert prompt_for("species:ficus 'audrey' x.y-z").endswith(
        "houseplant in a plain terracotta pot, shown whole against a plain pale background."
    )
    cleaned = prompt_for("species:a<b>c;d\\e")
    assert not any(ch in cleaned.split("Subject:")[1] for ch in "<>;\\")
    assert "leafy" in prompt_for("species:???")


def test_every_prompt_forbids_lettering_and_is_a_pure_function_of_its_key() -> None:
    for key in [*FIXED_KEYS, "species:ficus lyrata"]:
        prompt = prompt_for(key)
        assert prompt == prompt_for(key)
        assert prompt.startswith(C.STYLE_PROMPT)
        for word in ("no text", "no letters", "no numbers", "no logos", "no watermarks"):
            assert word in prompt
    assert len({prompt_for(k) for k in FIXED_KEYS}) == len(FIXED_KEYS)


def test_the_prompt_hash_covers_style_version_and_prompt() -> None:
    p = prompt_for("backdrop:1")
    assert prompt_hash(p, "house-1") == prompt_hash(p, "house-1")
    assert prompt_hash(p, "house-1") != prompt_hash(p, "house-2")
    assert prompt_hash(p, "house-1") != prompt_hash(prompt_for("backdrop:2"), "house-1")
