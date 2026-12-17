"""What the care package reaches through the container, looked up at call time.

Services, the engine, the species knowledge, light, weather, the intelligence protocol and the nudge store's
urgent-alert entry point are all optional at construction: nothing is looked up until a method needs it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.clock import local_date
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import PlantIntelligence, SpeciesKnowledge, SpeciesProfile, Translations
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import Language, ObservationKind, TaskKind, TaskOrigin
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.light_weather import Light, Weather, fallback_dark_months
from plantnurse.domain.nudges import UrgentAlerts
from plantnurse.domain.services import (
    Care,
    Health,
    Household,
    Inventory,
    NewOccurrence,
    Occurrence,
    Photos,
    Plant,
    Tasks,
    Users,
)
from plantnurse.events import Event, emit
from plantnurse.state import JsonValue

if TYPE_CHECKING:
    from plantnurse.container import Container

PACKAGE = "care"


class Deps:
    def __init__(self, container: Container) -> None:
        self.c = container

    # -- protocols ---------------------------------------------------------------------------
    @property
    def inventory(self) -> Inventory:
        return self.c.get(Inventory)

    @property
    def care(self) -> Care:
        return self.c.get(Care)

    @property
    def health(self) -> Health:
        return self.c.get(Health)

    @property
    def tasks(self) -> Tasks:
        return self.c.get(Tasks)

    @property
    def users(self) -> Users:
        return self.c.get(Users)

    @property
    def household(self) -> Household:
        return self.c.get(Household)

    @property
    def photos(self) -> Photos:
        return self.c.get(Photos)

    @property
    def engine(self) -> Engine:
        return self.c.get(Engine)

    @property
    def species(self) -> SpeciesKnowledge:
        return self.c.get(SpeciesKnowledge)

    @property
    def light(self) -> Light | None:
        return self.c.get(Light) if self.c.has(Light) else None

    @property
    def weather(self) -> Weather | None:
        return self.c.get(Weather) if self.c.has(Weather) else None

    @property
    def intelligence(self) -> PlantIntelligence | None:
        return self.c.get(PlantIntelligence) if self.c.has(PlantIntelligence) else None

    @property
    def alerts(self) -> UrgentAlerts | None:
        return self.c.get(UrgentAlerts) if self.c.has(UrgentAlerts) else None

    @property
    def translations(self) -> Translations | None:
        return self.c.get(Translations) if self.c.has(Translations) else None

    async def show(self, lang: Language, texts: Sequence[str]) -> tuple[str, ...]:
        """Model-written texts in the reader's language (i18n.md 5 rule 6).

        English reads nothing; with no translation service the English text stays.
        """
        found = self.translations
        if lang is Language.en or found is None or not texts:
            return tuple(texts)
        return await found.show(lang, texts)

    # -- time ----------------------------------------------------------------------------------
    def now(self) -> datetime:
        return self.c.clock.now()

    async def zone(self) -> ZoneInfo:
        return ZoneInfo(await self.household.time_zone())

    async def today(self) -> date:
        return local_date(self.now(), await self.zone())

    async def local(self, instant: datetime) -> date:
        return local_date(instant, await self.zone())

    async def dark_months(self) -> tuple[int, ...]:
        """Weather's dark months, else the latitude fallback (October to March without a location)."""
        weather = self.weather
        if weather is not None:
            try:
                return await weather.dark_months()
            except NotAvailable:
                pass
        location = await self.household.location()
        return fallback_dark_months(location.latitude if location is not None else None)

    # -- species -------------------------------------------------------------------------------
    async def profile(self, plant: Plant) -> SpeciesProfile:
        """The plant's profile, or the generic one (care-advisor.md 2.1)."""
        found = await self.species.get(plant.species_key) if plant.species_key else None
        return found if found is not None else self.species.generic_profile()

    async def sensitivity(self, plant: Plant) -> Any:
        """The watering class; None is the unknown class (the generic profile's), treated as average."""
        found = await self.species.get(plant.species_key) if plant.species_key else None
        return found.watering_sensitivity if found is not None else None

    # -- package_state -------------------------------------------------------------------------
    async def sget(self, key: str) -> JsonValue | None:
        async with self.c.db.session() as session:
            return await self.c.state_for(PACKAGE).get(session, key)

    async def sset(self, key: str, value: JsonValue) -> None:
        async with self.c.db.transaction() as session:
            await self.c.state_for(PACKAGE).set(session, key, value)

    async def sdel(self, key: str) -> None:
        async with self.c.db.transaction() as session:
            await self.c.state_for(PACKAGE).delete(session, key)

    async def slist(self, prefix: str) -> Mapping[str, JsonValue]:
        return await self.c.state_for(PACKAGE).list(prefix)

    # -- events and occurrences ----------------------------------------------------------------
    async def emit(self, session: AsyncSession, event_cls: type[Event], /, **fields: Any) -> None:
        await emit(session, event_cls(occurred_at=self.now(), **fields))

    async def occurrence(
        self,
        plant_id: PlantId,
        kind: TaskKind,
        origin: TaskOrigin,
        due_on: date,
        key: str,
        *,
        source_ref: str | None = None,
        payload: Mapping[str, Any] | None = None,
        observation: ObservationKind | None = None,
    ) -> Occurrence:
        """One occurrence by the system actor with the engine's window; the key makes a repeat harmless."""
        window = await self.engine.window_for(kind, origin, plant_id, due_on)
        created = await self.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=plant_id,
                kind=kind,
                origin=origin,
                due_on=due_on,
                earliest_on=window.earliest_on,
                latest_on=window.latest_on,
                idempotency_key=key,
                source_ref=source_ref,
                observation=observation,
                payload=payload,
            ),
        )
        await self._queue_payload_text(payload)
        return created

    async def _queue_payload_text(self, payload: Mapping[str, Any] | None) -> None:
        """Queue the stored English payload text for every other language a member reads (i18n.md 5 rules 5, 8)."""
        text = payload.get("text") if payload else None
        found = self.translations
        if not isinstance(text, str) or not text or found is None or not self.c.has(Users):
            return
        langs = {m.language for m in await self.users.members()} - {Language.en}
        for lang in sorted(langs, key=lambda language: language.value):
            await found.request(lang, [text])

    async def occurrence_id(self, *args: Any, **kwargs: Any) -> OccurrenceId:
        return (await self.occurrence(*args, **kwargs)).id
