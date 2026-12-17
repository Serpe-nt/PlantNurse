"""Help: the tour, the icons, soil checks per medium, and the Your data card."""

from __future__ import annotations

from plantnurse.bot.insights.help import HelpParams, HelpTopic
from plantnurse.domain.bot_framework import NoParams
from tests.bot.insights.conftest import ADMIN, HELPER, Harness, labels, open_screen, say


async def topic(h: Harness, which: HelpTopic, page: int = 0, user: int = ADMIN) -> str:
    await open_screen(h, user, "it", HelpParams(topic=which, page=page))
    return h.screen(user).text.replace("&#x27;", "'")


async def test_your_data_names_every_provider_deletion_option_backup_line_and_the_acknowledgement(
    ih: Harness,
) -> None:
    text = await topic(ih, HelpTopic.data)
    assert "Plant photos, plant chat and care context go to Anthropic" in text
    assert "City coordinates go to Open-Meteo" in text
    assert "Species names and scenery descriptions are sent to Meta" in text
    assert "Photos go to Pl@ntNet only while that switch is on" in text
    assert "deleted by whoever sent it for 24 hours, or by the admin" in text
    assert "archive or delete a plant for good" in text
    assert "delete their chat history; their name stays on care history" in text
    assert "Backups keep deleted data for up to 14 days" in text
    assert "Anthropic's retention follows its own policy" in text
    assert "Weather history: Generated using Copernicus Climate Change Service information" in text


async def test_your_data_says_what_is_switched_on_right_now(ih: Harness) -> None:
    assert "Right now art is off and Pl@ntNet is off." in await topic(ih, HelpTopic.data)


async def test_the_soil_help_is_worded_per_medium_and_covers_water_only_plants(ih: Harness) -> None:
    text = await topic(ih, HelpTopic.soil)
    for medium in ("Potting mix", "Bark", "Clay pebbles with a reservoir"):
        assert medium in text
    assert "Light and silvery" in text and "Empty · Low · Fine" in text
    assert "Change or top up the water on schedule." in text


async def test_the_icon_page_explains_every_icon_with_a_word(ih: Harness) -> None:
    text = await topic(ih, HelpTopic.icons)
    for word in ("healthy", "stressed", "critical", "too dark", "scorch risk", "archived"):
        assert word in text
    assert "new growth" in text
    assert "a new plant" not in text and "still learning" not in text  # no card draws those marks


async def test_the_tour_has_three_steps_that_end_in_done_and_work_for_a_helper(ih: Harness) -> None:
    await say(ih, HELPER, "/home")
    for page in range(3):
        text = await topic(ih, HelpTopic.tour, page, user=HELPER)
        assert f"{page + 1} of 3" in text
        assert any(("Next" if page < 2 else "Done") in x for x in labels(ih, HELPER))


async def test_help_is_in_every_members_home_menu_and_leads_to_the_four_topics(ih: Harness) -> None:
    for user in (ADMIN, HELPER):
        await say(ih, user, "/home")
        assert any("Help" in x for x in labels(ih, user))
        await ih.tap_and_pump(user, "Help")
        shown = labels(ih, user)
        for needed in ("Quick tour", "What the icons mean", "How to check soil", "Your data"):
            assert any(needed in x for x in shown)
    await open_screen(ih, ADMIN, "ih", NoParams())
