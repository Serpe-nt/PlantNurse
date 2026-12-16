"""Engine texts in the reader's language (i18n.md): guarded advice and can_complete in Ukrainian."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest

from plantnurse.domain.care_advisor import CareAdvisor, PestProtocolView, Technique
from plantnurse.domain.enums import (
    CheckKind,
    DecisionAction,
    GrowingMedium,
    Language,
    PestPhase,
    PestType,
    PlantStatus,
    ReadingLevel,
    TaskKind,
    WateringMethod,
)
from plantnurse.domain.ids import OccurrenceId, PlantId, ProtocolId
from plantnurse.domain.nudges import (
    FrostPayload,
    GustPayload,
    HeatPayload,
    NudgeStore,
    OverdueTroublePayload,
    PestsNearbyPayload,
    UrgentAlertContent,
)
from plantnurse.domain.services import AdviceChanged, Users
from plantnurse.engine.guards import wording
from plantnurse.engine.guards.advice import _alert_summary
from plantnurse.engine.guards.copy import COPY
from plantnurse.engine.guards.facts import Facts
from tests.engine.conftest import EngineWorld
from tests.engine.support import AVG, HOUR, MIN, past_calibration, read_ago
from tests.fakes.lang import mark

EN, UK = Language.en, Language.uk
FD = CheckKind.finger_depth
LATIN_WORD = re.compile(r"[A-Za-z]+")
ALLOWED_LATIN = {"OK", "C"}  # "C" is the unit in °C


def latin_words(text: str, names: tuple[str, ...] = ()) -> list[str]:
    for name in names:
        text = text.replace(name, "")
    text = text.replace("[uk] ", "")
    return [w for w in LATIN_WORD.findall(text) if w not in ALLOWED_LATIN]


class MarkingAdvisor:
    """The advisor part guarded_advice reads; answers like the fakes: English, or marked."""

    def __init__(self) -> None:
        self.pest: PestProtocolView | None = None
        self.seen: list[Language] = []

    async def active_pest_protocol(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> PestProtocolView | None:
        self.seen.append(lang)
        return mark(lang, self.pest)

    async def technique_for(self, plant_id: PlantId, *, lang: Language = Language.en) -> Technique:
        self.seen.append(lang)
        return mark(
            lang,
            Technique(
                plant_id=plant_id,
                method=WateringMethod.soak_and_drain,
                key="technique.soak_and_drain",
                amount_min_ml=400,
                amount_max_ml=650,
                amount_is_estimate=False,
                empty_saucer=True,
                text="About 400-650 ml, soak and drain.",
                notes=(),
            ),
        )


@pytest.fixture
def advisor(bare_world: EngineWorld) -> MarkingAdvisor:
    stub = MarkingAdvisor()
    bare_world.container.provide(CareAdvisor, cast(Any, stub))
    return stub


async def admin_name(w: EngineWorld) -> str:
    return (await w.container.get(Users).admin()).display_name


def pest_view(plant: PlantId, started: datetime) -> PestProtocolView:
    return PestProtocolView(
        protocol_id=ProtocolId(1),
        plant_id=plant,
        pest_type=PestType.spider_mites,
        started_at=started,
        phase=PestPhase.rounds,
        rounds_total=3,
        rounds_done=1,
        next_due_on=None,
        clean_inspections=0,
        key="pest.spider_mites",
        text="Spider mites: treatment round 2 of 3 due today.",
    )


# -- the household with a hold, an alert, a fact, an estimate and a member's name ----------------


async def test_english_evidence_is_unchanged_and_names_the_member(
    bare_world: EngineWorld, advisor: MarkingAdvisor
) -> None:
    w = bare_world
    pid = await past_calibration(w)
    await read_ago(w, pid, FD, ReadingLevel.wet, 2 * HOUR)
    name = await admin_name(w)
    advice = await w.engine.guarded_advice(pid)
    pattern = rf"Soil reported wet (today|yesterday) at \d\d:\d\d by {re.escape(name)}"
    assert re.fullmatch(pattern, advice.evidence[0].summary)
    assert advice.holds[0].reason.startswith(
        "Soil was reported wet in the last 24 hours: no watering yet. (Soil reported wet"
    )
    assert advice.estimates == () or advice.estimates[0].summary.endswith("(estimate)")
    assert advisor.seen == [EN, EN]


async def test_ukrainian_advice_has_a_hold_an_alert_a_fact_an_estimate_and_a_name(
    bare_world: EngineWorld, advisor: MarkingAdvisor
) -> None:
    w = bare_world
    pid = await past_calibration(w, status=PlantStatus.stressed)
    await read_ago(w, pid, FD, ReadingLevel.wet, 2 * HOUR)
    advisor.pest = pest_view(pid, w.clock.now())
    name = await admin_name(w)
    advice = await w.engine.guarded_advice(pid, lang=UK)
    assert advice.action is DecisionAction.skip
    fact = advice.evidence[0].summary
    assert re.fullmatch(rf"Ґрунт мокрий, (сьогодні|вчора) о \d\d:\d\d — {re.escape(name)}", fact)
    assert advice.evidence[1].summary.startswith("Полито ")
    assert advice.evidence[1].summary.endswith(f" — {name}")
    water, feed = advice.holds
    assert water.kind == "water" and feed.kind == "feed"
    assert (
        water.reason
        == f"За останні 24 години ґрунт позначено як мокрий: поливати ще рано. ({fact})"
    )
    assert feed.reason == "Поки рослина у скруті, підживлювати не варто."
    assert advice.estimates, "an estimate stands apart from the facts"
    assert advice.estimates[0].is_estimate
    assert advice.estimates[0].summary.endswith("(орієнтовно)")
    # the reader's language reaches the care advisor: its mark arrives inside our output
    assert advice.technique == "[uk] About 400-650 ml, soak and drain."
    assert [(a.kind, a.summary) for a in advice.alerts] == [
        ("pest", "[uk] Spider mites: treatment round 2 of 3 due today.")
    ]
    assert advisor.seen == [UK, UK]
    texts = [
        fact,
        advice.evidence[1].summary,
        water.reason,
        feed.reason,
        advice.estimates[0].summary,
        *(e.summary for h in advice.holds for e in h.evidence),
    ]
    for text in texts:
        assert latin_words(text, (name,)) == [], text


async def test_a_reservoir_plant_in_ukrainian_uses_the_feminine_and_masculine_forms(
    bare_world: EngineWorld, advisor: MarkingAdvisor
) -> None:
    w = bare_world
    bark = await past_calibration(w, medium=GrowingMedium.bark)
    await read_ago(w, bark, CheckKind.bark_weight, ReadingLevel.wet, 2 * HOUR)
    summary = (await w.engine.guarded_advice(bark, lang=UK)).evidence[0].summary
    assert summary.startswith("Кора мокра, ")
    reservoir = await past_calibration(w, medium=GrowingMedium.clay_pebbles_reservoir)
    await read_ago(w, reservoir, CheckKind.reservoir, ReadingLevel.fine, 2 * HOUR)
    advice = await w.engine.guarded_advice(reservoir, lang=UK)
    assert advice.evidence[0].summary.startswith("Резервуар у нормі, ")
    assert advice.holds[0].reason.startswith("За останні 24 години води в резервуарі")


async def test_a_plant_with_no_watering_and_no_reading_in_ukrainian(
    bare_world: EngineWorld, advisor: MarkingAdvisor
) -> None:
    w = bare_world
    pid = await w.new_plant(sensitivity=AVG)
    advice = await w.engine.guarded_advice(pid, lang=UK)
    assert advice.action is DecisionAction.check_first
    assert advice.evidence == ()


class StoredAlerts:
    """A NudgeStore that holds one open urgent alert (guarded_advice reads only open_alerts)."""

    def __init__(self, content: UrgentAlertContent) -> None:
        self.nudges = (SimpleNamespace(content=content),)

    async def open_alerts(self, on: date, plant_id: PlantId | None = None) -> tuple[Any, ...]:
        return self.nudges


async def test_a_stored_urgent_alert_is_shown_in_the_language_asked(
    bare_world: EngineWorld, advisor: MarkingAdvisor
) -> None:
    w = bare_world
    pid = await past_calibration(w)
    payload, english, ukrainian = ALERTS["frost"]
    w.container.provide(NudgeStore, cast(Any, StoredAlerts(_content(payload))))
    assert [(a.kind, a.summary) for a in (await w.engine.guarded_advice(pid)).alerts][:1] == [
        ("urgent", english)
    ]
    uk = await w.engine.guarded_advice(pid, lang=UK)
    assert [(a.kind, a.summary) for a in uk.alerts][:1] == [("urgent", ukrainian)]


# -- can_complete -------------------------------------------------------------------------------


async def test_can_complete_composes_its_evidence_in_the_language_asked(
    bare_world: EngineWorld, advisor: MarkingAdvisor
) -> None:
    w = bare_world
    pid = await past_calibration(w)
    water = await w.occurrence(pid, TaskKind.water, w.today)
    seen = (await w.engine.guarded_advice(pid)).care_state_revision
    await read_ago(w, pid, FD, ReadingLevel.moist, MIN)
    english = await w.engine.can_complete(water, seen)
    ukrainian = await w.engine.can_complete(water, seen, lang=UK)
    assert isinstance(english, AdviceChanged) and isinstance(ukrainian, AdviceChanged)
    assert english.evidence[0].summary.startswith("Soil reported moist ")
    assert ukrainian.evidence[0].summary.startswith("Ґрунт вологий, ")
    assert ukrainian.current_action is english.current_action


# -- units of the wording ------------------------------------------------------------------------

ZONE = ZoneInfo("Europe/Kyiv")
FACTS = cast(Facts, SimpleNamespace(zone=ZONE, today=date(2026, 12, 16), names={}))


@pytest.mark.parametrize(
    ("lang", "expected"),
    [
        (EN, ["today at 09:05", "yesterday at 09:05", "on Sat 12 Dec at 09:05"]),
        (UK, ["сьогодні о 09:05", "вчора о 09:05", "сб, 12 груд., о 09:05"]),
    ],
)
def test_when_says_today_yesterday_or_the_date(lang: Language, expected: list[str]) -> None:
    at = [datetime(2026, 12, d, 7, 5, tzinfo=UTC) for d in (16, 15, 12)]
    assert [wording.when(a, FACTS, lang) for a in at] == expected


def test_rain_evidence_in_both_languages() -> None:
    at = datetime(2026, 12, 16, 7, 5, tzinfo=UTC)
    rain = SimpleNamespace(id=1, happened_at=at, amount_mm=2.5)
    dry = SimpleNamespace(id=2, happened_at=at, amount_mm=None)
    assert (
        wording.rain_evidence(cast(Any, rain), FACTS).summary
        == "2.5 mm of rain inferred today at 09:05"
    )
    assert wording.rain_evidence(cast(Any, dry), FACTS).summary == "Rain inferred today at 09:05"
    assert (
        wording.rain_evidence(cast(Any, rain), FACTS, UK).summary
        == "За даними погоди, сьогодні о 09:05 був дощ (2,5 мм)"
    )


def test_an_unknown_member_is_someone() -> None:
    assert wording.who(FACTS, None, EN) == "someone"
    assert wording.who(FACTS, None, UK) == "хтось"


def _content(payload: Any) -> UrgentAlertContent:
    return UrgentAlertContent(
        key="k",
        plant_ids=(PlantId(1),),
        payload=payload,
        raised_at=datetime(2026, 12, 16, 7, 0, tzinfo=UTC),
    )


ALERTS = {
    "frost": (
        FrostPayload(
            forecast_min_c=-1.5,
            species_min_c=None,
            first_cold_hour=datetime(2026, 12, 16, 7, 0, tzinfo=UTC),
        ),
        "Frost alert: forecast low -1.5 C.",
        "Загроза приморозку: прогноз мінімуму -1,5 °C.",
    ),
    "heat": (
        HeatPayload(max_temp_c=36, first_hour=datetime(2026, 12, 16, 7, 0, tzinfo=UTC)),
        "Heat alert: up to 36 C.",
        "Спека: до 36 °C.",
    ),
    "gust": (
        GustPayload(max_gust_ms=14.5, first_hour=datetime(2026, 12, 16, 7, 0, tzinfo=UTC)),
        "Wind alert: gusts up to 14.5 m/s.",
        "Сильний вітер: пориви до 14,5 м/с.",
    ),
    "overdue": (
        OverdueTroublePayload(
            occurrence_id=OccurrenceId(1),
            task_kind=TaskKind.water,
            original_latest_on=date(2026, 12, 14),
            status=PlantStatus.critical,
        ),
        "A plant in trouble has a care task two days overdue.",
        "Рослина у скруті: догляд прострочено на два дні.",
    ),
    "pests": (
        PestsNearbyPayload(pest_type=None, source_plant_id=PlantId(2), occurrence_id=None),
        "Pests were found on a plant nearby: inspect this one.",
        "Поруч на рослині знайшли шкідників: огляньте й цю.",
    ),
}


@pytest.mark.parametrize("name", list(ALERTS))
def test_urgent_alert_summaries(name: str) -> None:
    payload, english, ukrainian = ALERTS[name]
    assert _alert_summary(_content(payload), EN) == english
    assert _alert_summary(_content(payload), UK) == ukrainian
    assert latin_words(ukrainian.replace("°C", "")) == []


# -- the catalog ----------------------------------------------------------------------------------


def test_every_reading_level_has_both_forms_in_both_languages() -> None:
    for level in ReadingLevel:
        for gender in ("m", "f"):
            assert COPY.t(EN, f"level.{level.value}.{gender}")
            assert COPY.t(UK, f"level.{level.value}.{gender}")


def test_the_ukrainian_catalog_has_no_latin_word() -> None:
    for key in sorted(COPY.keys()):
        text = COPY.t(
            UK,
            key,
            **dict.fromkeys(
                (
                    "noun",
                    "word",
                    "when",
                    "who",
                    "day",
                    "time",
                    "reason",
                    "evidence",
                    "amount",
                    "value",
                ),
                "x",
            ),
        )
        assert latin_words(text.replace("x", "")) == [], key
