from __future__ import annotations

from plantnurse.bot.insights.help import HelpParams, HelpTopic
from plantnurse.domain.bot_framework import NoParams
from tests.bot.insights.conftest import ADMIN, HELPER, Harness, labels, open_screen, say


async def test_home_menu_and_help(ih: Harness) -> None:
    await say(ih, ADMIN, "/start")
    assert any("Health report" in x for x in labels(ih, ADMIN))
    assert any("Stats" in x for x in labels(ih, ADMIN))
    assert any("Help" in x for x in labels(ih, ADMIN))
    await open_screen(ih, ADMIN, "ih", NoParams())
    print(ih.screen(ADMIN).text, labels(ih, ADMIN))
    for topic in HelpTopic:
        await open_screen(ih, ADMIN, "it", HelpParams(topic=topic))
        print(ih.screen(ADMIN).text)
    await say(ih, HELPER, "/start")
    assert not any("Stats" in x for x in labels(ih, HELPER))
