"""The route table and the package's starting values (ai-routes.md 2).

Every number marked "starting value" is a first guess to be tuned by measurement; each is listed in the
T12 report. The table itself is fixed for the process lifetime.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from plantnurse.config import DEFAULTS
from plantnurse.domain.ai import RouteSpec
from plantnurse.domain.enums import CachePolicy, Effort, PhotoSize, Route

# --- starting values -----------------------------------------------------------------------------
GATEWAY_CONCURRENCY: Final = (
    DEFAULTS.ai_decision_concurrency
)  # starting value 4: calls in flight at once
SDK_MAX_RETRIES: Final = 2  # SDK retries per request (contract; the SDK default)
DAILY_DECISION_EFFORT: Final = (
    Effort.low
)  # starting value, set by the T51 replay, never at run time

TIMEOUT_IDENTIFY_S: Final = 120.0  # starting value
TIMEOUT_LONG_S: Final = (
    300.0  # starting value: species_profile, rescue_plan (streamed, long output)
)
TIMEOUT_DIAGNOSE_S: Final = 120.0  # starting value
TIMEOUT_DECISION_S: Final = 90.0  # starting value
TIMEOUT_CHAT_S: Final = 180.0  # starting value
TIMEOUT_GUARD_CHECK_S: Final = 60.0  # starting value
TIMEOUT_ROUTER_S: Final = 30.0  # starting value
TIMEOUT_SUMMARISE_S: Final = 60.0  # starting value
TIMEOUT_COMPARE_S: Final = 120.0  # starting value
TIMEOUT_REVIEW_S: Final = 120.0  # starting value
TIMEOUT_TRANSLATE_S: Final = 60.0  # starting value: one translate batch (i18n.md 5 rule 3)
TIMEOUT_BATCH_RETRIEVE_S: Final = 60.0  # starting value: one batches.retrieve call
TIMEOUT_BATCH_RESULTS_S: Final = 120.0  # starting value: reading a batch's result stream
TIMEOUT_COUNT_TOKENS_S: Final = 60.0  # starting value: count-tokens of block A alone

# Fence caps in characters (ai-routes.md 3.6 rule 3), used with ai.fence.fence by the feature tasks.
FENCE_CAPS: Final[Mapping[str, int]] = MappingProxyType(
    {  # all starting values
        "nickname": 40,
        "room_name": 40,
        "member_name": 64,
        "species_name": 120,
        "note": 2_000,
        "dossier_note": 500,
        "symptom_note": 500,
        "admin_note": 500,
        "caption": 300,
        "chat_message": 4_000,
        "digest": 600,
        "summary": 1_200,
        "roster": 3_000,
        "evidence": 200,
        "other": 200,
    }
)
DOSSIER_MAX_CHARS: Final = 3_600  # starting value: proxy for about DEFAULTS.ai_dossier_tokens

PROMPT_SHARED: Final = "shared_v1"  # the file stem of block A

_SYSTEM_5M = CachePolicy.system_5m
_CHAT = CachePolicy.system_1h_tail_1h


def _spec(
    route: Route,
    *,
    effort: Effort,
    structured: bool,
    streamed: bool,
    timeout_s: float,
    cache: CachePolicy,
    image_cap: PhotoSize | None,
    prompt_name: str,
    output_models: tuple[str, ...],
    model: str = "claude-sonnet-5-5",
    long: bool = False,
) -> RouteSpec:
    return RouteSpec(
        route=route,
        model=model,
        effort=effort,
        output="structured" if structured else "text",
        streamed=streamed,
        max_tokens=DEFAULTS.ai_max_tokens_long if long else DEFAULTS.ai_max_tokens,
        timeout_s=timeout_s,
        cache_policy=cache,
        image_cap=image_cap,
        prompt_name=prompt_name,
        output_models=output_models,
    )


_TABLE = (
    _spec(
        Route.identify,
        effort=Effort.high,
        structured=True,
        streamed=False,
        timeout_s=TIMEOUT_IDENTIFY_S,
        cache=_SYSTEM_5M,
        image_cap=PhotoSize.px1568,
        prompt_name="identify",
        output_models=("IdentifyOutput",),
    ),
    _spec(
        Route.species_profile,
        effort=Effort.high,
        structured=True,
        streamed=True,
        long=True,
        timeout_s=TIMEOUT_LONG_S,
        cache=_SYSTEM_5M,
        image_cap=None,
        prompt_name="species",
        output_models=("SpeciesProfileOutput",),
    ),
    _spec(
        Route.diagnose,
        effort=Effort.high,
        structured=True,
        streamed=False,
        timeout_s=TIMEOUT_DIAGNOSE_S,
        cache=_SYSTEM_5M,
        image_cap=PhotoSize.px2576,
        prompt_name="diagnose",
        output_models=("DiagnoseOutput",),
    ),
    _spec(
        Route.rescue_plan,
        effort=Effort.high,
        structured=True,
        streamed=True,
        long=True,
        model="claude-opus-5-5",
        timeout_s=TIMEOUT_LONG_S,
        cache=CachePolicy.none,
        image_cap=PhotoSize.px2576,
        prompt_name="rescue",
        output_models=("RescueOutput", "SecondOpinionOutput"),
    ),
    _spec(
        Route.daily_decision,
        effort=DAILY_DECISION_EFFORT,
        structured=True,
        streamed=False,
        timeout_s=TIMEOUT_DECISION_S,
        cache=_SYSTEM_5M,
        image_cap=None,
        prompt_name="decision",
        output_models=("DecisionOutput",),
    ),
    _spec(
        Route.chat,
        effort=Effort.low,
        structured=False,
        streamed=True,
        timeout_s=TIMEOUT_CHAT_S,
        cache=_CHAT,
        image_cap=PhotoSize.px1568,
        prompt_name="chat",
        output_models=(),
    ),
    _spec(
        Route.general_chat,
        effort=Effort.low,
        structured=False,
        streamed=True,
        timeout_s=TIMEOUT_CHAT_S,
        cache=_CHAT,
        image_cap=PhotoSize.px1568,
        prompt_name="general_chat",
        output_models=(),
    ),
    _spec(
        Route.guard_check,
        effort=Effort.low,
        structured=True,
        streamed=False,
        timeout_s=TIMEOUT_GUARD_CHECK_S,
        cache=_SYSTEM_5M,
        image_cap=None,
        prompt_name="guard_check",
        output_models=("GuardCheckOutput",),
    ),
    _spec(
        Route.router,
        effort=Effort.low,
        structured=True,
        streamed=False,
        timeout_s=TIMEOUT_ROUTER_S,
        cache=CachePolicy.none,
        image_cap=None,
        prompt_name="router",
        output_models=("RouterOutput",),
    ),
    _spec(
        Route.summarise,
        effort=Effort.low,
        structured=True,
        streamed=False,
        timeout_s=TIMEOUT_SUMMARISE_S,
        cache=CachePolicy.none,
        image_cap=None,
        prompt_name="summarise",
        output_models=("SummariseOutput",),
    ),
    _spec(
        Route.photo_compare,
        effort=Effort.medium,
        structured=True,
        streamed=False,
        timeout_s=TIMEOUT_COMPARE_S,
        cache=_SYSTEM_5M,
        image_cap=PhotoSize.px1568,
        prompt_name="compare",
        output_models=("CompareOutput",),
    ),
    _spec(
        Route.weekly_review,
        effort=Effort.medium,
        structured=True,
        streamed=False,
        timeout_s=TIMEOUT_REVIEW_S,
        cache=_SYSTEM_5M,
        image_cap=None,
        prompt_name="review",
        output_models=("WeeklyReviewOutput",),
    ),
    _spec(
        Route.translate,
        model="claude-haiku-5-5",
        effort=Effort.low,
        structured=True,
        streamed=False,
        timeout_s=TIMEOUT_TRANSLATE_S,
        cache=CachePolicy.none,
        image_cap=None,
        prompt_name="translate",
        output_models=("TranslateOutput",),
    ),
)

ROUTES: Final[Mapping[Route, RouteSpec]] = MappingProxyType({s.route: s for s in _TABLE})


def with_overrides(
    routes: Mapping[Route, RouteSpec],
    *,
    models: Mapping[Route, str] | None = None,
    efforts: Mapping[Route, Effort] | None = None,
) -> Mapping[Route, RouteSpec]:
    """A copy of the table with some models or efforts replaced (configuration; fixed per process)."""
    out = {
        route: spec.model_copy(
            update={
                "model": (models or {}).get(route, spec.model),
                "effort": (efforts or {}).get(route, spec.effort),
            }
        )
        for route, spec in routes.items()
    }
    return MappingProxyType(out)
