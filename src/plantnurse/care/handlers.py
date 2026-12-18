"""Subscribers and jobs of the care package (care-advisor.md section 9). Every one tolerates a repeat."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from plantnurse.care import constants as k
from plantnurse.care.advisor import CareAdvisorImpl
from plantnurse.care.deps import PACKAGE
from plantnurse.domain import events as ev
from plantnurse.domain.enums import PlanKind, TaskState, UrgentAlertKind
from plantnurse.domain.errors import NotAvailable, NotFound
from plantnurse.domain.ids import PlantId
from plantnurse.domain.light_weather import OutdoorAlert
from plantnurse.domain.nudges import FrostPayload, GustPayload, HeatPayload


def _profile_serves(plant_key: str | None, profile_key: str) -> bool:
    """A profile is stored under its species key, or under the genus alone when care does not differ by
    species: a genus profile also serves the genus's species (ai-routes.md SpeciesKnowledge)."""
    if plant_key is None:
        return False
    return plant_key == profile_key or plant_key.split(" ")[0] == profile_key


class Handlers:
    def __init__(self, advisor: CareAdvisorImpl) -> None:
        self.a = advisor
        self.d = advisor.d

    # -- risks -----------------------------------------------------------------------------------
    async def evaluate(self, plant_id: PlantId) -> None:
        try:
            await self.a.evaluate_risks(plant_id)
        except NotFound:  # purged since the event was written
            return

    async def on_plant(self, event: Any) -> None:
        await self.evaluate(event.plant_id)
        await self._watch(event.plant_id)

    async def _watch(self, plant_id: PlantId) -> None:
        try:
            plant = await self.d.inventory.plant(plant_id)
        except NotFound:
            return
        if plant.archived_at is None:
            await self.a.pests.ensure_watch(plant)

    async def on_plants(self, event: Any) -> None:
        for plant_id in event.plant_ids:
            await self.evaluate(plant_id)

    async def on_all_plants(self, _event: Any) -> None:
        for plant in await self.d.inventory.plants():
            await self.evaluate(plant.id)

    async def on_room(self, event: ev.RoomChangedEvent) -> None:
        for plant in await self.d.inventory.plants_in_room(event.room_id):
            await self.evaluate(plant.id)

    async def on_profile(self, event: ev.SpeciesProfileChangedEvent) -> None:
        for plant in await self.d.inventory.plants():
            if _profile_serves(plant.species_key, event.species_key):
                await self.evaluate(plant.id)

    # -- health ----------------------------------------------------------------------------------
    async def on_status(self, event: ev.StatusChangedEvent) -> None:
        try:
            await self.a.recovery.on_status_changed(event)
        except NotFound:
            return

    async def on_diagnosis(self, event: ev.DiagnosisRecordedEvent) -> None:
        try:
            plant = await self.d.inventory.plant(event.plant_id)
        except NotFound:
            return
        if plant.archived_at is not None:
            return
        await self.a.risks.open_noticed(plant.id, event.risks_noticed, event.diagnosis_id)
        await self.evaluate(plant.id)
        if event.pest_type is not None:
            await self.a.pests.start(plant, event.pest_type, event.diagnosis_id)
        await self.a.recovery.on_diagnosis(plant, event.diagnosis_id)

    async def on_plan(self, event: ev.PlanRecordedEvent) -> None:
        if event.plan_kind is PlanKind.staged:
            return
        try:
            await self.a.recovery.on_plan_recorded(event)
        except NotFound:
            return

    async def on_resolved(self, event: ev.OccurrenceResolvedEvent) -> None:
        if event.record_ref is not None and event.record_ref.startswith("reading:"):
            await self.evaluate(
                event.plant_id
            )  # a check done with a reading emits no reading_recorded
        if event.state is TaskState.done:
            await self._sync_pests()

    async def on_voided_pests(self, _event: ev.VoidedEvent) -> None:
        """An undo reopens occurrences without an occurrence event; the pest protocols take their answers back."""
        await self._sync_pests()

    async def on_care_logged(self, _event: ev.CareLoggedEvent) -> None:
        """Logged care resolves occurrences as a side effect and names them in no other event."""
        await self._sync_pests()

    async def _sync_pests(self) -> None:
        try:
            await self.a.pests.sync()
        except NotFound:  # a plant purged since
            return

    # -- lifecycle ---------------------------------------------------------------------------------
    async def on_archived(self, event: ev.PlantArchivedEvent) -> None:
        await self.a.risks.close_all_of(event.plant_id)
        await self.a.pests.on_archived(event.plant_id)
        await self.a.recovery.on_archived(event.plant_id)

    async def on_restored(self, event: ev.PlantRestoredEvent) -> None:
        try:
            await self.a.recovery.on_restored(event.plant_id)
        except NotFound:
            return
        await self.evaluate(event.plant_id)

    async def on_purged(self, event: ev.PlantPurgedEvent) -> None:
        for prefix in (f"dismissed:{event.plant_id}:", f"weather_episode:{event.plant_id}:"):
            for key in await self.d.slist(prefix):
                await self.d.sdel(key)
        await self.a.reports.purge_plant(event.plant_id)

    # -- weather ---------------------------------------------------------------------------------
    async def on_weather(self, event: ev.WeatherSyncedEvent) -> None:
        await self.on_all_plants(event)
        weather, alerts = self.d.weather, self.d.alerts
        if weather is None:
            return
        for plant in await self.d.inventory.plants():
            if not plant.outdoor:
                # a stay indoors ends the plant's episodes; a later cold night starts its own (care-advisor.md 9)
                await self._forget_ended_episodes(plant.id, set())
                continue
            profile = await self.d.profile(plant)
            try:
                found = await weather.outdoor_alerts(plant.id, profile.min_temperature_c)
            except NotAvailable:
                continue
            await self._forget_ended_episodes(plant.id, {a.kind for a in found})
            for alert in found:
                alert_key = await self._episode_key(plant.id, alert)
                async with self.d.c.db.transaction() as session:
                    first = await self.d.c.state_for(PACKAGE).set_if_absent(
                        session, f"weather_alert:{alert_key}", {"at": self.d.now().isoformat()}
                    )
                    if first:
                        await self.d.emit(
                            session, ev.WeatherAlertEvent,
                            plant_id=plant.id, kind=alert.kind, urgent=alert.urgent, key=alert_key,
                        )  # fmt: skip
                if not alert.urgent or alerts is None:
                    continue
                payload: FrostPayload | HeatPayload | GustPayload
                if alert.kind is UrgentAlertKind.frost:
                    # only a stored profile has a species minimum; the generic one is an estimate (None)
                    stored = (
                        await self.d.species.get(plant.species_key) if plant.species_key else None
                    )
                    payload = FrostPayload(
                        forecast_min_c=alert.value,
                        species_min_c=stored.min_temperature_c if stored is not None else None,
                        first_cold_hour=alert.first_hour_end,
                    )
                elif alert.kind is UrgentAlertKind.heat:
                    payload = HeatPayload(max_temp_c=alert.value, first_hour=alert.first_hour_end)
                else:
                    payload = GustPayload(max_gust_ms=alert.value, first_hour=alert.first_hour_end)
                await alerts.raise_alert(alert_key, alert.kind, (plant.id,), payload)

    async def _episode_key(self, plant_id: PlantId, alert: OutdoorAlert) -> str:
        """One key per weather episode. The weather key carries the date of the first qualifying hour in the
        window, which moves past midnight while one cold night goes on; an alert whose first hour has already
        started continues the episode this plant and kind last saw, and keeps that key."""
        marker = f"weather_episode:{plant_id}:{alert.kind.value}"
        now = self.d.now()
        last = await self.d.sget(marker)
        recorded: str | None = None
        if isinstance(last, dict):
            last_key, last_at = last.get("key"), last.get("at")
            if (
                isinstance(last_key, str)
                and isinstance(last_at, str)
                and now - datetime.fromisoformat(last_at) <= k.WEATHER_ALERT_EPISODE_STALE
            ):
                recorded = last_key
        started = alert.first_hour_end - timedelta(hours=1) <= now
        if recorded is not None and (
            started or recorded == alert.key or recorded.startswith(f"{alert.key}.")
        ):
            key = recorded  # the running episode, perhaps with a ".n" suffix
        else:
            # a new episode whose date key an ended one used: the first free ".n" (care-advisor.md 9)
            key, n = alert.key, 2
            while await self.d.sget(f"weather_alert:{key}") is not None:
                key, n = f"{alert.key}.{n}", n + 1
        await self.d.sset(marker, {"key": key, "at": now.isoformat()})
        return key

    async def _forget_ended_episodes(self, plant_id: PlantId, active: set[UrgentAlertKind]) -> None:
        """A kind with no qualifying hour left in the window ended its episode."""
        for kind in (UrgentAlertKind.frost, UrgentAlertKind.heat, UrgentAlertKind.gust):
            if kind not in active:
                await self.d.sdel(f"weather_episode:{plant_id}:{kind.value}")

    # -- jobs ------------------------------------------------------------------------------------
    async def job_risks(self, _now: datetime) -> None:
        for plant in await self.d.inventory.plants():
            await self.evaluate(plant.id)

    async def job_daily(self, _now: datetime) -> None:
        for plant in await self.d.inventory.plants():
            await self.a.spots.look_ahead(plant)
            if plant.new_to_home_on is not None:
                await self.a.pests.ensure_watch(plant)
        await self._sync_pests()
        await self.a.recovery.daily()
        await self.a.recovery.risk_photos()
        cutoff = self.d.now() - k.WEATHER_ALERT_KEEP
        for key, value in (await self.d.slist("weather_alert:")).items():
            at = value.get("at") if isinstance(value, dict) else None
            if isinstance(at, str) and datetime.fromisoformat(at) < cutoff:
                await self.d.sdel(key)

    async def job_ai_requests(self, _now: datetime) -> None:
        await self.a.recovery.ai_requests()

    async def job_monthly(self, _now: datetime) -> None:
        today: date = await self.d.today()
        previous = today.replace(day=1) - timedelta(days=1)
        await self.a.build_report(f"{previous.year}-{previous.month:02d}")
