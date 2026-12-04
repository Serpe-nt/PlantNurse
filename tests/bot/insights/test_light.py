"""The Light screen: verdict in words, best spot, the stepped move, honest "nothing bright enough"."""

from __future__ import annotations

from plantnurse.domain.bot_framework import PlantParams
from plantnurse.domain.care_advisor import SpotOption
from plantnurse.domain.enums import BestSpotOutcome, LightBand, UnavailableReason
from plantnurse.domain.ids import PlantId
from tests.bot.insights.conftest import ADMIN, Harness, open_screen, prime_render
from tests.bot.insights.scenes import advice, place, script_best_spot, stepped

MONSTERA = 1


async def light_text(h: Harness, *, arranged: bool = True) -> str:
    if arranged:
        await h.arrange_light("monstera")
    await prime_render(h, MONSTERA)
    await open_screen(h, ADMIN, "il", PlantParams(plant_id=PlantId(MONSTERA)))
    return h.screen(ADMIN).text


async def test_a_good_spot_says_it_suits_the_plant_and_labels_the_estimates(ih: Harness) -> None:
    script_best_spot(
        ih, advice(MONSTERA, BestSpotOutcome.fine, "This spot suits it.", band=LightBand.good)
    )
    text = await light_text(ih)
    assert "Light" in text and "This spot suits it." in text
    assert "(estimate)" in text
    assert "Daily light in the growing season" in text
    assert "DLI" not in text


async def test_an_unreviewed_profile_and_an_unentered_height_are_labelled_estimates(
    ih: Harness,
) -> None:
    script_best_spot(ih, advice(MONSTERA, BestSpotOutcome.fine, "This spot suits it."))
    text = await light_text(ih)
    assert "not reviewed yet" in text  # the species profile
    assert "nobody entered it" in text  # the height


async def test_a_much_brighter_spot_comes_with_a_stepped_move(ih: Harness) -> None:
    half = place("Living room: about a metre back from the south window", LightBand.good, 8.0)
    final = place("Living room: on the sill of the south window", LightBand.very_bright, 20.0)
    script_best_spot(
        ih,
        advice(
            MONSTERA,
            BestSpotOutcome.move,
            "Better spots for this plant:",
            (SpotOption(place=final, step=stepped(half)),),
            warning="From March this spot gets strong direct sun; move it back from the window before then.",
        ),
    )
    text = await light_text(ih)
    assert "Better spots for this plant:" in text
    assert "on the sill of the south window" in text
    assert "First 7 days here, then the final spot." in text
    assert "From March this spot gets strong direct sun" in text


async def test_no_adequate_spot_says_so_plainly(ih: Harness) -> None:
    script_best_spot(
        ih,
        advice(
            MONSTERA,
            BestSpotOutcome.no_adequate_spot,
            "No spot in your home is bright enough for this plant.",
            band=LightBand.too_dark,
        ),
    )
    assert "No spot in your home is bright enough for this plant." in await light_text(ih)


async def test_in_the_dark_months_it_only_compares_spots(ih: Harness) -> None:
    script_best_spot(
        ih,
        advice(MONSTERA, BestSpotOutcome.brightest_already, "This is the brightest spot you have."),
    )
    text = await light_text(ih)
    assert "This is the brightest spot you have." in text
    other = place("Bedroom: right by the east window", None, 5.0)
    script_best_spot(
        ih,
        advice(
            MONSTERA,
            BestSpotOutcome.compare_only,
            "Brighter spots you have:",
            (SpotOption(place=other, step=None),),
        ),
    )
    await open_screen(ih, ADMIN, "il", PlantParams(plant_id=PlantId(MONSTERA)))
    shown = ih.screen(ADMIN).text
    assert "Brighter spots you have:" in shown and "Bedroom: right by the east window" in shown
    assert "move it" not in shown.lower()


async def test_without_a_city_light_is_not_available_and_says_what_to_do(ih: Harness) -> None:
    script_best_spot(
        ih,
        advice(
            MONSTERA,
            BestSpotOutcome.not_available,
            "Light advice is not available yet.",
            reason=UnavailableReason.no_location,
            band=None,
        ),
    )
    text = await light_text(ih, arranged=False)
    assert "needs your city" in text
    assert "Settings" in text
