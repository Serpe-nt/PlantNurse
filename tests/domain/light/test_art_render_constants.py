"""asset_kind grammar, UI_ASSETS, sizes and render sizes."""

from __future__ import annotations

import pytest

from plantnurse.domain import art
from plantnurse.domain.enums import ArtKind, RenderKind
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.render import RENDER_SIZES

GOOD = [
    ("species:monstera deliciosa", ArtKind.species_illustration),
    ("species:goeppertia", ArtKind.species_illustration),
    ("species:" + "a" * 64, ArtKind.species_illustration),
    ("backdrop:1", ArtKind.card_backdrop),
    ("backdrop:3", ArtKind.card_backdrop),
    ("avatar:1", ArtKind.avatar),
    ("avatar:3", ArtKind.avatar),
    ("splash:1", ArtKind.splash),
    ("splash:2", ArtKind.splash),
    *[(f"ui:{a}.{n}", ArtKind.interface_illustration) for a, n in art.UI_ASSETS],
]
BAD = [
    "",
    "species:",
    "species:Monstera",
    "species:monstera  deliciosa",
    "species: monstera",
    "species:monstera ",
    "species:" + "a" * 65,
    "species:caf" + chr(0xE9),
    "species:a\tb",
    "species:a\nb",
    "backdrop:0",
    "backdrop:4",
    "backdrop:01",
    "backdrop:1\n",
    "backdrop:" + chr(0x661),
    "backdrop:-1",
    "backdrop:",
    "avatar:4",
    "splash:3",
    "ui:empty.nothing",
    "ui:empty",
    "ui:onboarding.today",
    "ui:Empty.plants",
    "banner:1",
    "season:1",
    "nudge:1",
    "care_message:1",
    "backdrop",
    "Species:ficus",
]


@pytest.mark.parametrize(("key", "kind"), GOOD)
def test_asset_kind_accepts_every_key_form(key: str, kind: ArtKind) -> None:
    assert art.asset_kind(key) is kind


@pytest.mark.parametrize("key", BAD)
def test_asset_kind_rejects_malformed_keys(key: str) -> None:
    with pytest.raises(ValidationFailed) as err:
        art.asset_kind(key)
    assert err.value.field == "key"


def test_constants() -> None:
    assert len(art.UI_ASSETS) == 14
    assert art.UI_ASSETS[0] == ("onboarding", "welcome")
    assert art.UI_ASSETS[-1] == ("empty", "report")
    assert set(art.ART_SIZES) == set(ArtKind)
    assert art.ART_SIZES[ArtKind.card_backdrop] == (1024, 1280)
    assert art.ART_SIZES[ArtKind.splash] == (1080, 1920)
    assert (art.BACKDROP_COUNT, art.AVATAR_CANDIDATES, art.SPLASH_CANDIDATES) == (3, 3, 2)
    assert str(art.ART_IMAGE_COST_USD) == "0.01"
    assert not any(
        w in f"{a}.{n}"
        for a, n in art.UI_ASSETS
        for w in ("banner", "season", "weather", "nudge", "care_message")
    )


def test_render_sizes_cover_every_kind() -> None:
    assert set(RENDER_SIZES) == set(RenderKind)
    assert RENDER_SIZES[RenderKind.plant_card] == (1080, 1350)
    assert RENDER_SIZES[RenderKind.sun_chart] == (1080, 1080)
