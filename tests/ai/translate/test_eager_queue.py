"""The eager queue (i18n.md 5 rule 5): a model-written text the ai package returns is queued at once, but only
when the household has an active Ukrainian member; an English-only household never queues or translates."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from plantnurse.ai.gateway import Binding, Gateway
from plantnurse.ai.layout import latest_prompt, load_prompt
from plantnurse.ai.routes import PROMPT_SHARED
from plantnurse.ai.translatable import texts_of
from plantnurse.ai.translations import JOB_SECONDS, SqlTranslations
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Container, Interval
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import (
    DecisionOutput,
    IdentifyCandidateOut,
    IdentifyOutput,
    Translations,
    WeeklyReviewOutput,
)
from plantnurse.domain.enums import Language, PotSize, ReviewTrend, Route, ViewType
from plantnurse.domain.services import WeeklyReview
from tests.ai import stubs
from tests.ai.translate.conftest import UK
from tests.fakes.claude_client import FakeClaudeClient, ok, refusal
from tests.fakes.factories_edges import (
    compare_output,
    decision_output,
    diagnose_output,
    rescue_output,
    second_opinion_output,
    species_output,
)
from tests.fakes.plugin_core import FakeWorld


def real(container: Container) -> SqlTranslations:
    translations = container.get(Translations)
    assert isinstance(translations, SqlTranslations)
    return translations


async def decide(container: Container, fake: FakeClaudeClient, output: DecisionOutput) -> None:
    fake.script("daily_decision", ok(output))
    real_binding = Binding(load_prompt(PROMPT_SHARED), latest_prompt("decision"), DecisionOutput)
    parts = stubs.parts(Route.daily_decision)
    result = await container.get(Gateway).run(Route.daily_decision, parts, binding=real_binding)
    assert result.ok


async def queued(container: Container) -> tuple[str, ...]:
    return tuple(row.source for row in await real(container).queued(UK))


async def make_ukrainian(world: FakeWorld) -> Actor:
    admin = await world.admin()
    await world.services.users.set_language(admin, Language.uk)
    return admin


async def test_ai_register_provides_translations_and_the_job(container: Container) -> None:
    assert isinstance(container.get(Translations), SqlTranslations)
    job = container.jobs.get("ai.translate")
    assert job.schedule == Interval(JOB_SECONDS)


async def test_the_job_with_an_empty_queue_makes_no_call(
    container: Container, fake: FakeClaudeClient
) -> None:
    from datetime import UTC, datetime

    await container.jobs.get("ai.translate").fn(datetime(2026, 12, 1, tzinfo=UTC))
    assert fake.calls("translate") == 0 and fake.requests == []


async def test_an_english_only_household_queues_nothing(
    container: Container, fake: FakeClaudeClient, fake_services: FakeWorld
) -> None:
    await fake_services.admin()
    await decide(container, fake, decision_output())
    assert await queued(container) == ()
    assert fake.calls("translate") == 0


async def test_a_ukrainian_member_gets_the_text_queued_at_once(
    container: Container, fake: FakeClaudeClient, fake_services: FakeWorld
) -> None:
    await make_ukrainian(fake_services)
    await decide(container, fake, decision_output())
    assert await queued(container) == ("The soil check says it is time.",)
    assert fake.calls("translate") == 0  # queued, not translated: the job sends it
    # the same text again adds nothing; show finds it queued and returns English
    await decide(container, fake, decision_output())
    assert await queued(container) == ("The soil check says it is time.",)
    assert await container.get(Translations).show(UK, ("The soil check says it is time.",)) == (
        "The soil check says it is time.",
    )


async def test_a_refused_result_queues_nothing(
    container: Container, fake: FakeClaudeClient, fake_services: FakeWorld
) -> None:
    await make_ukrainian(fake_services)
    fake.script("daily_decision", refusal())
    binding = Binding(load_prompt(PROMPT_SHARED), latest_prompt("decision"), DecisionOutput)
    await container.get(Gateway).run(
        Route.daily_decision, stubs.parts(Route.daily_decision), binding=binding
    )
    assert await queued(container) == ()


@pytest.fixture
async def bare_container(
    migrated_db: Settings, manual_clock: ManualClock, fake: FakeClaudeClient
) -> AsyncIterator[Container]:
    """The ai wiring with no Users provided at all (services not registered)."""
    app = build_app(migrated_db, manual_clock, None, fake, packages=["plantnurse.ai"])
    yield app.container
    await app.container.db.close()


async def test_without_users_nothing_is_queued_and_nothing_fails(
    bare_container: Container, fake: FakeClaudeClient
) -> None:
    await decide(bare_container, fake, decision_output())
    assert await queued(bare_container) == ()


# --- which texts a route output holds ---------------------------------------------------------
def test_texts_of_each_listed_route_output() -> None:
    assert texts_of(decision_output()) == ("The soil check says it is time.",)
    assert texts_of(diagnose_output()) == (
        "The leaves are pale and the stems stretch toward the window.",
        "Too little light",
        "Stretched growth",
        "Move it closer to the window.",
        "Do not water more.",
        "New compact growth",
    )
    assert texts_of(rescue_output()) == (
        "Two stages: dry out, then observe.",
        "Let the soil dry out.",
        "Check the new growth.",
        "Keep it bright and dry between waterings.",
    )
    assert texts_of(second_opinion_output()) == ("Same view.",)
    assert texts_of(species_output()) == (
        "Water when the top 2 cm are dry.",
        "300 ml for a medium pot.",
        "New leaves",
    )
    assert texts_of(compare_output()) == ("Visible evidence.",)
    review = WeeklyReview(
        trend=ReviewTrend.improving,
        working="Checking first.",
        change="Nothing yet.",
        status_suggestion=None,
    )
    assert texts_of(WeeklyReviewOutput(review=review, health_digest="Recovering.")) == (
        "Checking first.",
        "Nothing yet.",
        "Recovering.",
    )


def test_identify_texts_are_the_common_name_the_observations_and_the_advice() -> None:
    candidate = IdentifyCandidateOut(
        scientific_name="Ficus lyrata",
        genus="Ficus",
        common_name="Fiddle-leaf fig",
        confidence=0.9,
        features_seen=("big leaves",),
        look_alikes=(),
    )
    output = IdentifyOutput(
        identifiable=True,
        candidates=(candidate,),
        health_observations=("Brown edges.", "Brown edges."),
        visible_problems=True,
        pot_estimate=PotSize.medium,
        view_types=(ViewType.whole_plant,),
        photo_advice="Photograph the underside of a leaf.",
    )
    assert texts_of(output) == (
        "Fiddle-leaf fig",
        "Brown edges.",
        "Photograph the underside of a leaf.",
    )


@pytest.mark.parametrize("other", ["a chat answer", None, 3])
def test_texts_of_anything_else_is_empty(other: object) -> None:
    assert texts_of(other) == ()
