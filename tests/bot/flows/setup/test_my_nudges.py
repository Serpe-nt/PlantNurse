"""My nudges: a member's own two switches, and nothing else."""

from __future__ import annotations

from plantnurse.bot.flows.my_nudges import NUDGE_LINE, NudgeSet, Switch
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.bot.flows.setup.conftest import assert_one_screen, craft, labels, say, tap, text_of


async def member_of(h: Harness, telegram_id: int):  # type: ignore[no-untyped-def]
    member = await h.world.services.users.member_by_telegram_id(telegram_id)
    assert member is not None
    return member


async def test_my_nudges_is_in_the_menu_for_everyone_and_says_when_the_bot_writes(
    home: Harness,
) -> None:
    h = home
    for user in (ADMIN, HELPER):
        await say(h, user, "/home")
        await tap(h, user, "My nudges")
        assert NUDGE_LINE in text_of(h, user)
        assert "Care messages: <b>on</b>" in text_of(h, user)
        assert "evening reminders and the quiet-week note" in text_of(h, user)
        assert "Urgent alerts: <b>on</b>" in text_of(h, user)
        assert_one_screen(h, user)


async def test_the_switches_change_only_that_members_two_flags(home: Harness) -> None:
    h = home
    before_admin = await member_of(h, ADMIN)
    await say(h, HELPER, "/home")
    await tap(h, HELPER, "My nudges")
    await tap(h, HELPER, "Turn off care messages")
    helper = await member_of(h, HELPER)
    assert (helper.care_messages_on, helper.urgent_alerts_on) == (False, True)
    assert "Care messages: <b>off</b>" in text_of(h, HELPER)
    assert "Turn on care messages" in " ".join(labels(h, HELPER))
    await tap(h, HELPER, "Turn off urgent alerts")
    helper = await member_of(h, HELPER)
    assert (helper.care_messages_on, helper.urgent_alerts_on) == (False, False)
    assert helper.model_copy(update={"care_messages_on": True, "urgent_alerts_on": True}) == (
        await member_of(h, HELPER)
    ).model_copy(update={"care_messages_on": True, "urgent_alerts_on": True})
    assert await member_of(h, ADMIN) == before_admin  # nobody else changed
    await tap(h, HELPER, "Turn on care messages")
    assert (await member_of(h, HELPER)).care_messages_on is True


async def test_a_tap_always_acts_on_the_tapping_member_only(home: Harness) -> None:
    h = home
    await say(h, HELPER, "/home")
    await craft(h, HELPER, NudgeSet(which=Switch.care, on=False).pack())
    assert (await member_of(h, HELPER)).care_messages_on is False
    assert (await member_of(h, ADMIN)).care_messages_on is True
