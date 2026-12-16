"""One driver per route: it takes the real feature code (identifier, diagnoser, advisor, router, chat, ...) through a
scripted call on the fake client and returns the request body the route sent. The routes are wired as in the app;
only the services behind them are fakes."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from plantnurse.ai.evaluation.cases import Arrange, ReadingSpec, SyntheticImage
from plantnurse.ai.translations import SqlTranslations
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import (
    DiagnosisRequest,
    GuardCheckOutput,
    RouteRequest,
    RouterOutput,
    TranslateItem,
    TranslateOutput,
    WeeklyReviewOutput,
)
from plantnurse.domain.enums import (
    CheckKind,
    Language,
    ReadingLevel,
    ReviewTrend,
    Route,
    SymptomKind,
)
from plantnurse.domain.ids import MemberId, ProtocolId
from plantnurse.domain.services import WeeklyReview
from tests.ai.chat.conftest import ADMIN
from tests.ai.reference.harness import Harness
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import (
    compare_output,
    decision_output,
    diagnose_output,
    identify_output,
    rescue_output,
    species_output,
    summarise_output,
)

type Driver = Callable[[Harness], Awaitable[None]]

WET = Arrange(
    nickname="Fern",
    species="nephrolepis exaltata",
    readings=(ReadingSpec(check=CheckKind.finger_depth, level=ReadingLevel.wet, hours_ago=2),),
)


async def _plant(h: Harness, **changes: Any) -> Any:
    return await h.arrange(Arrange(nickname="Fern", species="ficus lyrata", **changes))


async def identify(h: Harness) -> None:
    photo = await h.picture(None, SyntheticImage(pattern="noise", seed=1))
    h.fake.script("identify", ok(identify_output()))
    await h.identifier.identify((photo,), h.admin, "A caption.")


async def species_profile(h: Harness) -> None:
    h.fake.script("species_profile", ok(species_output()))
    await h.species.get_or_create("monstera")


async def diagnose(h: Harness) -> None:
    plant = await _plant(h, symptoms=(SymptomKind.yellowing,))
    photo = await h.picture(plant, SyntheticImage(pattern="stripes", seed=2))
    h.fake.script("diagnose", ok(diagnose_output()))
    await h.diagnoser.diagnose(
        DiagnosisRequest(
            plant_id=plant,
            attachment_ids=(photo,),
            symptoms=(SymptomKind.yellowing,),
            note="Lower leaves are yellow.",
        ),
        h.admin,
    )


async def rescue_plan(h: Harness) -> None:
    plant = await _plant(h)
    h.fake.script("rescue_plan", ok(rescue_output()))
    await h.rescuer.rescue_plan(plant, ProtocolId(1), SYSTEM)


async def daily_decision(h: Harness) -> None:
    plant = await _plant(h)
    h.fake.script("daily_decision", ok(decision_output()))
    await h.advisor.advise(await h.world.engine.evaluation_state(plant))


async def photo_compare(h: Harness) -> None:
    from datetime import timedelta

    plant = await _plant(h)
    earlier = await h.picture(plant, SyntheticImage(pattern="stripes", seed=3))
    h.clock.advance(timedelta(days=7))
    later = await h.picture(plant, SyntheticImage(pattern="stripes", seed=4))
    h.fake.script("photo_compare", ok(compare_output()))
    await h.comparer.compare(plant, later, earlier)


def weekly_output() -> WeeklyReviewOutput:
    review = WeeklyReview(
        trend=ReviewTrend.improving,
        working="Checking first.",
        change="Nothing yet.",
        status_suggestion=None,
    )
    return WeeklyReviewOutput(review=review, health_digest="Recovering.")


async def weekly_review(h: Harness) -> None:
    from plantnurse.domain.enums import PlantStatus

    await h.arrange(Arrange(nickname="Fern", species="ficus lyrata", status=PlantStatus.stressed))
    review = WeeklyReview(
        trend=ReviewTrend.improving,
        working="Checking first.",
        change="Nothing yet.",
        status_suggestion=None,
    )
    h.fake.script(
        "weekly_review", ok(WeeklyReviewOutput(review=review, health_digest="Recovering."))
    )
    await h.reviewer.run(h.clock.now())


async def chat(h: Harness) -> None:
    plant = await _plant(h)
    h.fake.script("chat", ok("It looks fine."))
    await h.rig.final(ADMIN, plant, "How is it doing?")


async def general_chat(h: Harness) -> None:
    h.fake.script("general_chat", ok("Water when the top is dry."))
    await h.rig.final(ADMIN, None, "How often should I water a fern?")


async def guard_check(h: Harness) -> None:
    plant = await h.arrange(WET)
    h.fake.script("chat", ok("Water it now."))
    h.fake.script(
        "guard_check",
        ok(GuardCheckOutput(contradicts_water_hold=True, contradicts_feed_hold=False)),
    )
    await h.rig.final(ADMIN, plant, "Should I water it?")


async def router(h: Harness) -> None:
    await h._roster()
    h.fake.script("router", ok(RouterOutput(choice="ask", plant_number=None)))
    await h.rig.router.route(
        RouteRequest(
            member_id=MemberId(1),
            text="the big one by the window",
            active_plant_id=None,
            reply=None,
        )
    )


async def summarise(h: Harness) -> None:
    plant = await _plant(h)
    h.fake.script("chat", ok("It looks fine."))
    await h.rig.final(ADMIN, plant, "How is it doing?")
    h.fake.script("summarise", ok(summarise_output(summary="They asked how it was doing.")))
    await h.rig.idle()


async def translate(h: Harness) -> None:
    translations = SqlTranslations(db=h.db, gateway=h.gateway, clock=h.clock)
    await translations.request(Language.uk, ("Water it today.", "Mist the <b>leaves</b>."))
    done = (
        TranslateItem(id=1, text="Полийте сьогодні."),
        TranslateItem(id=2, text="Обприскайте <b>листя</b>."),
    )
    h.fake.script("translate", ok(TranslateOutput(items=done)))
    await translations.run_job()


DRIVERS: dict[Route, Driver] = {
    Route.identify: identify,
    Route.species_profile: species_profile,
    Route.diagnose: diagnose,
    Route.rescue_plan: rescue_plan,
    Route.daily_decision: daily_decision,
    Route.chat: chat,
    Route.general_chat: general_chat,
    Route.guard_check: guard_check,
    Route.router: router,
    Route.summarise: summarise,
    Route.photo_compare: photo_compare,
    Route.weekly_review: weekly_review,
    Route.translate: translate,
}


async def request_of(h: Harness, route: Route) -> dict[str, Any]:
    """Drive `route` and return the body of the last request it sent."""
    await DRIVERS[route](h)
    sent = [r for r in h.fake.requests if r.route == route.value]
    assert sent, f"{route.value} sent no request"
    return sent[-1].body
