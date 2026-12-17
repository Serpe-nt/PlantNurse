"""QA round 7: a clay-pebble plant's check-first line names the reservoir, on the bot and on the card."""

from __future__ import annotations

from plantnurse.bot.ui.copy import action_word as bot_action
from plantnurse.domain.enums import DecisionAction, GrowingMedium, Language
from plantnurse.render.copy import action_word as render_action


def test_a_clay_pebble_plants_check_names_the_reservoir() -> None:
    medium = GrowingMedium.clay_pebbles_reservoir
    for lang, bot_text, render_text in (
        (Language.en, "Check the reservoir first", "check the reservoir first"),
        (Language.uk, "Спершу перевірити резервуар", "спершу перевірити резервуар"),
    ):
        assert bot_action(lang, DecisionAction.check_first, medium) == bot_text
        assert render_action(lang, DecisionAction.check_first, medium) == render_text


def test_soil_and_bark_wording_is_unchanged() -> None:
    soil = bot_action(Language.en, DecisionAction.check_first, GrowingMedium.soil)
    bark = bot_action(Language.en, DecisionAction.check_first, GrowingMedium.bark)
    assert (soil, bark) == ("Check the soil first", "Check the bark first")
    assert render_action(Language.en, DecisionAction.check_first) == "check the soil first"
