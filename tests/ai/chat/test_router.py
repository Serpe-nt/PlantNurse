"""Acceptance 9, 10, 11 and 16: every stage of the router, reply precedence, the roster sent to the model and
the stage counts the ledger keeps."""

from __future__ import annotations

from typing import Any

import pytest

from plantnurse.ai.fence import drain_truncations
from plantnurse.ai.ledger_queries import SqlLedgerQueries
from plantnurse.ai.router import ROSTER_LINE_CHARS
from plantnurse.domain.ai import (
    Ask,
    General,
    MappedReply,
    MonthRef,
    Pick,
    Resolved,
    RouteRequest,
    RouterOutput,
    UnmappedReply,
)
from plantnurse.domain.enums import RouterStage
from plantnurse.domain.errors import NotFound, PermissionDenied
from plantnurse.domain.ids import MemberId, PlantId
from tests.ai.chat.conftest import HELPER, HELPER2, Rig
from tests.fakes.claude_client import ok, refusal, unavailable

ZONE = "Europe/Berlin"


def req(
    text: str, active: PlantId | None = None, reply: Any = None, member: int = 2
) -> RouteRequest:
    return RouteRequest(member_id=MemberId(member), text=text, active_plant_id=active, reply=reply)


async def stages(rig: Rig, queries: SqlLedgerQueries) -> list[int]:
    local = rig.clock.now().astimezone(__import__("zoneinfo").ZoneInfo(ZONE))
    counts = await queries.router_stage_counts(
        MonthRef(year=local.year, month=local.month, time_zone=ZONE)
    )
    return [c.count for c in counts]


async def test_a_reply_to_a_mapped_message_is_for_this_message_only(rig: Rig) -> None:
    basil, fern = await rig.plant("Basil"), await rig.plant("Fern")
    over = await rig.router.route(req("water it", basil, MappedReply(kind="mapped", plant_id=fern)))
    assert over == Resolved(
        kind="resolved", plant_id=fern, stage=RouterStage.reply_mapped, reply_override=True
    )
    follow = await rig.router.route(req("and now", basil))
    assert (
        isinstance(follow, Resolved) and follow.plant_id == basil
    )  # the active plant is untouched
    assert rig.fake.calls("router") == 0


async def test_a_reply_to_an_archived_or_unknown_plant_counts_as_no_reply(rig: Rig) -> None:
    basil, fern = await rig.plant("Basil"), await rig.plant("Fern")
    await rig.services.inventory.archive(rig.admin, fern)
    out = await rig.router.route(req("hi", basil, MappedReply(kind="mapped", plant_id=fern)))
    assert out == Resolved(
        kind="resolved", plant_id=basil, stage=RouterStage.active_plant, reply_override=False
    )
    gone = await rig.router.route(
        req("hi", basil, MappedReply(kind="mapped", plant_id=PlantId(999)))
    )
    assert isinstance(gone, Resolved) and gone.stage is RouterStage.active_plant


async def test_a_nickname_typo_resolves_lexically_with_no_api_call(rig: Rig) -> None:
    basil = await rig.plant("Basil")
    await rig.plant("Fern")
    out = await rig.router.route(req("water basl please"))
    assert out == Resolved(
        kind="resolved", plant_id=basil, stage=RouterStage.lexical, reply_override=False
    )
    assert rig.fake.calls("router") == 0


async def test_species_and_room_words_match_too(rig: Rig) -> None:
    ficus = await rig.plant("Gerry", species_key="ficus lyrata", room="Hallway")
    await rig.plant("Basil", room="Kitchen")
    by_species = await rig.router.route(req("how often does the ficus need light"))
    by_room = await rig.router.route(req("is the kitchen one ok"))
    assert isinstance(by_species, Resolved) and by_species.plant_id == ficus
    assert (
        isinstance(by_room, Resolved)
        and by_room.stage is RouterStage.lexical
        and by_room.plant_id != ficus
    )


