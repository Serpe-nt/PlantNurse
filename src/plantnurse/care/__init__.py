"""The care package (T34): standing risks, light advice, recovery, pests, technique, monthly report.

`register(container)` provides CareAdvisor, subscribes the handlers of care-advisor.md section 9 and adds the
four care jobs. Nothing here edits `app.py`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from plantnurse.care.advisor import CareAdvisorImpl
from plantnurse.care.handlers import Handlers
from plantnurse.care.translation_queue import TranslationQueue
from plantnurse.container import Daily, EveryTick, Monthly, SettingRef
from plantnurse.domain import events as ev
from plantnurse.domain.care_advisor import CareAdvisor

if TYPE_CHECKING:
    from plantnurse.container import Container

__all__ = ["register"]


def register(container: Container) -> None:
    from datetime import time

    from plantnurse.care import constants as k

    advisor = CareAdvisorImpl(container)
    container.provide(CareAdvisor, advisor)
    h = Handlers(advisor)
    bus = container.events

    def sub(event_type: type, handler: object) -> None:
        bus.subscribe(event_type, f"care.{handler.__name__}.{event_type.event_type}", handler)  # type: ignore[attr-defined,arg-type]

    for plant_event in (
        ev.PlantCreatedEvent,
        ev.PlantFactsChangedEvent,
        ev.SpeciesSetEvent,
        ev.PlacementChangedEvent,
        ev.ReadingRecordedEvent,
        ev.CareLoggedEvent,
        ev.SymptomRecordedEvent,
    ):
        sub(plant_event, h.on_plant)
    sub(ev.VoidedEvent, h.on_plants)
    sub(ev.VoidedEvent, h.on_voided_pests)
    sub(ev.LightUpdatedEvent, h.on_plants)
    sub(ev.HeatingSeasonChangedEvent, h.on_all_plants)
    sub(ev.RoomChangedEvent, h.on_room)
    sub(ev.SpeciesProfileChangedEvent, h.on_profile)
    sub(ev.WeatherSyncedEvent, h.on_weather)
    sub(ev.StatusChangedEvent, h.on_status)
    sub(ev.DiagnosisRecordedEvent, h.on_diagnosis)
    sub(ev.PlanRecordedEvent, h.on_plan)
    sub(ev.OccurrenceResolvedEvent, h.on_resolved)
    sub(ev.CareLoggedEvent, h.on_care_logged)
    sub(ev.PlantArchivedEvent, h.on_archived)
    sub(ev.PlantRestoredEvent, h.on_restored)
    sub(ev.PlantPurgedEvent, h.on_purged)
    sub(ev.MemberUpdatedEvent, TranslationQueue(advisor.d).on_member_updated)

    container.jobs.add(
        "care.risks", Daily(SettingRef("evaluation_time")), ("light.yesterday",), h.job_risks
    )
    container.jobs.add(
        "care.daily", Daily(SettingRef("evaluation_time")), ("care.risks",), h.job_daily
    )
    container.jobs.add("care.ai_requests", EveryTick(), (), h.job_ai_requests)
    container.jobs.add("care.monthly_report", Monthly(1, time(*k.REPORT_HOUR)), (), h.job_monthly)
