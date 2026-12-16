"""The model-written texts a route result holds that members may later read in Ukrainian (i18n.md 5 rule 6).

Only these free-text fields are listed; names, keys, enums and numbers are not. The texts are English, as
the model wrote them (after the route's own clamps), and are queued as they are.
"""

from __future__ import annotations

from collections.abc import Iterable

from plantnurse.domain.ai import (
    CompareOutput,
    DecisionOutput,
    DiagnoseOutput,
    IdentifyOutput,
    RescueOutput,
    SecondOpinionOutput,
    SpeciesProfileOutput,
    WeeklyReviewOutput,
)
from plantnurse.domain.services import StagedPlan


def _plan(plan: StagedPlan | None) -> Iterable[str | None]:
    if plan is not None:
        yield from (stage.wording for stage in plan.stages)
        yield plan.standing_instructions


def _fields(output: object) -> Iterable[str | None]:
    if isinstance(output, IdentifyOutput):
        yield from (c.common_name for c in output.candidates)
        yield from output.health_observations
        yield output.photo_advice
    elif isinstance(output, SpeciesProfileOutput):
        yield output.watering_method
        yield output.amount_guidance
        yield output.water_quality_note
        yield output.dormancy_signs
        yield from output.recovery_signs
        yield output.toxicity.note
    elif isinstance(output, DiagnoseOutput):
        content = output.content
        yield content.summary
        for cause in content.causes:
            yield cause.label
            yield cause.evidence
        yield from (action.wording for action in content.actions)
        yield from content.do_not
        yield None if content.follow_up is None else content.follow_up.what_to_look_for
        yield from _plan(content.staged_plan)
    elif isinstance(output, RescueOutput):
        yield output.summary
        yield from _plan(output.plan)
    elif isinstance(output, SecondOpinionOutput):
        opinion = output.opinion
        yield opinion.notes
        if opinion.revised_cause is not None:
            yield opinion.revised_cause.label
            yield opinion.revised_cause.evidence
        yield from _plan(opinion.revised_plan)
    elif isinstance(output, DecisionOutput):
        yield output.reason
        yield output.technique_hint
        yield output.question
        yield from (task.note for task in output.extra_tasks)
    elif isinstance(output, CompareOutput):
        yield output.evidence
        yield output.retake_hint
    elif isinstance(output, WeeklyReviewOutput):
        yield output.review.working
        yield output.review.change
        yield output.health_digest


def texts_of(output: object) -> tuple[str, ...]:
    """The distinct non-blank English texts of a route output, in order; () for any other output."""
    seen: dict[str, None] = {}
    for text in _fields(output):
        if text is not None and text.strip():
            seen.setdefault(text)
    return tuple(seen)