async def test_two_plants_sharing_a_species_word_make_a_pick(rig: Rig) -> None:
    f1, f2, f3 = await rig.plant("Fern 1"), await rig.plant("Fern 2"), await rig.plant("Fern 3")
    await rig.plant("Basil")
    out = await rig.router.route(req("the fern"))
    assert out == Pick(kind="pick", candidates=(f1, f2, f3), reason="lexical")
    assert rig.fake.calls("router") == 0


async def test_a_pick_is_at_most_four_best_first_ties_by_plant_id(rig: Rig) -> None:
    ids = [await rig.plant(f"Fern {n}") for n in range(1, 7)]
    out = await rig.router.route(req("the fern"))
    assert isinstance(out, Pick) and out.candidates == tuple(ids[:4])
    best = await rig.router.route(
        req("fern 5")
    )  # 5 names two words of one plant and one of the others
    assert isinstance(best, Pick) and best.candidates[0] == ids[4]


async def test_a_positional_description_reaches_the_model_with_the_roster_only(rig: Rig) -> None:
    await rig.plant("Basil", species_key="ocimum basilicum", room="Kitchen")
    fern = await rig.plant("Fern", room="Hallway")
    await rig.services.notes.add(rig.admin, fern, "SECRET DOSSIER NOTE", source="card")
    await rig.dossiers.ensure(fern)
    rig.fake.script("router", ok(RouterOutput(choice="plant", plant_number=2)))
    out = await rig.router.route(req("the one by the window"))
    assert out == Resolved(
        kind="resolved", plant_id=fern, stage=RouterStage.model, reply_override=False
    )
    (body,) = rig.requests("router")
    text = body["messages"][0]["content"][-1]["text"]
    assert (
        text.count('<data label="roster"') == 1
        and '<data label="message" source="user">the one by the window</data>' in text
    )
    assert "SECRET DOSSIER NOTE" not in str(body)
    assert "1. Basil | ocimum basilicum | Kitchen" in text and "2. Fern" in text
    assert [m["role"] for m in body["messages"]] == ["user"] and "cache_control" not in str(body)


@pytest.mark.parametrize(
    "answer",
    [
        refusal(),
        unavailable(),
        ok(RouterOutput(choice="ask", plant_number=None)),
        ok(RouterOutput(choice="plant", plant_number=9)),
        ok(RouterOutput(choice="plant", plant_number=0)),
        ok(RouterOutput(choice="plant", plant_number=None)),
    ],
)
async def test_a_refused_failed_or_unusable_model_answer_asks(rig: Rig, answer: Any) -> None:
    await rig.plant("Basil")
    await rig.plant("Fern")
    rig.fake.script("router", answer)
    assert await rig.router.route(req("the one by the window")) == Ask(kind="ask")


async def test_the_model_can_say_general(rig: Rig) -> None:
    await rig.plant("Basil")
    rig.fake.script("router", ok(RouterOutput(choice="general", plant_number=None)))
    assert await rig.router.route(req("how do I repot a succulent")) == General(kind="general")


async def test_a_reply_to_an_unmapped_message_never_falls_through_to_the_active_plant(
    rig: Rig,
) -> None:
    a, b = await rig.plant("Basil"), await rig.plant("Fern")
    shown = await rig.router.route(
        req("tell me more", a, UnmappedReply(kind="unmapped", shown_plant_ids=(b, a)))
    )
    assert shown == Pick(kind="pick", candidates=(b, a), reason="shown")
    nav = await rig.router.route(
        req("tell me more", a, UnmappedReply(kind="unmapped", shown_plant_ids=()))
    )
    assert nav == Ask(kind="ask")
    named = await rig.router.route(
        req("basil", None, UnmappedReply(kind="unmapped", shown_plant_ids=(b,)))
    )
    assert (
        isinstance(named, Resolved) and named.plant_id == a and named.stage is RouterStage.lexical
    )
    assert rig.fake.calls("router") == 0


async def test_an_empty_roster_is_general_without_a_call(rig: Rig) -> None:
    assert await rig.router.route(req("anything")) == General(kind="general")
    assert rig.fake.calls("router") == 0


async def test_the_router_checks_the_member(rig: Rig) -> None:
    await rig.plant("Basil")
    with pytest.raises(NotFound):
        await rig.router.route(req("x", member=77))
    await rig.services.users.remove_member(rig.admin, HELPER2.member_id, purge_conversations=False)  # type: ignore[arg-type]
    with pytest.raises(PermissionDenied):
        await rig.router.route(req("x", member=3))
    assert HELPER.member_id == 2


async def test_the_roster_has_no_dossier_text_and_30_plants_stay_under_the_cap(rig: Rig) -> None:
    for n in range(30):
        await rig.plant(
            f"Plant nickname number {n}", species_key=f"genus species{n}", room=f"Room {n % 5}"
        )
    rig.fake.script("router", ok(RouterOutput(choice="ask", plant_number=None)))
    await rig.router.route(req("the one in the corner"))
    text = rig.requests("router")[0]["messages"][0]["content"][-1]["text"]
    start = text.index('<data label="roster"')
    roster = text[start : text.index("</data>", start)]
    assert len(roster) < 3_000 and roster.count("\n") == 29
    assert "&hellip;" not in roster and "30. " in roster


async def test_thirty_maximal_roster_lines_still_fit_the_roster_cap(rig: Rig) -> None:
    drain_truncations()
    for n in range(30):
        await rig.plant(
            f"{'n' * 38}{n:02d}", species_name=f"{'s' * 118}{n:02d}", room=f"{'r' * 38}{n:02d}"
        )
    rig.fake.script("router", ok(RouterOutput(choice="ask", plant_number=None)))
    await rig.router.route(req("the one in the corner"))
    text = rig.requests("router")[0]["messages"][0]["content"][-1]["text"]
    start = text.index('<data label="roster" source="user">') + len(
        '<data label="roster" source="user">'
    )
    lines = text[start : text.index("</data>", start)].split("\n")
    assert len(lines) == 30 and lines[-1].startswith("30. ")
    assert all(
        len(line.split(". ", 1)[1]) == ROSTER_LINE_CHARS and line.endswith("…") for line in lines
    )
    assert sum(len(line) for line in lines) + 29 == 2_990 <= 3_000
    assert drain_truncations().get("roster", 0) == 0  # the fence cut nothing: line 30 is whole


async def test_every_call_adds_one_stage_count(rig: Rig, queries: SqlLedgerQueries) -> None:
    basil, fern = await rig.plant("Basil"), await rig.plant("Fern")
    await rig.router.route(req("x", None, MappedReply(kind="mapped", plant_id=fern)))  # 1
    await rig.router.route(req("x", basil))  # 2
    await rig.router.route(req("water basl"))  # 3
    await rig.router.route(
        req("x", basil, UnmappedReply(kind="unmapped", shown_plant_ids=(basil, fern)))
    )  # 4
    await rig.router.route(
        req("x", basil, UnmappedReply(kind="unmapped", shown_plant_ids=()))
    )  # 4 (ask)
    rig.fake.script("router", ok(RouterOutput(choice="plant", plant_number=1)))
    await rig.router.route(req("that one by the window"))  # 5
    rig.fake.script("router", refusal())
    await rig.router.route(req("that one by the window"))  # 5 (ask)
    rig.fake.script("router", ok(RouterOutput(choice="general", plant_number=None)))
    await rig.router.route(req("that one by the window"))  # 6
    assert await stages(rig, queries) == [1, 1, 1, 2, 2, 1]
    await rig.router.route(req("fern and basil"))  # a lexical pick
    assert await stages(rig, queries) == [1, 1, 1, 3, 2, 1]
