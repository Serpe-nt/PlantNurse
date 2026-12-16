"""Conformance suites of the services protocols (services.md, T03).

UsersConformance, HouseholdConformance, InventoryConformance, PhotosConformance,
MessageMapConformance, CareConformance, HealthConformance, NotesConformance, TasksConformance.

Every suite runs against the canonical household (tests/fakes/household.py). A subject's arrange is a
ServicesArrange: the fully wired bundle (the protocols not under test are the real or fake ones the
implementation works with), the household's IDs, an admin actor (Alex) and a helper actor (Anna).
"""

from __future__ import annotations

import io
import math
from collections.abc import Mapping
from datetime import UTC, date, time, timedelta
from decimal import Decimal
from typing import Any, Protocol, cast

import pytest
from PIL import Image

from plantnurse.config import DEFAULTS
from plantnurse.domain.actor import STRANGER, SYSTEM, Actor
from plantnurse.domain.enums import (
    CareKind,
    CareOrigin,
    CheckKind,
    ClaimState,
    Compass8,
    Drainage,
    EnvironmentKind,
    FactState,
    GrowingMedium,
    HeightPreset,
    HeightSource,
    IssueKey,
    Language,
    LastWateringBand,
    LazyFact,
    NudgeSwitch,
    ObservationKind,
    ObstructionPreset,
    PhotoSize,
    PhotoSource,
    PlantStatus,
    PotMaterial,
    PotSize,
    ReadingLevel,
    ReadingMeaning,
    Role,
    SpotDistance,
    SpotSide,
    StatusSource,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
    ViewType,
    VoidReason,
    WindowSizePreset,
)
from plantnurse.domain.errors import (
    Conflict,
    NotFound,
    PermissionDenied,
    Refused,
    ValidationFailed,
)
from plantnurse.domain.ids import (
    InviteId,
    MemberId,
    OccurrenceId,
    OperationId,
    PlantId,
    RoomId,
)
from plantnurse.domain.services import (
    AdviceChanged,
    AlreadyResolved,
    Care,
    CareInput,
    Completed,
    CompletionInput,
    Health,
    Household,
    Inventory,
    MessageMap,
    NewOccurrence,
    NewPlant,
    Notes,
    Photos,
    Placement,
    PlacementInput,
    PlantFactsUpdate,
    ReadingInput,
    ServicesBundle,
    SettingsUpdate,
    Tasks,
    UndoTarget,
    Users,
)
from tests.contracts.engine import today_of
from tests.contracts.subject import Subject
from tests.fakes.factories import room as room_geometry
from tests.fakes.household import LOCATION

MIN = timedelta(minutes=1)
HOUR = timedelta(hours=1)
DAYS = timedelta(days=1)


class ServicesArrange(Protocol):
    bundle: ServicesBundle
    ids: Mapping[str, int]
    admin: Actor
    helper: Actor

    async def events(self, event_type: str) -> list[Any]: ...


def arr_of(subject: Subject[Any]) -> ServicesArrange:
    return cast(ServicesArrange, subject.arrange)


def pid(arr: ServicesArrange, key: str) -> PlantId:
    return PlantId(arr.ids[key])


def today(subject: Subject[Any]) -> date:
    return today_of(subject)


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 48), (30, 120, 40)).save(out, "PNG")
    return out.getvalue()


def op(n: int) -> OperationId:
    return OperationId(f"op-{n:04d}")


async def denied(call: Any) -> None:
    with pytest.raises(PermissionDenied):
        await call


async def occurrence(
    arr: ServicesArrange,
    subject: Subject[Any],
    plant: str,
    kind: TaskKind = TaskKind.water,
    *,
    key: str,
    origin: TaskOrigin = TaskOrigin.decision,
    earliest: int = -1,
    latest: int = 1,
    **extra: Any,
) -> OccurrenceId:
    day = today(subject)
    new = NewOccurrence(
        plant_id=pid(arr, plant),
        kind=kind,
        origin=origin,
        due_on=day,
        earliest_on=day + earliest * DAYS,
        latest_on=day + latest * DAYS,
        idempotency_key=key,
        **extra,
    )
    return (await arr.bundle.tasks.create(SYSTEM, new)).id


def actors(arr: ServicesArrange) -> dict[str, Actor]:
    return {"admin": arr.admin, "helper": arr.helper, "stranger": STRANGER, "system": SYSTEM}


class UsersConformance:
    async def test_resolve(self, subject: Subject[Users]) -> None:
        assert (await subject.impl.resolve(100001)).is_admin
        assert (await subject.impl.resolve(100002)).kind.value == "helper"
        assert await subject.impl.resolve(424242) == STRANGER

    async def test_ensure_admin_is_idempotent_and_the_name_follows_touch_profile(
        self, subject: Subject[Users]
    ) -> None:
        arr = arr_of(subject)
        admin = await subject.impl.ensure_admin(100001)
        assert admin.id == arr.admin.member_id and admin.role is Role.admin
        before = len(await arr.events("member_updated"))
        assert (await subject.impl.ensure_admin(100001)).id == admin.id
        assert len(await arr.events("member_updated")) == before
        await subject.impl.touch_profile(100001, "N" * 100)
        assert len((await subject.impl.member(admin.id)).display_name) == 64

    async def test_ensure_admin_reports_the_admin_it_demotes(self, subject: Subject[Users]) -> None:
        arr = arr_of(subject)
        before = len(await arr.events("member_updated"))
        promoted = await subject.impl.ensure_admin(100002)  # the helper becomes the admin
        assert promoted.role is Role.admin
        assert (await subject.impl.member(cast(MemberId, arr.admin.member_id))).role is Role.helper
        assert len(await arr.events("member_updated")) == before + 2  # promoted and demoted

    async def test_role_matrix_for_admin_only_operations(self, subject: Subject[Users]) -> None:
        arr = arr_of(subject)
        invite = await subject.impl.create_invite(arr.admin)
        for name in ("helper", "stranger", "system"):
            actor = actors(arr)[name]
            await denied(subject.impl.create_invite(actor))
            await denied(subject.impl.pending_invites(actor))
            await denied(subject.impl.revoke_invite(actor, invite.invite_id))
            await denied(
                subject.impl.remove_member(
                    actor, cast(MemberId, arr.helper.member_id), purge_conversations=False
                )
            )
            await denied(
                subject.impl.request_conversation_purge(actor, cast(MemberId, arr.helper.member_id))
            )
        assert [i.id for i in await subject.impl.pending_invites(arr.admin)] == [invite.invite_id]

    async def test_switches_are_own_only(self, subject: Subject[Users]) -> None:
        arr = arr_of(subject)
        helper_id, admin_id = (
            cast(MemberId, arr.helper.member_id),
            cast(MemberId, arr.admin.member_id),
        )
        updated = await subject.impl.set_switches(arr.helper, helper_id, care_messages=False)
        assert not updated.care_messages_on and updated.urgent_alerts_on
        await denied(subject.impl.set_switches(arr.admin, helper_id, care_messages=True))
        await denied(subject.impl.set_switches(arr.helper, admin_id, care_messages=False))
        for actor in (SYSTEM, STRANGER):
            await denied(subject.impl.set_switches(actor, helper_id, care_messages=True))
        assert len(await arr.events("switches_changed")) == 1

    async def test_language_is_english_until_the_member_sets_their_own(
        self, subject: Subject[Users]
    ) -> None:
        arr = arr_of(subject)
        helper_id = cast(MemberId, arr.helper.member_id)
        assert (await subject.impl.member(helper_id)).language is Language.en
        before = len(await arr.events("member_updated"))
        updated = await subject.impl.set_language(arr.helper, Language.uk)
        assert updated.id == helper_id and updated.language is Language.uk
        assert (await subject.impl.member(helper_id)).language is Language.uk
        assert (await subject.impl.admin()).language is Language.en
        await subject.impl.set_language(arr.helper, Language.uk)  # unchanged: no event
        assert len(await arr.events("member_updated")) == before + 1
        for actor in (SYSTEM, STRANGER):
            await denied(subject.impl.set_language(actor, Language.uk))

    async def test_recipients_and_eligibility(self, subject: Subject[Users]) -> None:
        arr = arr_of(subject)
        admin_id, helper_id = (
            cast(MemberId, arr.admin.member_id),
            cast(MemberId, arr.helper.member_id),
        )
        assert [m.id for m in await subject.impl.recipients(NudgeSwitch.care_messages)] == [
            admin_id,
            helper_id,
        ]
        assert [m.id for m in await subject.impl.recipients(NudgeSwitch.always_on)] == [admin_id]
        await subject.impl.set_switches(arr.helper, helper_id, urgent_alerts=False)
        assert [m.id for m in await subject.impl.recipients(NudgeSwitch.urgent_alerts)] == [
            admin_id
        ]
        assert not await subject.impl.is_eligible(helper_id, NudgeSwitch.urgent_alerts)
        assert await subject.impl.is_eligible(helper_id, NudgeSwitch.care_messages)
        assert not await subject.impl.is_eligible(helper_id, NudgeSwitch.always_on)

    async def test_invite_flow_and_every_refusal(self, subject: Subject[Users]) -> None:
        arr = arr_of(subject)
        invite = await subject.impl.create_invite(arr.admin)
        assert len(invite.code) == 32
        assert invite.expires_at == subject.clock.now() + DEFAULTS.invite_ttl
        joined = await subject.impl.redeem_invite(invite.code, 555001, "Robin")
        assert joined.role is Role.helper and joined.display_name == "Robin"
        assert (await subject.impl.resolve(555001)).kind.value == "helper"
        for code, expected in ((invite.code, "used"), ("x" * 32, "unknown")):
            with pytest.raises(Refused) as err:
                await subject.impl.redeem_invite(code, 555002, "Sam")
            assert err.value.code == expected
        second = await subject.impl.create_invite(arr.admin)
        with pytest.raises(Refused) as member:
            await subject.impl.redeem_invite(second.code, 555001, "Robin")
        assert member.value.code == "already_member"
        revoked = await subject.impl.create_invite(arr.admin)
        await subject.impl.revoke_invite(arr.admin, revoked.invite_id)
        with pytest.raises(Refused) as gone:
            await subject.impl.redeem_invite(revoked.code, 555003, "Kim")
        assert gone.value.code == "revoked"
        with pytest.raises(Refused) as again:
            await subject.impl.revoke_invite(arr.admin, revoked.invite_id)
        assert again.value.code == "not_pending"
        subject.clock.advance(DEFAULTS.invite_ttl + MIN)
        with pytest.raises(Refused) as old:
            await subject.impl.redeem_invite(second.code, 555004, "Lee")
        assert old.value.code == "expired"
        with pytest.raises(NotFound):
            await subject.impl.revoke_invite(arr.admin, InviteId(99999))

    async def test_removal(self, subject: Subject[Users]) -> None:
        arr = arr_of(subject)
        helper_id, admin_id = (
            cast(MemberId, arr.helper.member_id),
            cast(MemberId, arr.admin.member_id),
        )
        with pytest.raises(Refused) as own:
            await subject.impl.remove_member(arr.admin, admin_id, purge_conversations=False)
        assert own.value.code == "self"
        await subject.impl.remove_member(arr.admin, helper_id, purge_conversations=True)
        assert [m.id for m in await subject.impl.members()] == [admin_id]
        assert {m.id for m in await subject.impl.members(include_removed=True)} == {
            admin_id,
            helper_id,
        }
        assert (await subject.impl.member(helper_id)).removed_at == subject.clock.now()
        assert await subject.impl.resolve(100002) == STRANGER
        assert len(await arr.events("member_removed")) == 1
        with pytest.raises(NotFound):
            await subject.impl.member(MemberId(99999))
        rejoin = await subject.impl.create_invite(arr.admin)
        back = await subject.impl.redeem_invite(rejoin.code, 100002, "Anna")
        assert back.id == helper_id and back.removed_at is None  # the same row, reactivated


class HouseholdConformance:
    async def test_defaults_and_time_zone(self, subject: Subject[Household]) -> None:
        settings = await subject.impl.settings()
        assert settings.care_round_time.hour == 8 and settings.quiet_hours_start.hour == 22
        assert await subject.impl.time_zone() == LOCATION.time_zone
        status = await subject.impl.setup_status()
        assert (
            status.has_location
            and status.has_room
            and status.has_plant
            and status.member_count == 2
        )

    async def test_role_matrix(self, subject: Subject[Household]) -> None:
        arr = arr_of(subject)
        for name in ("helper", "stranger", "system"):
            actor = actors(arr)[name]
            await denied(
                subject.impl.update_settings(actor, SettingsUpdate(quiet_week_note_on=False))
            )
            await denied(subject.impl.set_location(actor, LOCATION))
            await denied(subject.impl.clear_location(actor))
        assert (await subject.impl.settings()).quiet_week_note_on

    async def test_update_settings_validates_the_result_as_a_whole(
        self, subject: Subject[Household]
    ) -> None:
        arr = arr_of(subject)
        before = await subject.impl.settings()
        changed = await subject.impl.update_settings(
            arr.admin, SettingsUpdate(quiet_week_note_on=False)
        )
        assert not changed.quiet_week_note_on and changed.revision == before.revision + 1
        assert len(await arr.events("settings_changed")) == 1

        cases: dict[str, SettingsUpdate] = {
            "care_round_in_quiet_hours": SettingsUpdate(care_round_time=time(23, 0)),
            "reminder_in_quiet_hours": SettingsUpdate(evening_reminder_time=time(22, 30)),
            "cutoff_in_quiet_hours": SettingsUpdate(routine_cutoff_time=time(23, 0)),
            "evaluation_not_before_care_round": SettingsUpdate(evaluation_time=time(9, 0)),
            "bad_weekday": SettingsUpdate(preferred_care_days=(0, 8)),
        }
        for code, update in cases.items():
            with pytest.raises(Refused) as err:
                await subject.impl.update_settings(arr.admin, update)
            assert err.value.code == code, code
        assert (await subject.impl.settings()).revision == changed.revision

    async def test_update_settings_and_set_location_refuse_bad_values_with_the_same_codes(
        self, subject: Subject[Household]
    ) -> None:
        """Household rules 2 and 3 (QA round 3): a typed code, never a raw TypeError, and nothing written."""
        arr = arr_of(subject)
        before = await subject.impl.settings()
        events = len(await arr.events("settings_changed"))
        settings_cases: list[tuple[SettingsUpdate, str, str]] = [
            (SettingsUpdate(care_round_time=None), "care_round_time", "required"),
            (SettingsUpdate(preferred_care_days=None), "preferred_care_days", "required"),
            (SettingsUpdate(art_on=None), "art_on", "required"),
            (SettingsUpdate(care_round_time=time(8, 0, 30)), "care_round_time", "not_a_clock_time"),
            (
                SettingsUpdate(evaluation_time=time(7, 0, tzinfo=UTC)),
                "evaluation_time",
                "not_a_clock_time",
            ),
            (
                SettingsUpdate.model_construct(spend_soft_threshold_usd=Decimal("NaN")),
                "spend_soft_threshold_usd",
                "not_a_number",
            ),
        ]
        for update, field, reason in settings_cases:
            with pytest.raises(ValidationFailed) as err:
                await subject.impl.update_settings(arr.admin, update)
            assert (err.value.field, err.value.reason) == (field, reason), (field, reason)
        assert await subject.impl.settings() == before
        assert len(await arr.events("settings_changed")) == events
        cleared = await subject.impl.update_settings(
            arr.admin, SettingsUpdate(spend_soft_threshold_usd=None)
        )  # None clears the threshold: the one field that accepts it
        assert cleared.spend_soft_threshold_usd is None
        kept = await subject.impl.location()
        location_cases = [
            (LOCATION.model_copy(update={"city": "  "}), "city", "empty"),
            (LOCATION.model_copy(update={"latitude": 91.0}), "latitude", "out_of_range"),
            (LOCATION.model_copy(update={"longitude": -180.5}), "longitude", "out_of_range"),
            (LOCATION.model_copy(update={"time_zone": "Mars/Base"}), "time_zone", "unknown"),
        ]
        for candidate, field, reason in location_cases:
            with pytest.raises(ValidationFailed) as err:
                await subject.impl.set_location(arr.admin, candidate)
            assert (err.value.field, err.value.reason) == (field, reason), field
        assert await subject.impl.location() == kept

    async def test_location_is_rounded_replaced_and_cleared(
        self, subject: Subject[Household]
    ) -> None:
        arr = arr_of(subject)
        stored = await subject.impl.set_location(
            arr.admin, LOCATION.model_copy(update={"latitude": 52.5234, "longitude": 13.4177})
        )
        assert (stored.latitude, stored.longitude) == (52.52, 13.42)
        await subject.impl.clear_location(arr.admin)
        assert await subject.impl.location() is None
        assert not (await subject.impl.setup_status()).has_location
        assert await subject.impl.time_zone() == "Europe/Berlin"  # the configured default


class InventoryConformance:
    async def _helper_plant(self, subject: Subject[Inventory]) -> PlantId:
        arr = arr_of(subject)
        plant = await subject.impl.create_plant(
            arr.helper, NewPlant(room_id=RoomId(arr.ids["bedroom"]), nickname="Pilea")
        )
        return plant.id

    async def test_role_matrix_for_rooms_and_plants(self, subject: Subject[Inventory]) -> None:
        arr = arr_of(subject)
        for name in ("helper", "stranger", "system"):
            await denied(
                subject.impl.quick_room(
                    actors(arr)[name],
                    "Study",
                    Compass8.s,
                    window=WindowSizePreset.medium,
                    obstruction=ObstructionPreset.open_sky,
                )
            )
        room = await subject.impl.quick_room(
            arr.admin,
            "Study",
            Compass8.s,
            window=WindowSizePreset.medium,
            obstruction=ObstructionPreset.open_sky,
        )
        assert room.name == "Study" and len(room.windows) == 1
        new = NewPlant(room_id=room.id, nickname="Fig")
        for name in ("stranger", "system"):
            await denied(subject.impl.create_plant(actors(arr)[name], new))
        assert (await subject.impl.create_plant(arr.admin, new)).added_by == arr.admin.member_id
        assert (await subject.impl.create_plant(arr.helper, new)).added_by == arr.helper.member_id

    async def test_a_helper_edits_only_a_plant_they_added_and_only_for_a_day(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        update = PlantFactsUpdate(nickname="Renamed")
        monstera = pid(arr, "monstera")
        assert not await subject.impl.can_edit_facts(arr.helper, monstera)
        await denied(subject.impl.update_facts(arr.helper, monstera, update))
        mine = await self._helper_plant(subject)
        assert await subject.impl.can_edit_facts(arr.helper, mine)
        assert (await subject.impl.update_facts(arr.helper, mine, update)).nickname == "Renamed"
        assert (await subject.impl.update_facts(arr.admin, monstera, update)).nickname == "Renamed"
        for name in ("stranger", "system"):
            await denied(subject.impl.update_facts(actors(arr)[name], mine, update))
        subject.clock.advance(DEFAULTS.adder_edit_window + MIN)
        assert not await subject.impl.can_edit_facts(arr.helper, mine)
        await denied(subject.impl.update_facts(arr.helper, mine, update))

    @pytest.mark.parametrize(
        ("diameter", "size"),
        [
            (9, PotSize.small),
            (12.4, PotSize.small),
            (12.5, PotSize.medium),  # a tie goes to the larger size
            (18, PotSize.medium),
            (18.5, PotSize.large),
            (26, PotSize.extra_large),
            (25.9, PotSize.large),
            (200, PotSize.extra_large),
        ],
    )
    async def test_a_typed_diameter_without_a_size_sets_the_nearest_size(
        self, subject: Subject[Inventory], diameter: float, size: PotSize
    ) -> None:
        arr = arr_of(subject)
        room = RoomId(arr.ids["bedroom"])
        created = await subject.impl.create_plant(
            arr.admin, NewPlant(room_id=room, pot_diameter_cm=diameter)
        )
        assert (created.pot_diameter_cm, created.pot_size) == (diameter, size)
        bare = await subject.impl.create_plant(arr.admin, NewPlant(room_id=room))
        updated = await subject.impl.update_facts(
            arr.admin, bare.id, PlantFactsUpdate(pot_diameter_cm=diameter)
        )
        assert (updated.pot_diameter_cm, updated.pot_size) == (diameter, size)

    async def test_a_given_size_is_kept_and_clearing_the_diameter_keeps_the_size(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        room = RoomId(arr.ids["bedroom"])
        both = NewPlant(room_id=room, pot_size=PotSize.small, pot_diameter_cm=30)
        created = await subject.impl.create_plant(arr.admin, both)
        assert (created.pot_size, created.pot_diameter_cm) == (PotSize.small, 30)
        given = PlantFactsUpdate(pot_size=PotSize.large, pot_diameter_cm=11)
        updated = await subject.impl.update_facts(arr.admin, created.id, given)
        assert (updated.pot_size, updated.pot_diameter_cm) == (PotSize.large, 11)
        cleared = await subject.impl.update_facts(
            arr.admin, created.id, PlantFactsUpdate(pot_diameter_cm=None)
        )
        assert (cleared.pot_size, cleared.pot_diameter_cm) == (PotSize.large, None)

    async def test_pot_and_plant_heights_are_stored_defaulted_and_cleared(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        assert arr.helper.member_id is not None
        room = RoomId(arr.ids["bedroom"])
        plant = await subject.impl.create_plant(
            arr.helper, NewPlant(room_id=room, pot_diameter_cm=18, pot_height_cm=16)
        )
        assert (plant.pot_diameter_cm, plant.pot_height_cm, plant.plant_height_cm) == (18, 16, None)
        defaults = await subject.impl.last_plant_defaults(arr.helper.member_id)
        assert defaults is not None
        assert (defaults.pot_diameter_cm, defaults.pot_height_cm) == (18, 16)
        tall = await subject.impl.update_facts(
            arr.helper, plant.id, PlantFactsUpdate(plant_height_cm=85.5)
        )
        assert (tall.plant_height_cm, tall.pot_height_cm) == (85.5, 16)
        cleared = await subject.impl.update_facts(
            arr.helper, plant.id, PlantFactsUpdate(pot_height_cm=None, plant_height_cm=None)
        )
        assert (cleared.pot_height_cm, cleared.plant_height_cm) == (None, None)
        assert cleared.pot_diameter_cm == 18  # not named: untouched
        fresh = await subject.impl.create_plant(arr.helper, NewPlant(room_id=room))
        assert (fresh.pot_diameter_cm, fresh.pot_height_cm, fresh.plant_height_cm) == (None,) * 3

    @pytest.mark.parametrize(
        ("field", "bad"),
        [
            (f, b)
            for f in ("pot_diameter_cm", "pot_height_cm", "plant_height_cm")
            for b in (0, -1, math.nan, math.inf, -math.inf)
        ]
        + [("pot_diameter_cm", 200.5), ("pot_height_cm", 200.5), ("plant_height_cm", 1000.5)],
    )
    async def test_sizes_out_of_range_are_refused(
        self, subject: Subject[Inventory], field: str, bad: float
    ) -> None:
        arr = arr_of(subject)
        room = RoomId(arr.ids["bedroom"])
        if field != "plant_height_cm":  # a new plant has no height of its own to give
            with pytest.raises(ValidationFailed) as made:
                await subject.impl.create_plant(arr.admin, NewPlant(room_id=room, **{field: bad}))
            assert (made.value.field, made.value.reason) == (field, "out_of_range")
        plant = await subject.impl.create_plant(arr.admin, NewPlant(room_id=room))
        with pytest.raises(ValidationFailed) as edited:
            await subject.impl.update_facts(arr.admin, plant.id, PlantFactsUpdate(**{field: bad}))
        assert (edited.value.field, edited.value.reason) == (field, "out_of_range")
        after = await subject.impl.plant(plant.id)
        assert getattr(after, field) is None and after.pot_size is PotSize.unknown

    async def test_the_largest_sizes_are_accepted(self, subject: Subject[Inventory]) -> None:
        arr = arr_of(subject)
        room = RoomId(arr.ids["bedroom"])
        full = NewPlant(room_id=room, pot_diameter_cm=200, pot_height_cm=200)
        plant = await subject.impl.create_plant(arr.admin, full)
        tall = await subject.impl.update_facts(
            arr.admin, plant.id, PlantFactsUpdate(plant_height_cm=1000)
        )
        assert (tall.pot_diameter_cm, tall.pot_height_cm, tall.plant_height_cm) == (200, 200, 1000)

    async def test_pot_height_answers_the_pot_fact_and_plant_height_answers_none(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        plant = await subject.impl.create_plant(
            arr.admin, NewPlant(room_id=RoomId(arr.ids["bedroom"]))
        )
        await subject.impl.update_facts(arr.admin, plant.id, PlantFactsUpdate(plant_height_cm=60))
        assert await subject.impl.fact_states(plant.id) == {}
        await subject.impl.update_facts(arr.admin, plant.id, PlantFactsUpdate(pot_height_cm=12))
        assert (await subject.impl.fact_states(plant.id))[LazyFact.pot] is FactState.answered

    @pytest.mark.parametrize(
        ("given", "answered"),
        [
            ({}, set()),
            ({"medium": GrowingMedium.bark}, {LazyFact.medium}),
            ({"pot_size": PotSize.small}, {LazyFact.pot}),
            ({"pot_diameter_cm": 18}, {LazyFact.pot}),
            ({"pot_height_cm": 12}, {LazyFact.pot}),
            ({"pot_material": PotMaterial.terracotta}, {LazyFact.pot}),
            ({"drainage": Drainage.yes}, {LazyFact.pot}),
            ({"new_to_home_on": date(2026, 12, 1)}, {LazyFact.new_to_home}),
            (
                {"medium": GrowingMedium.soil, "pot_diameter_cm": 18, "drainage": Drainage.no},
                {LazyFact.medium, LazyFact.pot},
            ),
            ({"pot_size": PotSize.unknown, "medium": GrowingMedium.unknown}, set()),
        ],
    )
    async def test_create_plant_marks_the_facts_it_is_given_answered(
        self, subject: Subject[Inventory], given: dict[str, Any], answered: set[LazyFact]
    ) -> None:
        arr = arr_of(subject)
        plant = await subject.impl.create_plant(
            arr.helper, NewPlant(room_id=RoomId(arr.ids["bedroom"]), **given)
        )
        states = await subject.impl.fact_states(plant.id)
        assert states == dict.fromkeys(answered, FactState.answered)
        assert await subject.impl.next_missing_fact(plant.id) is LazyFact.spot  # never given

    async def test_set_species_allows_the_system_actor(self, subject: Subject[Inventory]) -> None:
        arr = arr_of(subject)
        monstera = pid(arr, "monstera")
        updated = await subject.impl.set_species(SYSTEM, monstera, None, "Unnamed", 0.4)
        assert updated.species_name == "Unnamed"
        await denied(subject.impl.set_species(STRANGER, monstera, None, "x", None))
        await denied(subject.impl.set_species(arr.helper, monstera, None, "x", None))

    async def test_archive_cancels_open_occurrences_as_the_system(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "aloe")
        occ = await occurrence(arr, subject, "aloe", key="archive-1")
        for name in ("helper", "stranger", "system"):
            await denied(subject.impl.archive(actors(arr)[name], plant))
        archived = await subject.impl.archive(arr.admin, plant)
        assert archived.archived_at == subject.clock.now()
        assert plant not in [p.id for p in await subject.impl.plants()]
        assert plant in [p.id for p in await subject.impl.plants(include_archived=True)]
        cancelled = await arr.bundle.tasks.get(occ)
        assert cancelled.state is TaskState.cancelled and cancelled.cancel_reason == "archived"
        assert cancelled.cancelled_by is None
        restored = await subject.impl.restore(arr.admin, plant)
        assert restored.archived_at is None
        assert (await arr.bundle.tasks.get(occ)).state is TaskState.cancelled  # nothing reopens
        await denied(subject.impl.restore(arr.helper, plant))

    async def test_purge_is_admin_only(self, subject: Subject[Inventory]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "rosemary")
        for name in ("helper", "stranger", "system"):
            await denied(subject.impl.purge(actors(arr)[name], plant))
        await subject.impl.purge(arr.admin, plant)
        with pytest.raises(NotFound):
            await subject.impl.plant(plant)
        with pytest.raises(NotFound):
            await subject.impl.purge(arr.admin, plant)

    async def test_lazy_facts(self, subject: Subject[Inventory]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "pelargonium")
        first = await subject.impl.next_missing_fact(plant)
        assert first is LazyFact.spot
        for name in ("helper", "stranger", "system"):
            await denied(
                subject.impl.set_fact_state(
                    actors(arr)[name], plant, LazyFact.spot, FactState.unknown
                )
            )
        before = await subject.impl.missing_fact_count()
        await subject.impl.set_fact_state(arr.admin, plant, LazyFact.spot, FactState.unknown)
        assert (await subject.impl.fact_states(plant))[LazyFact.spot] is FactState.unknown
        assert await subject.impl.next_missing_fact(plant) is LazyFact.height
        assert before >= 1

    async def test_care_state_revision_rises_once_per_care_change_and_never_for_the_rest(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        day = today(subject)

        async def revision() -> int:
            return (await subject.impl.plant(plant)).care_state_revision

        start = await revision()
        await arr.bundle.care.log_care(arr.admin, plant, CareInput(kind=CareKind.water))
        assert await revision() == start + 1
        reading = await arr.bundle.care.record_reading(
            arr.admin,
            plant,
            ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.moist),
        )
        assert await revision() == start + 2
        await arr.bundle.care.undo(arr.admin, UndoTarget(kind="reading", id=reading.reading.id))
        assert await revision() == start + 3
        chore = await occurrence(
            arr,
            subject,
            "monstera",
            TaskKind.rotate,
            key="rev-r",
            origin=TaskOrigin.recurrence,
            earliest=-7,
            latest=7,
        )
        assert await revision() == start + 3  # creating an occurrence changes nothing
        done = await arr.bundle.tasks.complete(
            arr.helper, chore, 0, CompletionInput(response=TaskResponse.done), operation_id=op(1)
        )
        assert isinstance(done, Completed)
        assert await revision() == start + 4
        water = await occurrence(arr, subject, "monstera", key="rev-w1")
        claimed = await occurrence(arr, subject, "monstera", key="rev-w2")
        assert await revision() == start + 4
        await arr.bundle.tasks.snooze(arr.helper, water, day + 2 * DAYS)
        assert await revision() == start + 4
        await arr.bundle.tasks.claim(arr.helper, claimed)
        assert await revision() == start + 4
        subject.clock.advance(3 * HOUR)
        assert await arr.bundle.tasks.expire_claims(subject.clock.now()) == (claimed,)
        assert await revision() == start + 4

    async def test_place_without_a_preset_keeps_height_preset_and_source(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        inv = subject.impl
        bedroom, living = RoomId(arr.ids["bedroom"]), RoomId(arr.ids["living_room"])
        plant = await self._helper_plant(subject)
        first = await inv.placement_at(plant, subject.clock.now())
        assert first is not None and first.height_source is HeightSource.default
        subject.clock.advance(MIN)
        moved = await inv.place(
            arr.admin, plant, PlacementInput(room_id=living, x_m=None, y_m=None)
        )
        assert moved.room_id == living
        assert (moved.canopy_height_m, moved.height_preset, moved.height_source) == (
            first.canopy_height_m,
            first.height_preset,
            HeightSource.default,
        )
        subject.clock.advance(MIN)
        shelf = await inv.place(
            arr.admin,
            plant,
            PlacementInput(room_id=bedroom, x_m=None, y_m=None, height_preset=HeightPreset.shelf),
        )
        assert shelf.height_source is HeightSource.preset
        subject.clock.advance(MIN)
        kept = await inv.place(arr.admin, plant, PlacementInput(room_id=living, x_m=None, y_m=None))
        assert (kept.canopy_height_m, kept.height_preset, kept.height_source) == (
            shelf.canopy_height_m,
            HeightPreset.shelf,
            HeightSource.preset,
        )

    async def test_a_kept_height_is_validated_in_the_new_room(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        inv = subject.impl
        plant = await self._helper_plant(subject)
        current = await inv.placement_at(plant, subject.clock.now())
        assert current is not None
        low = await inv.create_room(arr.admin, room_geometry("Cellar", height_m=0.5, windows=()))
        subject.clock.advance(MIN)
        with pytest.raises(ValidationFailed) as given:
            await inv.place(
                arr.admin,
                plant,
                PlacementInput(
                    room_id=low.id,
                    x_m=1.0,
                    y_m=1.0,
                    height_preset=HeightPreset.exact,
                    canopy_height_m=current.canopy_height_m,
                ),
            )
        with pytest.raises(ValidationFailed) as kept:
            await inv.place(arr.admin, plant, PlacementInput(room_id=low.id, x_m=1.0, y_m=1.0))
        assert (kept.value.field, kept.value.reason) == (given.value.field, given.value.reason)
        assert kept.value.reason == "exceeds_ceiling"
        assert (await inv.placement_at(plant, subject.clock.now())) == current

    async def test_a_canopy_above_the_room_and_bad_placement_input_are_refused(
        self, subject: Subject[Inventory]
    ) -> None:
        """Rule 5 (QA round 3): set_height, place and set_spot validate like the real service, so a 9 m canopy in a 2.5 m room never lands."""
        arr = arr_of(subject)
        inv = subject.impl
        plant = await self._helper_plant(subject)
        low = await inv.create_room(arr.admin, room_geometry("Low", height_m=2.5, windows=()))
        subject.clock.advance(MIN)
        await inv.place(
            arr.admin,
            plant,
            PlacementInput(room_id=low.id, x_m=1.0, y_m=1.0, canopy_width_m=0.4),
        )
        now = subject.clock.now
        before = await inv.placement_at(plant, now())
        assert before is not None

        async def refused(call: Any, field: str, reason: str) -> None:
            with pytest.raises(ValidationFailed) as caught:
                await call
            assert (caught.value.field, caught.value.reason) == (field, reason)
            assert await inv.placement_at(plant, now()) == before

        await refused(
            inv.set_height(arr.admin, plant, HeightPreset.exact, 9.0),
            "canopy_height_m",
            "exceeds_ceiling",
        )
        await refused(
            inv.place(
                arr.admin,
                plant,
                PlacementInput(
                    room_id=low.id,
                    x_m=1.0,
                    y_m=1.0,
                    height_preset=HeightPreset.exact,
                    canopy_height_m=9.0,
                ),
            ),
            "canopy_height_m",
            "exceeds_ceiling",
        )
        await refused(
            inv.place(arr.admin, plant, PlacementInput(room_id=low.id, x_m=1.0, y_m=None)),
            "y_m",
            "incomplete",
        )
        await refused(
            inv.place(arr.admin, plant, PlacementInput(room_id=low.id, x_m=None, y_m=1.0)),
            "x_m",
            "incomplete",
        )
        await refused(
            inv.place(arr.admin, plant, PlacementInput(room_id=low.id, x_m=1.0, y_m=9.0)),
            "y_m",
            "outside_floor",
        )
        for bad in (0.0, -1.0, math.nan, math.inf):
            await refused(
                inv.set_height(arr.admin, plant, HeightPreset.table, canopy_width_m=bad),
                "canopy_width_m",
                "out_of_range",
            )
            await refused(
                inv.place(
                    arr.admin,
                    plant,
                    PlacementInput(room_id=low.id, x_m=1.0, y_m=1.0, canopy_width_m=bad),
                ),
                "canopy_width_m",
                "out_of_range",
            )
        await refused(
            inv.place(
                arr.admin,
                plant,
                PlacementInput(room_id=low.id, x_m=1.0, y_m=1.0, effective_from=now() + 10 * MIN),
            ),
            "effective_from",
            "future",
        )
        # the width belongs to the plant: a place without one keeps it
        subject.clock.advance(MIN)
        moved = await inv.place(arr.admin, plant, PlacementInput(room_id=low.id, x_m=2.0, y_m=1.0))
        assert moved.canopy_width_m == 0.4

    async def test_canopy_height_follows_the_plant_height_on_a_stand(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        inv = subject.impl
        hall = await inv.create_room(arr.admin, room_geometry("Hall", windows=()))  # height 2.6 m
        plant = (await inv.create_plant(arr.admin, NewPlant(room_id=hall.id, nickname="Ficus"))).id

        async def current() -> Placement:
            found = await inv.placement_at(plant, subject.clock.now())
            assert found is not None
            return found

        async def placed() -> int:
            return len(await arr.events("placement_changed"))

        subject.clock.advance(MIN)
        await inv.update_facts(
            arr.admin, plant, PlantFactsUpdate(pot_diameter_cm=18, pot_height_cm=16)
        )
        before = await placed()
        default = await current()
        assert default.height_source is HeightSource.default
        # the unentered default is left alone, whatever the plant's height
        await inv.update_facts(arr.admin, plant, PlantFactsUpdate(plant_height_cm=60))
        assert await placed() == before and await current() == default
        subject.clock.advance(MIN)
        table = await inv.set_height(arr.admin, plant, HeightPreset.table)
        assert table.canopy_height_m == pytest.approx(1.21)  # 0.75 + 0.16 + 0.60 / 2
        assert table.height_source is HeightSource.preset
        # a change that moves the height appends one placement and one event
        subject.clock.advance(MIN)
        before = await placed()
        await inv.update_facts(arr.admin, plant, PlantFactsUpdate(plant_height_cm=80))
        grown = await current()
        assert grown.id != table.id and grown.canopy_height_m == pytest.approx(1.31)
        assert (grown.room_id, grown.x_m, grown.y_m, grown.canopy_width_m) == (
            table.room_id,
            table.x_m,
            table.y_m,
            table.canopy_width_m,
        )
        assert (grown.height_preset, grown.height_source) == (
            HeightPreset.table,
            HeightSource.preset,
        )
        assert await placed() == before + 1
        # a result that does not change the height appends nothing
        subject.clock.advance(MIN)
        await inv.update_facts(arr.admin, plant, PlantFactsUpdate(pot_size=PotSize.medium))
        await inv.update_facts(arr.admin, plant, PlantFactsUpdate(plant_height_cm=80))
        assert await placed() == before + 1 and (await current()).id == grown.id
        # pot height wins over the diameter, the diameter over the size, the size over 15 cm
        await inv.update_facts(arr.admin, plant, PlantFactsUpdate(pot_height_cm=None))
        assert (await current()).canopy_height_m == pytest.approx(0.75 + 0.18 + 0.40)
        await inv.update_facts(
            arr.admin, plant, PlantFactsUpdate(pot_diameter_cm=None, pot_size=PotSize.large)
        )
        assert (await current()).canopy_height_m == pytest.approx(0.75 + 0.22 + 0.40)  # large pot
        await inv.update_facts(arr.admin, plant, PlantFactsUpdate(pot_size=PotSize.unknown))
        assert (await current()).canopy_height_m == pytest.approx(0.75 + 0.15 + 0.40)
        # every stand preset; the sill with no window in the room is 0.9 m
        for preset, surface in (
            (HeightPreset.floor, 0.0),
            (HeightPreset.sill, 0.9),
            (HeightPreset.shelf, 1.0),
        ):
            subject.clock.advance(MIN)
            placed_at = await inv.set_height(arr.admin, plant, preset)
            assert placed_at.canopy_height_m == pytest.approx(surface + 0.15 + 0.40)
        # exact keeps what was entered; the cap is the room height
        subject.clock.advance(MIN)
        exact = await inv.set_height(arr.admin, plant, HeightPreset.exact, 1.7)
        await inv.update_facts(arr.admin, plant, PlantFactsUpdate(plant_height_cm=90))
        assert (await current()).id == exact.id and exact.canopy_height_m == 1.7
        subject.clock.advance(MIN)
        await inv.update_facts(arr.admin, plant, PlantFactsUpdate(plant_height_cm=500))
        tall = await inv.set_height(arr.admin, plant, HeightPreset.shelf)
        assert tall.canopy_height_m == hall.height_m
        # a move with no preset re-derives the height in the new room
        low = await inv.create_room(arr.admin, room_geometry("Loft", height_m=1.5, windows=()))
        subject.clock.advance(MIN)
        moved = await inv.place(
            arr.admin, plant, PlacementInput(room_id=low.id, x_m=None, y_m=None)
        )
        assert (moved.height_preset, moved.canopy_height_m) == (HeightPreset.shelf, 1.5)

    async def test_clearing_the_plant_height_recomputes_the_canopy(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        inv = subject.impl
        hall = await inv.create_room(arr.admin, room_geometry("Hall", windows=()))
        plant = (await inv.create_plant(arr.admin, NewPlant(room_id=hall.id, nickname="Ficus"))).id
        other = (await inv.create_plant(arr.admin, NewPlant(room_id=hall.id, nickname="Bare"))).id
        subject.clock.advance(MIN)
        bare = await inv.set_height(arr.admin, other, HeightPreset.table)  # no plant height
        await inv.update_facts(arr.admin, plant, PlantFactsUpdate(plant_height_cm=60))
        subject.clock.advance(MIN)
        tall = await inv.set_height(arr.admin, plant, HeightPreset.table)
        assert tall.canopy_height_m > bare.canopy_height_m
        subject.clock.advance(MIN)
        before = len(await arr.events("placement_changed"))
        await inv.update_facts(arr.admin, plant, PlantFactsUpdate(plant_height_cm=None))
        found = await inv.placement_at(plant, subject.clock.now())
        assert found is not None and found.id != tall.id
        assert found.canopy_height_m == bare.canopy_height_m
        assert (found.height_preset, found.height_source) == (
            HeightPreset.table,
            HeightSource.preset,
        )
        assert len(await arr.events("placement_changed")) == before + 1
        # clearing it again changes nothing
        await inv.update_facts(arr.admin, plant, PlantFactsUpdate(plant_height_cm=None))
        assert len(await arr.events("placement_changed")) == before + 1
        # the sill preset without a window is 0.9 m plus 0.2 m
        await inv.update_facts(arr.admin, plant, PlantFactsUpdate(plant_height_cm=40))
        subject.clock.advance(MIN)
        await inv.set_height(arr.admin, plant, HeightPreset.sill)
        subject.clock.advance(MIN)
        await inv.update_facts(arr.admin, plant, PlantFactsUpdate(plant_height_cm=None))
        found = await inv.placement_at(plant, subject.clock.now())
        assert found is not None and found.canopy_height_m == pytest.approx(1.1)

    async def test_an_explicit_pot_size_clears_a_typed_diameter_of_another_size(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        inv = subject.impl
        living = RoomId(arr.ids["living_room"])
        plant = (
            await inv.create_plant(
                arr.admin,
                NewPlant(room_id=living, nickname="Pot", pot_diameter_cm=18, pot_height_cm=17),
            )
        ).id
        same = await inv.update_facts(arr.admin, plant, PlantFactsUpdate(pot_size=PotSize.medium))
        assert (same.pot_diameter_cm, same.pot_height_cm) == (18, 17)  # same size: kept
        both = await inv.update_facts(
            arr.admin, plant, PlantFactsUpdate(pot_size=PotSize.small, pot_diameter_cm=40)
        )
        assert (both.pot_size, both.pot_diameter_cm, both.pot_height_cm) == (
            PotSize.small,
            40,
            17,
        )
        subject.clock.advance(MIN)
        word = await inv.update_facts(arr.admin, plant, PlantFactsUpdate(pot_size=PotSize.small))
        assert (word.pot_size, word.pot_diameter_cm, word.pot_height_cm) == (
            PotSize.small,
            None,
            None,
        )
        event = (await arr.events("plant_facts_changed"))[-1]
        assert event.fields == ("pot_diameter_cm", "pot_height_cm")  # the size was already small

    async def test_update_facts_names_only_what_changed_and_a_no_op_writes_no_event(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        inv = subject.impl
        plant = pid(arr, "aloe")
        current = await inv.plant(plant)
        before = len(await arr.events("plant_facts_changed"))
        await inv.update_facts(
            arr.admin, plant, PlantFactsUpdate(nickname=current.nickname, pot_diameter_cm=21)
        )
        events = await arr.events("plant_facts_changed")
        assert len(events) == before + 1 and events[-1].fields == ("pot_diameter_cm", "pot_size")
        await inv.update_facts(
            arr.admin, plant, PlantFactsUpdate(nickname=current.nickname, pot_diameter_cm=21)
        )
        assert len(await arr.events("plant_facts_changed")) == before + 1

    async def test_set_fact_state_never_downgrades_an_answered_fact(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        inv = subject.impl
        plant = pid(arr, "pelargonium")
        await inv.set_height(arr.admin, plant, HeightPreset.table)
        assert (await inv.fact_states(plant))[LazyFact.height] is FactState.answered
        before = len(await arr.events("fact_state_changed"))
        for state in (FactState.skipped, FactState.unknown):
            await inv.set_fact_state(arr.admin, plant, LazyFact.height, state)
            assert (await inv.fact_states(plant))[LazyFact.height] is FactState.answered
        assert len(await arr.events("fact_state_changed")) == before
        # the other way is still open: a skipped fact can be answered
        await inv.set_fact_state(arr.admin, plant, LazyFact.spot, FactState.skipped)
        await inv.set_fact_state(arr.admin, plant, LazyFact.spot, FactState.answered)
        assert (await inv.fact_states(plant))[LazyFact.spot] is FactState.answered

    async def test_placements_since_keeps_the_current_one_and_later_ones(
        self, subject: Subject[Inventory]
    ) -> None:
        arr = arr_of(subject)
        inv = subject.impl
        living = RoomId(arr.ids["living_room"])
        plant = await self._helper_plant(subject)
        first = await inv.placement_at(plant, subject.clock.now())
        assert first is not None
        subject.clock.advance(HOUR)
        second = await inv.place(
            arr.admin, plant, PlacementInput(room_id=living, x_m=None, y_m=None)
        )
        subject.clock.advance(HOUR)
        third = await inv.place(
            arr.admin, plant, PlacementInput(room_id=first.room_id, x_m=None, y_m=None)
        )

        async def ids(since: Any) -> set[int]:
            return {p.id for p in await inv.placements(plant, since=since)}

        assert await ids(None) == {first.id, second.id, third.id}
        assert await ids(first.effective_from) == {first.id, second.id, third.id}
        assert await ids(second.effective_from + 30 * MIN) == {second.id, third.id}
        assert await ids(third.effective_from + MIN) == {third.id}

    async def test_plant_order_and_lookup(self, subject: Subject[Inventory]) -> None:
        arr = arr_of(subject)
        living = await subject.impl.plants(room_id=RoomId(arr.ids["living_room"]))
        assert [p.id for p in living] == [
            p.id for p in await subject.impl.plants_in_room(RoomId(arr.ids["living_room"]))
        ]
        assert [p.nickname for p in living] == sorted(p.nickname for p in living)
        with pytest.raises(NotFound):
            await subject.impl.plant(PlantId(99999))
        with pytest.raises(NotFound):
            await subject.impl.room(RoomId(99999))


class PhotosConformance:
    async def test_add_strips_dedupes_and_repeats_by_operation(
        self, subject: Subject[Photos]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        for name in ("stranger", "system"):
            await denied(
                subject.impl.add(
                    actors(arr)[name], plant, png(), source=PhotoSource.timeline, operation_id=op(1)
                )
            )
        first = await subject.impl.add(
            arr.helper, plant, png(), source=PhotoSource.timeline, operation_id=op(1)
        )
        again = await subject.impl.add(
            arr.helper, plant, png(), source=PhotoSource.timeline, operation_id=op(1)
        )
        assert again == first
        other = await subject.impl.add(
            arr.helper, plant, png(), source=PhotoSource.timeline, operation_id=op(2)
        )
        assert other.id != first.id and other.blob_hash == first.blob_hash  # same bytes, one blob
        assert first.uploader_id == arr.helper.member_id
        with pytest.raises(ValidationFailed) as err:
            await subject.impl.add(
                arr.admin, plant, b"not an image", source=PhotoSource.chat, operation_id=op(3)
            )
        assert (err.value.field, err.value.reason) == ("data", "not_an_image")
        assert [a.id for a in await subject.impl.attachments(plant)] == [other.id, first.id]
        stored = await subject.impl.stored(first.id, PhotoSize.original)
        assert stored.media_type == "image/png" and (stored.width, stored.height) == (64, 48)
        assert (await subject.impl.verify_store()).missing == ()

    async def test_link_rules(self, subject: Subject[Photos]) -> None:
        arr = arr_of(subject)
        plant, other_plant = pid(arr, "monstera"), pid(arr, "aloe")
        intake = await subject.impl.add(
            arr.helper, None, png(), source=PhotoSource.identification, operation_id=op(1)
        )
        assert intake.plant_id is None
        await denied(subject.impl.link(STRANGER, (intake.id,), plant))
        await denied(subject.impl.link(SYSTEM, (intake.id,), plant))
        linked = await subject.impl.link(arr.helper, (intake.id,), plant)
        assert linked[0].plant_id == plant
        assert await subject.impl.link(arr.helper, (intake.id,), plant) == linked  # unchanged
        with pytest.raises(Conflict) as err:
            await subject.impl.link(arr.admin, (intake.id,), other_plant)
        assert err.value.reason == "linked"
        theirs = await subject.impl.add(
            arr.admin, None, png(), source=PhotoSource.identification, operation_id=op(2)
        )
        await denied(subject.impl.link(arr.helper, (theirs.id,), plant))  # not the uploader
        assert (await subject.impl.link(arr.admin, (theirs.id,), plant))[0].plant_id == plant

    async def test_view_type_is_system_only(self, subject: Subject[Photos]) -> None:
        arr = arr_of(subject)
        photo = await subject.impl.add(
            arr.admin, pid(arr, "monstera"), png(), source=PhotoSource.diagnosis, operation_id=op(1)
        )
        for name in ("admin", "helper", "stranger"):
            await denied(subject.impl.set_view_type(actors(arr)[name], photo.id, ViewType.close_up))
        assert (
            await subject.impl.set_view_type(SYSTEM, photo.id, ViewType.close_up)
        ).view_type is ViewType.close_up

    async def test_delete_rules(self, subject: Subject[Photos]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        mine = await subject.impl.add(
            arr.helper, plant, png(), source=PhotoSource.timeline, operation_id=op(1)
        )
        theirs = await subject.impl.add(
            arr.admin, plant, png(), source=PhotoSource.timeline, operation_id=op(2)
        )
        assert await subject.impl.can_delete(arr.helper, mine.id)
        assert not await subject.impl.can_delete(arr.helper, theirs.id)
        await denied(subject.impl.delete(arr.helper, theirs.id))
        for actor in (STRANGER, SYSTEM):
            await denied(subject.impl.delete(actor, mine.id))
        subject.clock.advance(DEFAULTS.photo_delete_window + MIN)
        assert not await subject.impl.can_delete(arr.helper, mine.id)
        await denied(subject.impl.delete(arr.helper, mine.id))
        await subject.impl.delete(arr.admin, mine.id)  # the admin at any age
        with pytest.raises(NotFound):
            await subject.impl.attachment(mine.id)
        assert (
            await subject.impl.stored(theirs.id, PhotoSize.original)
        ).data  # the shared blob survives


class MessageMapConformance:
    async def test_record_lookup_and_overwrite(self, subject: Subject[MessageMap]) -> None:
        arr = arr_of(subject)
        assert await subject.impl.lookup(1, 1) is None
        await subject.impl.record(1, 1, pid(arr, "monstera"))
        assert await subject.impl.lookup(1, 1) == pid(arr, "monstera")
        await subject.impl.record(1, 1, pid(arr, "aloe"))
        assert await subject.impl.lookup(1, 1) == pid(arr, "aloe")
        assert await subject.impl.lookup(1, 2) is None
        assert await subject.impl.lookup(2, 1) is None


class CareConformance:
    async def _water(
        self, subject: Subject[Care], plant: str, actor: Actor | None = None, **kw: Any
    ) -> Any:
        arr = arr_of(subject)
        return await subject.impl.log_care(
            actor or arr.admin, pid(arr, plant), CareInput(kind=CareKind.water, **kw)
        )

    async def test_role_matrix(self, subject: Subject[Care]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        moist = ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.moist)
        for name in ("stranger", "system"):
            actor = actors(arr)[name]
            await denied(subject.impl.log_care(actor, plant, CareInput(kind=CareKind.water)))
            await denied(subject.impl.log_intake_watering(actor, plant, LastWateringBand.few_days))
            await denied(subject.impl.record_reading(actor, plant, moist))
        for name in ("admin", "helper"):
            actor = actors(arr)[name]
            await subject.impl.log_care(actor, plant, CareInput(kind=CareKind.rotate))
            await subject.impl.record_reading(actor, plant, moist)
        for name in ("admin", "helper", "stranger"):
            await denied(
                subject.impl.record_environment_event(
                    actors(arr)[name],
                    plant,
                    EnvironmentKind.rain,
                    amount_mm=1.0,
                    period_start=subject.clock.now() - HOUR,
                    period_end=subject.clock.now(),
                    dedupe_key=f"rain-{name}",
                )
            )
        logged = await subject.impl.entries(plant)
        assert {e.member_id for e in logged} == {arr.admin.member_id, arr.helper.member_id}

    async def test_a_logged_watering_starts_a_cycle_with_both_times(
        self, subject: Subject[Care]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        earlier = subject.clock.now() - 3 * HOUR
        result = await self._water(
            subject, "monstera", arr.helper, happened_at=earlier, amount_ml=200
        )
        entry = result.entry
        assert entry.origin is CareOrigin.app and not entry.approximate and entry.amount_ml == 200
        assert entry.happened_at == earlier and entry.recorded_at == subject.clock.now()
        assert entry.member_id == arr.helper.member_id and entry.recorded_by == arr.helper.member_id
        assert (await subject.impl.care_cycle(plant)).started_by == entry
        assert await subject.impl.last_watering(plant) == entry
        assert len(await arr.events("care_logged")) == 1

    async def test_who_acted_can_differ_from_who_recorded(self, subject: Subject[Care]) -> None:
        arr = arr_of(subject)
        result = await self._water(subject, "monstera", arr.admin, member_id=arr.helper.member_id)
        assert result.entry.member_id == arr.helper.member_id
        assert result.entry.recorded_by == arr.admin.member_id

    async def test_an_approximate_watering_starts_no_cycle(self, subject: Subject[Care]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        await self._water(subject, "monstera", approximate=True)
        assert (await subject.impl.care_cycle(plant)).started_by is None
        assert await subject.impl.last_watering(plant) is None
        assert len(await subject.impl.entries(plant)) == 1

    async def test_an_intake_watering_is_approximate_and_starts_no_cycle(
        self, subject: Subject[Care]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        entry = await subject.impl.log_intake_watering(arr.helper, plant, LastWateringBand.few_days)
        assert entry is not None and entry.approximate and entry.origin is CareOrigin.intake
        assert entry.kind is CareKind.water and entry.happened_at == subject.clock.now() - 3 * DAYS
        assert (await subject.impl.care_cycle(plant)).started_by is None
        assert await subject.impl.last_watering(plant) is None
        assert await subject.impl.last_watering(plant, include_intake=True) == entry
        assert (await subject.impl.cycles(plant)) == ()
        assert len(await arr.events("care_logged")) == 1

    async def test_intake_band_midpoints(self, subject: Subject[Care]) -> None:
        arr = arr_of(subject)
        for plant, band, days in (
            ("monstera", LastWateringBand.today, 0),
            ("aloe", LastWateringBand.about_week, 7),
            ("fern", LastWateringBand.longer, 14),
        ):
            entry = await subject.impl.log_intake_watering(arr.admin, pid(arr, plant), band)
            assert entry is not None and entry.happened_at == subject.clock.now() - days * DAYS

    async def test_an_unknown_last_watering_stores_nothing(self, subject: Subject[Care]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        assert (
            await subject.impl.log_intake_watering(arr.admin, plant, LastWateringBand.unknown)
            is None
        )
        assert await subject.impl.entries(plant) == ()
        assert await arr.events("care_logged") == []

    async def test_with_no_cycle_the_current_reading_is_the_latest_non_voided(
        self, subject: Subject[Care]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        now = subject.clock.now()
        first = await subject.impl.record_reading(
            arr.admin,
            plant,
            ReadingInput(
                check_kind=CheckKind.finger_depth,
                level=ReadingLevel.moist,
                happened_at=now - 2 * HOUR,
            ),
        )
        second = await subject.impl.record_reading(
            arr.admin,
            plant,
            ReadingInput(
                check_kind=CheckKind.finger_depth, level=ReadingLevel.moist, happened_at=now - HOUR
            ),
        )
        cycle = await subject.impl.care_cycle(plant)
        assert cycle.started_by is None
        assert cycle.current_reading == second.reading
        assert [r.id for r in cycle.readings] == [first.reading.id, second.reading.id]
        await subject.impl.undo(arr.admin, UndoTarget(kind="reading", id=second.reading.id))
        assert (await subject.impl.care_cycle(plant)).current_reading == first.reading

    async def test_a_reading_belongs_to_the_cycle_only_if_it_happened_and_was_recorded_after_the_watering(
        self, subject: Subject[Care]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        now = subject.clock.now()
        early = await subject.impl.record_reading(
            arr.admin,
            plant,
            ReadingInput(
                check_kind=CheckKind.finger_depth, level=ReadingLevel.dry, happened_at=now - HOUR
            ),
        )
        subject.clock.advance(HOUR)
        await self._water(
            subject, "monstera", happened_at=now - 2 * HOUR
        )  # logged late, dated before the reading
        assert (await subject.impl.care_cycle(plant)).readings == ()
        subject.clock.advance(HOUR)
        late = await subject.impl.record_reading(
            arr.admin,
            plant,
            ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.moist),
        )
        cycle = await subject.impl.care_cycle(plant)
        assert [r.id for r in cycle.readings] == [late.reading.id]
        assert early.reading.id not in [r.id for r in cycle.readings]

    async def test_a_ready_reading_on_a_critical_plant_opens_one_must_do_watering_for_today(
        self, subject: Subject[Care]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "calathea")  # critical, moisture loving: the top 2 cm
        recorded = await subject.impl.record_reading(
            arr.helper, plant, ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.dry)
        )
        assert recorded.reading.meaning is ReadingMeaning.ready and recorded.reading.ready
        assert recorded.opened_watering_id is not None
        opened = await arr.bundle.tasks.get(recorded.opened_watering_id)
        day = today(subject)
        assert (opened.kind, opened.origin, opened.state) == (
            TaskKind.water,
            TaskOrigin.ready_reading,
            TaskState.open,
        )
        assert opened.earliest_on == opened.latest_on == day
        assert opened.is_must_do(day)
        assert len(await arr.bundle.tasks.open_for_plant(plant)) == 1
        assert len(await arr.events("reading_recorded")) == 1

    async def test_a_ready_reading_after_a_recent_watering_opens_nothing(
        self, subject: Subject[Care]
    ) -> None:
        arr = arr_of(subject)
        await self._water(subject, "calathea")
        recorded = await subject.impl.record_reading(
            arr.admin,
            pid(arr, "calathea"),
            ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.dry),
        )
        assert recorded.opened_watering_id is None  # never within 12 hours of a watering

    async def test_a_not_ready_reading_opens_nothing_and_a_clay_plant_opens_a_refill(
        self, subject: Subject[Care]
    ) -> None:
        arr = arr_of(subject)
        moist = await subject.impl.record_reading(
            arr.admin,
            pid(arr, "calathea"),
            ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.still_moist),
        )
        assert (
            moist.opened_watering_id is None and moist.reading.meaning is ReadingMeaning.not_ready
        )
        wet = await subject.impl.record_reading(
            arr.admin,
            pid(arr, "calathea"),
            ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.wet),
        )
        assert wet.reading.meaning is ReadingMeaning.veto
        clay = await subject.impl.record_reading(
            arr.admin,
            pid(arr, "pothos_reservoir"),
            ReadingInput(check_kind=CheckKind.reservoir, level=ReadingLevel.empty),
        )
        if clay.opened_watering_id is not None:
            assert (await arr.bundle.tasks.get(clay.opened_watering_id)).kind is TaskKind.refill

    async def test_readings_by_medium_and_meter(self, subject: Subject[Care]) -> None:
        arr = arr_of(subject)
        for plant, kind in (
            ("pothos_reservoir", CheckKind.finger_depth),
            ("tradescantia_water", CheckKind.finger_depth),
            ("orchid", CheckKind.top_2cm),
        ):
            with pytest.raises(ValidationFailed) as err:
                await subject.impl.record_reading(
                    arr.admin,
                    pid(arr, plant),
                    ReadingInput(check_kind=kind, level=ReadingLevel.dry),
                )
            assert (err.value.field, err.value.reason) == ("check_kind", "not_for_medium")
        with pytest.raises(ValidationFailed):
            await subject.impl.record_reading(
                arr.admin,
                pid(arr, "monstera"),
                ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.empty),
            )
        with pytest.raises(ValidationFailed):
            await subject.impl.record_reading(
                arr.admin, pid(arr, "monstera"), ReadingInput(check_kind=CheckKind.finger_depth)
            )
        with pytest.raises(ValidationFailed):
            await subject.impl.record_reading(
                arr.admin,
                pid(arr, "monstera"),
                ReadingInput(
                    check_kind=CheckKind.finger_depth, level=ReadingLevel.dry, meter_value=2
                ),
            )
        low = await subject.impl.record_reading(
            arr.admin,
            pid(arr, "monstera"),
            ReadingInput(check_kind=CheckKind.finger_depth, meter_value=2),
        )
        mid = await subject.impl.record_reading(
            arr.admin,
            pid(arr, "monstera"),
            ReadingInput(check_kind=CheckKind.finger_depth, meter_value=5),
        )
        high = await subject.impl.record_reading(
            arr.admin,
            pid(arr, "monstera"),
            ReadingInput(check_kind=CheckKind.finger_depth, meter_value=9),
        )
        assert [r.reading.meaning for r in (low, mid, high)] == [
            ReadingMeaning.ready,
            ReadingMeaning.not_ready,
            ReadingMeaning.veto,
        ]
        assert low.reading.meter_value == 2
        with pytest.raises(NotFound):
            await subject.impl.record_reading(
                arr.admin,
                PlantId(99999),
                ReadingInput(check_kind=CheckKind.finger_depth, meter_value=2),
            )

    async def test_a_logged_watering_resolves_the_open_check(self, subject: Subject[Care]) -> None:
        arr = arr_of(subject)
        check = await occurrence(
            arr,
            subject,
            "monstera",
            TaskKind.check,
            key="check-1",
            origin=TaskOrigin.first_check,
            earliest=0,
            latest=1,
        )
        other = await occurrence(
            arr,
            subject,
            "aloe",
            TaskKind.check,
            key="check-2",
            origin=TaskOrigin.first_check,
            earliest=0,
            latest=1,
        )
        result = await self._water(subject, "monstera")
        assert check in result.resolved_occurrence_ids
        resolved = await arr.bundle.tasks.get(check)
        assert (
            resolved.state is TaskState.done
            and resolved.resolved_via is not None
            and resolved.resolved_via.value == "care"
        )
        assert (await arr.bundle.tasks.get(other)).state is TaskState.open

    async def test_a_ready_reading_resolves_the_open_check(self, subject: Subject[Care]) -> None:
        arr = arr_of(subject)
        check = await occurrence(
            arr,
            subject,
            "monstera",
            TaskKind.check,
            key="check-1",
            origin=TaskOrigin.first_check,
            earliest=0,
            latest=1,
        )
        recorded = await subject.impl.record_reading(
            arr.admin,
            pid(arr, "monstera"),
            ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.moist),
        )
        assert check in recorded.resolved_occurrence_ids
        assert (await arr.bundle.tasks.get(check)).state is TaskState.done

    async def test_undo_voids_reopens_with_the_original_window_and_cancels_the_successor(
        self, subject: Subject[Care]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        water = await occurrence(arr, subject, "monstera", key="water-1", earliest=-2, latest=0)
        window = await arr.bundle.tasks.get(water)
        logged = await subject.impl.log_care(arr.helper, plant, CareInput(kind=CareKind.water))
        assert water in logged.resolved_occurrence_ids
        successor = await occurrence(
            arr, subject, "monstera", key="water-2", predecessor_id=water, earliest=5, latest=8
        )
        by_ref = await occurrence(
            arr,
            subject,
            "monstera",
            TaskKind.check,
            key="check-1",
            origin=TaskOrigin.calibration,
            source_ref=f"care:{logged.entry.id}",
        )
        target = UndoTarget(kind="care", id=logged.entry.id)
        result = await subject.impl.undo(arr.helper, target)
        assert result.undone and result.plant_ids == (plant,)
        assert result.reopened_occurrence_ids == (water,)
        assert set(result.cancelled_occurrence_ids) == {successor, by_ref}
        reopened = await arr.bundle.tasks.get(water)
        assert reopened.state is TaskState.open
        assert (reopened.earliest_on, reopened.latest_on) == (window.earliest_on, window.latest_on)
        assert reopened.resolved_at is None
        cancelled = await arr.bundle.tasks.get(successor)
        assert cancelled.state is TaskState.cancelled
        voided = (await subject.impl.entries(plant, include_voided=True))[0]
        assert voided.voided_at == subject.clock.now() and voided.void_reason is VoidReason.undo
        assert voided.voided_by == arr.helper.member_id
        assert await subject.impl.entries(plant) == ()
        assert (await subject.impl.care_cycle(plant)).started_by is None
        assert len(await arr.events("voided")) == 1

    async def test_a_second_undo_does_nothing(self, subject: Subject[Care]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        logged = await self._water(subject, "monstera")
        target = UndoTarget(kind="care", id=logged.entry.id)
        first = await subject.impl.undo(arr.admin, target)
        second = await subject.impl.undo(arr.admin, target)
        assert first.undone and not second.undone
        assert second.plant_ids == first.plant_ids == (plant,)
        assert second.reopened_occurrence_ids == () and second.cancelled_occurrence_ids == ()
        assert len(await arr.events("voided")) == 1

    async def test_undo_rights_and_the_ten_minute_limit(self, subject: Subject[Care]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        theirs = await self._water(subject, "monstera", arr.admin)
        mine = await self._water(
            subject, "monstera", arr.helper, happened_at=subject.clock.now() - HOUR
        )
        assert not await subject.impl.can_undo(
            arr.helper, UndoTarget(kind="care", id=theirs.entry.id)
        )
        await denied(subject.impl.undo(arr.helper, UndoTarget(kind="care", id=theirs.entry.id)))
        for actor in (SYSTEM, STRANGER):
            await denied(subject.impl.undo(actor, UndoTarget(kind="care", id=mine.entry.id)))
            await denied(subject.impl.void(actor, UndoTarget(kind="care", id=mine.entry.id)))
        await denied(subject.impl.void(arr.helper, UndoTarget(kind="care", id=mine.entry.id)))
        subject.clock.advance(9 * MIN)
        assert await subject.impl.can_undo(arr.helper, UndoTarget(kind="care", id=mine.entry.id))
        assert (
            await subject.impl.undo(arr.admin, UndoTarget(kind="care", id=theirs.entry.id))
        ).undone  # admin: anyone's
        subject.clock.advance(2 * MIN)
        assert not await subject.impl.can_undo(
            arr.helper, UndoTarget(kind="care", id=mine.entry.id)
        )
        with pytest.raises(Refused) as late:
            await subject.impl.undo(arr.helper, UndoTarget(kind="care", id=mine.entry.id))
        assert late.value.code == "undo_expired"
        voided = await subject.impl.void(arr.admin, UndoTarget(kind="care", id=mine.entry.id))
        assert voided.undone and voided.plant_ids == (plant,)
        by_id = {e.id: e for e in await subject.impl.entries(plant, include_voided=True)}
        assert by_id[mine.entry.id].void_reason is VoidReason.admin_void
        with pytest.raises(NotFound):
            await subject.impl.undo(arr.admin, UndoTarget(kind="care", id=99999))

    async def test_a_reading_undone_within_ten_minutes_is_voided_and_refused_after(
        self, subject: Subject[Care]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        ready = await subject.impl.record_reading(
            arr.helper,
            plant,
            ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.moist),
        )
        subject.clock.advance(9 * MIN)
        result = await subject.impl.undo(
            arr.helper, UndoTarget(kind="reading", id=ready.reading.id)
        )
        assert result.undone
        assert await subject.impl.readings(plant) == ()
        assert (await subject.impl.readings(plant, include_voided=True))[0].voided_at is not None
        kept = await subject.impl.record_reading(
            arr.helper,
            plant,
            ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.moist),
        )
        subject.clock.advance(11 * MIN)
        with pytest.raises(Refused) as late:
            await subject.impl.undo(arr.helper, UndoTarget(kind="reading", id=kept.reading.id))
        assert late.value.code == "undo_expired"

    async def test_undoing_a_ready_reading_cancels_the_watering_it_opened(
        self, subject: Subject[Care]
    ) -> None:
        arr = arr_of(subject)
        recorded = await subject.impl.record_reading(
            arr.admin,
            pid(arr, "calathea"),
            ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.dry),
        )
        assert recorded.opened_watering_id is not None
        result = await subject.impl.undo(
            arr.admin, UndoTarget(kind="reading", id=recorded.reading.id)
        )
        assert result.cancelled_occurrence_ids == (recorded.opened_watering_id,)
        assert (
            await arr.bundle.tasks.get(recorded.opened_watering_id)
        ).state is TaskState.cancelled

    async def test_queries_order_and_bound_their_results(self, subject: Subject[Care]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        now = subject.clock.now()
        logged = [
            await self._water(subject, "monstera", happened_at=now - n * DAYS) for n in (9, 6, 3)
        ]
        newest_first = [r.entry.id for r in reversed(logged)]
        assert [e.id for e in await subject.impl.entries(plant)] == newest_first
        assert len(await subject.impl.entries(plant, limit=2)) == 2
        window = await subject.impl.entries(plant, since=now - 7 * DAYS, until=now - 3 * DAYS)
        assert [e.id for e in window] == [logged[1].entry.id]  # since <= happened_at < until
        cycles = await subject.impl.cycles(plant)
        by_watering = {c.watering.id: c for c in cycles}
        assert by_watering[logged[0].entry.id].next_watering == logged[1].entry
        assert by_watering[logged[2].entry.id].next_watering is None
        assert len(await subject.impl.cycles(plant, limit=1)) == 1

    async def test_environment_events_are_inferred_and_never_a_cycle_or_a_reading(
        self, subject: Subject[Care]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "basil")
        end = subject.clock.now()
        args: dict[str, Any] = {
            "amount_mm": 4.0,
            "period_start": end - 3 * HOUR,
            "period_end": end,
            "dedupe_key": "rain-1",
        }
        event = await subject.impl.record_environment_event(
            SYSTEM, plant, EnvironmentKind.rain, **args
        )
        assert event is not None and event.happened_at == end
        assert (
            await subject.impl.record_environment_event(SYSTEM, plant, EnvironmentKind.rain, **args)
            is None
        )
        assert len(await subject.impl.environment_events(plant)) == 1
        assert (await subject.impl.care_cycle(plant)).started_by is None
        assert await subject.impl.last_watering(plant) is None
        assert await subject.impl.readings(plant) == () and await subject.impl.entries(plant) == ()
        assert len(await arr.events("environment_recorded")) == 1

    async def test_growth_is_voidable_through_undo(self, subject: Subject[Care]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        growth = await arr.bundle.health.record_growth(arr.admin, plant, note="a new leaf")
        assert len(await arr.bundle.health.growth(plant)) == 1
        result = await subject.impl.undo(arr.admin, UndoTarget(kind="growth", id=growth.id))
        assert result.undone and result.plant_ids == (plant,)
        assert await arr.bundle.health.growth(plant) == ()


class HealthConformance:
    async def test_status_role_matrix_and_one_level_at_a_time(
        self, subject: Subject[Health]
    ) -> None:
        arr = arr_of(subject)
        critical, healthy = pid(arr, "calathea"), pid(arr, "monstera")
        for name in ("helper", "stranger"):
            await denied(
                subject.impl.set_status(
                    actors(arr)[name],
                    healthy,
                    PlantStatus.stressed,
                    reason="x",
                    source=StatusSource.admin,
                )
            )
        with pytest.raises(Refused) as jump:
            await subject.impl.set_status(
                arr.admin, critical, PlantStatus.healthy, reason="better", source=StatusSource.admin
            )
        assert jump.value.code == "one_level_at_a_time"
        with pytest.raises(Refused) as same:
            await subject.impl.set_status(
                arr.admin, critical, PlantStatus.critical, reason="same", source=StatusSource.admin
            )
        assert same.value.code == "unchanged"
        changed_before = len(await arr.events("status_changed"))
        better = await subject.impl.set_status(
            arr.admin, critical, PlantStatus.stressed, reason="better", source=StatusSource.admin
        )
        assert better.status is PlantStatus.stressed
        assert await subject.impl.last_improvement(critical) == subject.clock.now()
        history = await subject.impl.status_history(critical)
        assert (
            history[0].new_status is PlantStatus.stressed
            and history[0].old_status is PlantStatus.critical
        )
        assert len(await arr.events("status_changed")) == changed_before + 1

    async def test_the_system_actor_may_only_worsen(self, subject: Subject[Health]) -> None:
        arr = arr_of(subject)
        with pytest.raises(Refused) as err:
            await subject.impl.set_status(
                SYSTEM,
                pid(arr, "fern"),
                PlantStatus.healthy,
                reason="x",
                source=StatusSource.review,
            )
        assert err.value.code == "system_cannot_improve"
        worse = await subject.impl.set_status(
            SYSTEM,
            pid(arr, "monstera"),
            PlantStatus.stressed,
            reason="x",
            source=StatusSource.diagnosis,
        )
        assert worse.status is PlantStatus.stressed
        assert await subject.impl.last_improvement(pid(arr, "monstera")) is None

    async def test_symptoms_and_growth_are_for_admin_and_helper(
        self, subject: Subject[Health]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        for name in ("stranger", "system"):
            actor = actors(arr)[name]
            await denied(subject.impl.record_symptom(actor, plant, SymptomKind.drooping))
            await denied(subject.impl.record_growth(actor, plant, note="x"))
        symptom = await subject.impl.record_symptom(
            arr.helper, plant, SymptomKind.drooping, note="since Monday"
        )
        assert [s.id for s in await subject.impl.open_symptoms(plant)] == [symptom.id]
        for name in ("stranger", "system"):
            await denied(subject.impl.close_symptom(actors(arr)[name], symptom.id))
        closed = await subject.impl.close_symptom(arr.admin, symptom.id)
        assert closed.closed_by == arr.admin.member_id and closed.closed_at == subject.clock.now()
        assert await subject.impl.open_symptoms(plant) == ()
        assert len(await subject.impl.symptoms(plant, include_closed=True)) == 1
        first = await subject.impl.record_growth(
            arr.admin, plant, note="a leaf", operation_id=op(1)
        )
        assert (
            await subject.impl.record_growth(arr.admin, plant, note="a leaf", operation_id=op(1))
            == first
        )
        assert len(await subject.impl.growth(plant)) == 1
        assert (
            len(await arr.events("symptom_recorded")) == 1
            and len(await arr.events("growth_recorded")) == 1
        )

    async def test_system_only_records_refuse_everyone_else(self, subject: Subject[Health]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        anything: Any = object()
        for name in ("admin", "helper", "stranger"):
            actor = actors(arr)[name]
            await denied(subject.impl.record_diagnosis(actor, plant, anything, analysis_id=None))
            await denied(subject.impl.record_plan(actor, plant, anything, anything))
            await denied(subject.impl.record_review(actor, plant, anything))
            await denied(
                subject.impl.record_photo_comparison(
                    actor, plant, anything, anything, anything, "x"
                )
            )
        for name in ("helper", "stranger"):
            await denied(subject.impl.close_diagnosis(actors(arr)[name], anything))


class NotesConformance:
    async def test_add_and_list(self, subject: Subject[Notes]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        for name in ("stranger", "system"):
            await denied(subject.impl.add(actors(arr)[name], plant, "hello", source="card"))
        first = await subject.impl.add(arr.helper, plant, "moved to the sill", source="card")
        subject.clock.advance(MIN)
        second = await subject.impl.add(arr.admin, plant, "new leaf", source="chat")
        assert (first.member_id, second.member_id) == (arr.helper.member_id, arr.admin.member_id)
        assert [n.id for n in await subject.impl.list(plant)] == [second.id, first.id]
        assert [n.id for n in await subject.impl.list(plant, since=second.created_at)] == [
            second.id
        ]
        assert len(await arr.events("note_added")) == 2

    async def test_text_length_and_unknown_plant(self, subject: Subject[Notes]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        for text, reason in (("", "empty"), ("x" * 2001, "too_long")):
            with pytest.raises(ValidationFailed) as err:
                await subject.impl.add(arr.admin, plant, text, source="card")
            assert (err.value.field, err.value.reason) == ("text", reason)
        assert (
            await subject.impl.add(arr.admin, plant, "x" * 2000, source="card")
        ).text == "x" * 2000
        with pytest.raises(NotFound):
            await subject.impl.add(arr.admin, PlantId(99999), "hi", source="card")


class TasksConformance:
    async def _ready_watering(
        self, subject: Subject[Tasks], plant: str = "monstera"
    ) -> tuple[OccurrenceId, int]:
        """A must-do watering opened by a ready reading, and the care revision after it."""
        arr = arr_of(subject)
        recorded = await arr.bundle.care.record_reading(
            arr.admin,
            pid(arr, plant),
            ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.dry),
        )
        assert recorded.opened_watering_id is not None
        return recorded.opened_watering_id, recorded.care_state_revision

    def _watered(self) -> CompletionInput:
        return CompletionInput(response=TaskResponse.watered)

    async def test_create_redate_supersede_are_system_only_and_idempotent(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        day = today(subject)
        new = NewOccurrence(
            plant_id=pid(arr, "monstera"),
            kind=TaskKind.rotate,
            origin=TaskOrigin.recurrence,
            due_on=day,
            earliest_on=day - 7 * DAYS,
            latest_on=day + 7 * DAYS,
            idempotency_key="rotate-1",
        )
        for name in ("admin", "helper", "stranger"):
            actor = actors(arr)[name]
            await denied(subject.impl.create(actor, new))
            await denied(
                subject.impl.redate(
                    actor, OccurrenceId(1), due_on=day, earliest_on=day, latest_on=day
                )
            )
            await denied(subject.impl.supersede(actor, OccurrenceId(1)))
        first = await subject.impl.create(SYSTEM, new)
        assert await subject.impl.create(SYSTEM, new) == first
        assert len(await subject.impl.open_all()) == 1
        assert first.state is TaskState.open and first.original_latest_on == first.latest_on
        moved = await subject.impl.redate(
            SYSTEM, first.id, due_on=day + 3 * DAYS, earliest_on=day, latest_on=day + 10 * DAYS
        )
        assert (
            moved.latest_on == day + 10 * DAYS
            and moved.original_latest_on == first.original_latest_on
        )
        reset = await subject.impl.redate(
            SYSTEM,
            first.id,
            due_on=day,
            earliest_on=day,
            latest_on=day + 5 * DAYS,
            reset_original=True,
        )
        assert reset.original_latest_on == day + 5 * DAYS
        gone = await subject.impl.supersede(SYSTEM, first.id)
        assert gone.state is TaskState.superseded
        assert await subject.impl.open_all() == ()
        with pytest.raises(NotFound):
            await subject.impl.get(OccurrenceId(99999))

    async def test_a_new_follow_up_supersedes_only_the_same_issue(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        a = await occurrence(
            arr,
            subject,
            "monstera",
            TaskKind.follow_up,
            key="fu-1",
            origin=TaskOrigin.diagnosis_follow_up,
            issue_key=IssueKey.pests,
            earliest=0,
            latest=1,
        )
        b = await occurrence(
            arr,
            subject,
            "monstera",
            TaskKind.follow_up,
            key="fu-2",
            origin=TaskOrigin.diagnosis_follow_up,
            issue_key=IssueKey.underwatering,
            earliest=0,
            latest=1,
        )
        c = await occurrence(
            arr,
            subject,
            "aloe",
            TaskKind.follow_up,
            key="fu-3",
            origin=TaskOrigin.diagnosis_follow_up,
            issue_key=IssueKey.pests,
            earliest=0,
            latest=1,
        )
        d = await occurrence(
            arr,
            subject,
            "monstera",
            TaskKind.follow_up,
            key="fu-4",
            origin=TaskOrigin.diagnosis_follow_up,
            issue_key=IssueKey.pests,
            earliest=0,
            latest=1,
        )
        states = {k: (await subject.impl.get(k)).state for k in (a, b, c, d)}
        assert states == {
            a: TaskState.superseded,
            b: TaskState.open,
            c: TaskState.open,
            d: TaskState.open,
        }

    async def test_cancel_rules(self, subject: Subject[Tasks]) -> None:
        arr = arr_of(subject)
        water = await occurrence(arr, subject, "monstera", key="w")
        follow = await occurrence(
            arr,
            subject,
            "monstera",
            TaskKind.follow_up,
            key="f",
            origin=TaskOrigin.diagnosis_follow_up,
        )
        await denied(subject.impl.cancel(arr.helper, water, reason="no"))
        await denied(subject.impl.cancel(STRANGER, follow, reason="no"))
        by_helper = await subject.impl.cancel(arr.helper, follow, reason="gone")
        assert by_helper.state is TaskState.cancelled and by_helper.cancel_reason == "gone"
        assert by_helper.cancelled_by == arr.helper.member_id == by_helper.resolved_by
        assert by_helper.resolved_via is not None and by_helper.resolved_via.value == "task"
        by_system = await subject.impl.cancel(SYSTEM, water, reason="plant archived")
        assert by_system.cancelled_by is None and by_system.resolved_by is None
        assert by_system.resolved_via is not None and by_system.resolved_via.value == "system"
        other = await occurrence(arr, subject, "aloe", key="w2")
        assert (
            await subject.impl.cancel(arr.admin, other, reason="x")
        ).cancelled_by == arr.admin.member_id

    async def test_queries(self, subject: Subject[Tasks]) -> None:
        arr = arr_of(subject)
        day = today(subject)
        due = await occurrence(arr, subject, "monstera", key="due", earliest=0, latest=2)
        overdue = await occurrence(arr, subject, "aloe", key="over", earliest=-5, latest=-2)
        later = await occurrence(arr, subject, "fern", key="later", earliest=3, latest=5)
        assert {o.id for o in await subject.impl.due_on(day)} == {due, overdue}
        assert {o.id for o in await subject.impl.due_on(day, include_overdue=False)} == {due}
        assert {o.id for o in await subject.impl.open_for_plant(pid(arr, "monstera"))} == {due}
        assert {
            o.id for o in await subject.impl.with_latest_between(day - 3 * DAYS, day + 2 * DAYS)
        } == {due, overdue}
        assert later in {o.id for o in await subject.impl.open_all()}
        await subject.impl.cancel(SYSTEM, due, reason="x")
        assert {o.id for o in await subject.impl.resolved_between(day, day)} == {due}

    async def test_complete_role_matrix(self, subject: Subject[Tasks]) -> None:
        arr = arr_of(subject)
        occ = await occurrence(arr, subject, "monstera", key="w")
        for n, name in enumerate(("stranger", "system")):
            actor = actors(arr)[name]
            await denied(subject.impl.complete(actor, occ, 0, self._watered(), operation_id=op(n)))
            await denied(subject.impl.complete_bulk(actor, (occ,), operation_id=op(10 + n)))
            await denied(subject.impl.snooze(actor, occ, today(subject) + DAYS))
            await denied(subject.impl.claim(actor, occ))

    async def test_one_care_entry_per_completion(self, subject: Subject[Tasks]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        occ, seen = await self._ready_watering(subject)
        done = await subject.impl.complete(
            arr.helper, occ, seen, self._watered(), operation_id=op(1)
        )
        assert isinstance(done, Completed)
        assert (
            done.occurrence.state is TaskState.done
            and done.occurrence.resolved_by == arr.helper.member_id
        )
        assert (
            done.occurrence.resolved_via is not None
            and done.occurrence.resolved_via.value == "task"
        )
        entries = await arr.bundle.care.entries(plant)
        assert (
            len(entries) == 1
            and entries[0].origin is CareOrigin.task
            and entries[0].occurrence_id == occ
        )
        assert done.record_ref == f"care:{entries[0].id}"
        again = await subject.impl.complete(
            arr.helper, occ, seen, self._watered(), operation_id=op(1)
        )
        assert again == done  # the same operation returns the first result
        assert len(await arr.bundle.care.entries(plant)) == 1
        second = await subject.impl.complete(
            arr.admin, occ, seen, self._watered(), operation_id=op(2)
        )
        assert isinstance(second, AlreadyResolved) and second.by == arr.helper.member_id
        assert len(await arr.bundle.care.entries(plant)) == 1
        assert len(await arr.events("occurrence_resolved")) >= 1

    async def test_undoing_a_completion_reopens_the_occurrence_with_its_window(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        occ, seen = await self._ready_watering(subject)
        before = await subject.impl.get(occ)
        done = await subject.impl.complete(
            arr.helper, occ, seen, self._watered(), operation_id=op(1)
        )
        assert isinstance(done, Completed) and done.record_ref is not None
        entry_id = int(done.record_ref.split(":")[1])
        result = await arr.bundle.care.undo(arr.helper, UndoTarget(kind="care", id=entry_id))
        assert result.undone and result.reopened_occurrence_ids == (occ,)
        reopened = await subject.impl.get(occ)
        assert reopened.state is TaskState.open
        assert (reopened.earliest_on, reopened.latest_on) == (before.earliest_on, before.latest_on)
        assert (
            len(await subject.impl.open_for_plant(pid(arr, "monstera"))) == 1
        )  # the same one, no second

    async def test_undoing_a_snoozed_completion_brings_back_the_window_before_the_snooze(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        occ, seen = await self._ready_watering(subject)
        before = await subject.impl.get(occ)
        await subject.impl.snooze(arr.helper, occ, today(subject) + DAYS)
        assert "pre_snooze" in ((await subject.impl.get(occ)).payload or {})
        done = await subject.impl.complete(
            arr.helper, occ, seen, self._watered(), operation_id=op(1)
        )
        assert isinstance(done, Completed) and done.record_ref is not None
        entry_id = int(done.record_ref.split(":")[1])
        await arr.bundle.care.undo(arr.helper, UndoTarget(kind="care", id=entry_id))
        reopened = await subject.impl.get(occ)
        assert reopened.state is TaskState.open and reopened.snoozed_until is None
        assert (reopened.earliest_on, reopened.latest_on) == (before.earliest_on, before.latest_on)
        assert "pre_snooze" not in (reopened.payload or {})

    async def test_undoing_a_completion_on_an_archived_plant_reopens_nothing(
        self, subject: Subject[Tasks]
    ) -> None:
        """Inventory rule 7 (QA round 3): the entry is voided, but no occurrence of an archived plant is open."""
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        occ, seen = await self._ready_watering(subject)
        done = await subject.impl.complete(
            arr.helper, occ, seen, self._watered(), operation_id=op(1)
        )
        assert isinstance(done, Completed) and done.record_ref is not None
        entry_id = int(done.record_ref.split(":")[1])
        await arr.bundle.inventory.archive(arr.admin, plant)
        result = await arr.bundle.care.undo(arr.helper, UndoTarget(kind="care", id=entry_id))
        assert result.undone and result.reopened_occurrence_ids == ()
        assert [e.id for e in await arr.bundle.care.entries(plant)] == []  # the entry is voided
        assert await subject.impl.open_for_plant(plant) == ()
        assert (await subject.impl.get(occ)).state is TaskState.cancelled
        assert occ in result.cancelled_occurrence_ids

    async def _follow_up(self, subject: Subject[Tasks]) -> OccurrenceId:
        return await occurrence(
            arr_of(subject),
            subject,
            "monstera",
            TaskKind.follow_up,
            key="fu-observed",
            origin=TaskOrigin.diagnosis_follow_up,
            issue_key=IssueKey.pests,
            earliest=0,
            latest=1,
            payload={"keep": "me"},
        )

    async def test_an_observed_completion_stores_the_answer_in_the_payload(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        occ = await self._follow_up(subject)
        assert (await subject.impl.get(occ)).payload == {"keep": "me"}
        answer = CompletionInput(response=TaskResponse.observed, observation=ObservationKind.better)
        done = await subject.impl.complete(arr.helper, occ, 0, answer, operation_id=op(1))
        assert isinstance(done, Completed)
        expected = {"keep": "me", "observed": "better"}
        assert (await subject.impl.get(occ)).payload == expected
        assert done.occurrence.payload == expected
        day = today(subject)
        assert [o.payload for o in await subject.impl.resolved_between(day, day)] == [expected]

    async def test_undoing_an_observed_completion_removes_the_answer(
        self, subject: Subject[Tasks]
    ) -> None:
        # Only new_growth leaves a record to undo (care-rules.md section 8); the other answers have none.
        arr = arr_of(subject)
        occ = await self._follow_up(subject)
        answer = CompletionInput(
            response=TaskResponse.observed, observation=ObservationKind.new_growth
        )
        done = await subject.impl.complete(arr.helper, occ, 0, answer, operation_id=op(1))
        assert isinstance(done, Completed) and done.record_ref is not None
        assert (await subject.impl.get(occ)).payload == {"keep": "me", "observed": "new_growth"}
        growth_id = int(done.record_ref.split(":")[1])
        result = await arr.bundle.care.undo(arr.helper, UndoTarget(kind="growth", id=growth_id))
        assert result.reopened_occurrence_ids == (occ,)
        reopened = await subject.impl.get(occ)
        assert reopened.state is TaskState.open and reopened.payload == {"keep": "me"}

    async def test_the_response_must_suit_the_kind(self, subject: Subject[Tasks]) -> None:
        arr = arr_of(subject)
        occ = await occurrence(arr, subject, "monstera", key="w")
        with pytest.raises(ValidationFailed) as kind:
            await subject.impl.complete(
                arr.admin, occ, 0, CompletionInput(response=TaskResponse.done), operation_id=op(1)
            )
        assert (kind.value.field, kind.value.reason) == ("response", "not_for_kind")
        with pytest.raises(ValidationFailed) as missing:
            await subject.impl.complete(
                arr.admin,
                occ,
                0,
                CompletionInput(response=TaskResponse.reading),
                operation_id=op(2),
            )
        assert (missing.value.field, missing.value.reason) == ("check_kind", "required")
        intake = await occurrence(
            arr,
            subject,
            "monstera",
            TaskKind.intake_question,
            key="iq",
            origin=TaskOrigin.intake_question,
            payload={"fact": "spot"},
        )
        with pytest.raises(ValidationFailed):
            await subject.impl.complete(
                arr.admin,
                intake,
                0,
                CompletionInput(response=TaskResponse.done),
                operation_id=op(3),
            )

    async def test_a_chore_completion_records_one_care_entry(self, subject: Subject[Tasks]) -> None:
        arr = arr_of(subject)
        occ = await occurrence(
            arr,
            subject,
            "monstera",
            TaskKind.rotate,
            key="r",
            origin=TaskOrigin.recurrence,
            earliest=-7,
            latest=7,
        )
        done = await subject.impl.complete(
            arr.helper, occ, 0, CompletionInput(response=TaskResponse.done), operation_id=op(1)
        )
        assert isinstance(done, Completed)
        entries = await arr.bundle.care.entries(pid(arr, "monstera"))
        assert [(e.kind, e.origin) for e in entries] == [(CareKind.rotate, CareOrigin.task)]

    async def test_advice_that_changed_is_returned_unless_the_watering_already_happened(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "calathea")  # critical
        recorded = await arr.bundle.care.record_reading(
            arr.admin, plant, ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.dry)
        )
        occ, seen = recorded.opened_watering_id, recorded.care_state_revision
        assert occ is not None
        subject.clock.advance(5 * MIN)
        await arr.bundle.care.record_reading(
            arr.admin, plant, ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.wet)
        )
        result = await subject.impl.complete(
            arr.helper, occ, seen, self._watered(), operation_id=op(1)
        )
        assert isinstance(result, AdviceChanged) and result.evidence
        assert await arr.bundle.care.entries(plant) == ()  # nothing was recorded
        assert (await subject.impl.get(occ)).state is TaskState.open
        forced = await subject.impl.complete(
            arr.helper, occ, seen, self._watered(), operation_id=op(2), override_stale=True
        )
        assert isinstance(forced, Completed)  # "I already watered it": real care is always accepted
        assert len(await arr.bundle.care.entries(plant)) == 1

    async def test_not_yet_on_a_watering_records_the_reading_and_leaves_the_task_open(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        occ = await occurrence(arr, subject, "monstera", key="w")
        answer = CompletionInput(
            response=TaskResponse.reading,
            check_kind=CheckKind.finger_depth,
            level=ReadingLevel.moist,
        )
        result = await subject.impl.complete(arr.helper, occ, 0, answer, operation_id=op(1))
        readings = await arr.bundle.care.readings(pid(arr, "monstera"))
        assert len(readings) == 1 and readings[0].meaning is ReadingMeaning.not_ready
        assert isinstance(result, Completed) and result.record_ref == f"reading:{readings[0].id}"
        assert (await subject.impl.get(occ)).state is TaskState.open
        assert await arr.bundle.care.entries(pid(arr, "monstera")) == ()

    async def test_bulk_completes_waterings_in_one_batch_and_undoes_as_one(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        first, _ = await self._ready_watering(subject, "monstera")
        second, _ = await self._ready_watering(subject, "sansevieria")
        chore = await occurrence(
            arr,
            subject,
            "aloe",
            TaskKind.rotate,
            key="r",
            origin=TaskOrigin.recurrence,
            earliest=-7,
            latest=7,
        )
        result = await subject.impl.complete_bulk(
            arr.helper, (first, second, chore, OccurrenceId(99999)), operation_id=op(1)
        )
        assert result.batch_id is not None and len(result.completed) == 2
        reasons = {s.occurrence_id: s.reason for s in result.skipped}
        assert reasons == {chore: "not_watering", OccurrenceId(99999): "not_found"}
        entries = [
            e
            for p in ("monstera", "sansevieria")
            for e in await arr.bundle.care.entries(pid(arr, p))
        ]
        assert (
            len(entries) == 2
            and {e.origin for e in entries} == {CareOrigin.bulk}
            and {e.batch_id for e in entries} == {result.batch_id}
        )
        assert {o.id for o in await subject.impl.batch(result.batch_id)} == {first, second}
        assert len(await arr.events("bulk_completed")) == 1
        undone = await arr.bundle.care.undo(
            arr.helper, UndoTarget(kind="batch", batch_id=result.batch_id)
        )
        assert undone.undone and set(undone.reopened_occurrence_ids) == {first, second}
        assert undone.plant_ids == tuple(sorted((pid(arr, "monstera"), pid(arr, "sansevieria"))))
        assert await arr.bundle.care.entries(pid(arr, "monstera")) == ()
        again = await subject.impl.complete_bulk(arr.helper, (first, first), operation_id=op(2))
        assert len(again.completed) <= 1
        replay = await subject.impl.complete_bulk(
            arr.helper, (first, second, chore, OccurrenceId(99999)), operation_id=op(1)
        )
        assert replay == result

    async def test_snooze_moves_the_same_occurrence_within_its_limit(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        day = today(subject)
        occ = await occurrence(
            arr, subject, "aloe", key="w"
        )  # drought tolerant: the allowance is three days
        before = await subject.impl.get(occ)
        open_before = len(await subject.impl.open_all())
        snoozed = await subject.impl.snooze(arr.helper, occ, day + 3 * DAYS)
        assert (
            snoozed.id == occ
            and snoozed.state is TaskState.snoozed
            and snoozed.snoozed_until == day + 3 * DAYS
        )
        assert snoozed.original_latest_on == before.original_latest_on
        assert snoozed.earliest_on == day + 3 * DAYS and snoozed.latest_on == max(
            before.latest_on, day + 3 * DAYS
        )
        assert len(await subject.impl.open_all()) == open_before  # no second occurrence
        assert len(await arr.events("occurrence_snoozed")) == 1
        other = await occurrence(arr, subject, "aloe", key="w2")
        with pytest.raises(Refused) as far:
            await subject.impl.snooze(arr.helper, other, before.latest_on + 4 * DAYS)
        assert far.value.code == "past_limit"
        assert (
            await subject.impl.snooze(arr.admin, other, before.latest_on + 3 * DAYS)
        ).id == other  # exactly the limit

    async def test_snooze_before_the_window_opens_is_refused_and_moves_nothing(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        day = today(subject)
        occ = await occurrence(arr, subject, "aloe", key="future", earliest=5, latest=9)
        before = await subject.impl.get(occ)
        with pytest.raises(Refused) as err:
            await subject.impl.snooze(arr.helper, occ, day + DAYS)
        assert err.value.code == "not_open_yet"
        after = await subject.impl.get(occ)
        assert (after.state, after.earliest_on) == (TaskState.open, before.earliest_on)
        assert len(await arr.events("occurrence_snoozed")) == 0

    async def test_skipped_and_asked_leave_an_open_question_open(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        inv = arr.bundle.inventory
        plant = pid(arr, "monstera")
        q = await occurrence(
            arr, subject, "monstera", TaskKind.intake_question, key="s1",
            origin=TaskOrigin.intake_question, payload={"fact": "spot"},
        )  # fmt: skip
        for state in (FactState.skipped, FactState.asked):
            await inv.set_fact_state(arr.admin, plant, LazyFact.spot, state)
            assert (await arr.bundle.tasks.get(q)).state is TaskState.open
        assert all(e.resolved_occurrence_ids == () for e in await arr.events("fact_state_changed"))
        await inv.set_fact_state(arr.admin, plant, LazyFact.spot, FactState.unknown)
        assert (await arr.bundle.tasks.get(q)).state is TaskState.done

    async def test_a_downgrade_that_resolves_an_open_question_still_resolves_it(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        inv = arr.bundle.inventory
        plant = pid(arr, "pelargonium")
        await inv.set_height(arr.admin, plant, HeightPreset.table)
        q = await occurrence(
            arr, subject, "pelargonium", TaskKind.intake_question, key="s5",
            origin=TaskOrigin.intake_question, payload={"fact": "height"},
        )  # fmt: skip
        before = len(await arr.events("fact_state_changed"))
        await inv.set_fact_state(
            arr.admin, plant, LazyFact.height, FactState.skipped, occurrence_id=q
        )
        assert (await inv.fact_states(plant))[LazyFact.height] is FactState.answered
        resolved = await arr.bundle.tasks.get(q)
        assert (resolved.state, resolved.response) == (TaskState.done, TaskResponse.answered)
        events = (await arr.events("fact_state_changed"))[before:]
        assert [(e.state, e.resolved_occurrence_ids) for e in events] == [
            (FactState.answered, (q,))
        ]
        with pytest.raises(Conflict) as again:
            await inv.set_fact_state(
                arr.admin, plant, LazyFact.height, FactState.skipped, occurrence_id=q
            )
        assert again.value.reason == "occurrence_not_open"
        assert len(await arr.events("fact_state_changed")) == before + 1

    async def test_a_snoozed_one_is_not_snoozed_to_an_earlier_day(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        day = today(subject)
        occ = await occurrence(arr, subject, "aloe", key="resnooze")
        await subject.impl.snooze(arr.helper, occ, day + 3 * DAYS)
        with pytest.raises(Refused) as err:
            await subject.impl.snooze(arr.helper, occ, day + DAYS)
        assert err.value.code == "not_open_yet"
        after = await subject.impl.get(occ)
        assert (after.state, after.snoozed_until, after.earliest_on) == (
            TaskState.snoozed, day + 3 * DAYS, day + 3 * DAYS,
        )  # fmt: skip
        assert len(await arr.events("occurrence_snoozed")) == 1

    async def test_not_now_on_a_question_never_downgrades_an_answered_fact(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        await arr.bundle.inventory.update_facts(
            arr.admin, plant, PlantFactsUpdate(pot_diameter_cm=21)
        )
        q = await occurrence(
            arr, subject, "monstera", TaskKind.intake_question, key="nn",
            origin=TaskOrigin.intake_question, payload={"fact": "pot"},
        )  # fmt: skip
        states = await arr.bundle.inventory.fact_states(plant)
        assert states[LazyFact.pot] is FactState.answered
        done = await subject.impl.complete(
            arr.admin, q, 0, CompletionInput(response=TaskResponse.not_now), operation_id=op(7)
        )
        assert isinstance(done, Completed) and done.occurrence.state is TaskState.done
        assert (await arr.bundle.inventory.fact_states(plant))[LazyFact.pot] is FactState.answered
        # an unanswered fact still goes to skipped
        q2 = await occurrence(
            arr, subject, "monstera", TaskKind.intake_question, key="nn2",
            origin=TaskOrigin.intake_question, payload={"fact": "spot"},
        )  # fmt: skip
        await subject.impl.complete(
            arr.admin, q2, 0, CompletionInput(response=TaskResponse.not_now), operation_id=op(8)
        )
        assert (await arr.bundle.inventory.fact_states(plant))[LazyFact.spot] is FactState.skipped

    async def test_a_refused_fact_write_changes_nothing(self, subject: Subject[Tasks]) -> None:
        """Inventory rules 3 and 9 (QA round 3): one transaction, so a refused call leaves the plant, the placements, the fact states and the events as they were."""
        arr = arr_of(subject)
        inv = arr.bundle.inventory
        plant = pid(arr, "monstera")

        async def question(fact: str, key: str, of: str = "monstera") -> OccurrenceId:
            return await occurrence(
                arr, subject, of, TaskKind.intake_question, key=key,
                origin=TaskOrigin.intake_question, payload={"fact": fact},
            )  # fmt: skip

        async def snapshot() -> tuple[Any, ...]:
            return (
                await inv.plant(plant),
                await inv.placements(plant),
                dict(await inv.fact_states(plant)),
                len(await arr.events("plant_facts_changed")),
                len(await arr.events("placement_changed")),
                len(await arr.events("fact_state_changed")),
                sorted(o.id for o in await subject.impl.open_for_plant(plant)),
            )

        async def refuses(error: type[Exception], call: Any, **expect: Any) -> None:
            subject.clock.advance(MIN)
            before = await snapshot()
            with pytest.raises(error) as caught:
                await call
            for name, value in expect.items():
                assert getattr(caught.value, name) == value, name
            assert await snapshot() == before

        spot = await question("spot", "k-spot")
        pot = await question("pot", "k-pot")
        height = await question("height", "k-height")
        small = PlantFactsUpdate(pot_size=PotSize.small)
        # a question that asks for another fact (rule 9), whatever else the call writes
        for update, named in (
            (small, spot),
            (PlantFactsUpdate(nickname="Monty"), pot),
            (PlantFactsUpdate(plant_height_cm=60.0), height),
        ):
            await refuses(
                ValidationFailed,
                inv.update_facts(arr.admin, plant, update, occurrence_id=named),
                field="occurrence_id",
                reason="not_for_fact",
            )
        await refuses(
            ValidationFailed,
            inv.set_height(arr.admin, plant, HeightPreset.shelf, occurrence_id=spot),
            field="occurrence_id",
            reason="not_for_fact",
        )
        other = await question("height", "k-other", of="aloe")  # another plant's question
        await refuses(
            ValidationFailed,
            inv.set_height(arr.admin, plant, HeightPreset.shelf, occurrence_id=other),
            field="occurrence_id",
            reason="not_for_fact",
        )
        # a question that is no longer open
        for q in (pot, height, spot):
            await subject.impl.complete(
                arr.admin,
                q,
                0,
                CompletionInput(response=TaskResponse.not_now),
                operation_id=op(int(q)),
            )
        await refuses(
            Conflict,
            inv.update_facts(
                arr.admin,
                plant,
                PlantFactsUpdate(saucer=True, pot_size=PotSize.small),
                occurrence_id=pot,
            ),
            reason="occurrence_not_open",
        )
        await refuses(
            Conflict,
            inv.set_height(
                arr.admin, plant, HeightPreset.shelf, canopy_width_m=0.5, occurrence_id=height
            ),
            reason="occurrence_not_open",
        )
        await refuses(
            Conflict,
            inv.set_spot(
                arr.admin, plant, None, SpotDistance.under_1m, SpotSide.left, occurrence_id=spot
            ),
            reason="occurrence_not_open",
        )
        await refuses(
            NotFound,
            inv.update_facts(
                arr.admin, plant, PlantFactsUpdate(saucer=True), occurrence_id=OccurrenceId(99999)
            ),
        )

    async def test_an_intake_grant_covers_only_the_questions_own_fields(
        self, subject: Subject[Tasks]
    ) -> None:
        """Inventory rule 3: a helper answering a question may not write another field in the same call."""
        arr = arr_of(subject)
        inv = arr.bundle.inventory
        plant = pid(arr, "monstera")
        q = await occurrence(
            arr, subject, "monstera", TaskKind.intake_question, key="g-pot",
            origin=TaskOrigin.intake_question, payload={"fact": "pot"},
        )  # fmt: skip
        before = await inv.plant(plant)
        for update in (
            PlantFactsUpdate(saucer=True, plant_height_cm=60.0),
            PlantFactsUpdate(saucer=True, nickname="Mine"),
        ):
            with pytest.raises(PermissionDenied):
                await inv.update_facts(arr.helper, plant, update, occurrence_id=q)
        assert await inv.plant(plant) == before
        assert (await subject.impl.get(q)).state is TaskState.open
        await inv.update_facts(arr.helper, plant, PlantFactsUpdate(saucer=True), occurrence_id=q)
        assert (await subject.impl.get(q)).state is TaskState.done

    async def test_snooze_until_must_be_after_today(self, subject: Subject[Tasks]) -> None:
        arr = arr_of(subject)
        occ = await occurrence(arr, subject, "aloe", key="w")
        for until in (today(subject), today(subject) - DAYS):
            with pytest.raises(ValidationFailed) as err:
                await subject.impl.snooze(arr.helper, occ, until)
            assert (err.value.field, err.value.reason) == ("until", "not_after_today")
        assert (await subject.impl.get(occ)).state is TaskState.open

    async def test_snooze_is_refused_for_the_critical_plant(self, subject: Subject[Tasks]) -> None:
        arr = arr_of(subject)
        occ = await occurrence(arr, subject, "calathea", key="w")
        with pytest.raises(Refused) as err:
            await subject.impl.snooze(arr.helper, occ, today(subject) + DAYS)
        assert err.value.code == "not_allowed"
        assert (await subject.impl.get(occ)).state is TaskState.open

    async def test_a_claim_records_no_care_and_expires_after_two_hours(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        occ = await occurrence(arr, subject, "monstera", key="w")
        claimed = await subject.impl.claim(arr.helper, occ)
        assert claimed.claim is not None and claimed.claim.state is ClaimState.active
        assert claimed.claim.member_id == arr.helper.member_id
        assert (
            claimed.claim.expires_at
            == subject.clock.now() + timedelta(hours=2)
            == claimed.claim.claimed_at + DEFAULTS.claim_ttl
        )
        assert await arr.bundle.care.entries(plant) == ()
        assert len(await arr.events("claim_made")) == 1
        with pytest.raises(Refused) as taken:
            await subject.impl.claim(arr.admin, occ)
        assert taken.value.code == "already_claimed"
        subject.clock.advance(timedelta(hours=2) - MIN)
        assert await subject.impl.expire_claims(subject.clock.now()) == ()
        subject.clock.advance(2 * MIN)
        assert await subject.impl.expire_claims(subject.clock.now()) == (occ,)
        assert await subject.impl.expire_claims(subject.clock.now()) == ()
        expired = await subject.impl.get(occ)
        assert expired.claim is not None and expired.claim.state is ClaimState.expired_unconfirmed
        assert expired.state is TaskState.open
        assert len(await arr.events("claim_expired")) == 1
        assert await arr.bundle.care.entries(plant) == ()
        with pytest.raises(Refused) as unconfirmed:  # never taken over, only renewed (QA round 6)
            await subject.impl.claim(arr.admin, occ)
        assert unconfirmed.value.code == "already_claimed"
        renewed = await subject.impl.claim(arr.helper, occ)
        assert renewed.claim is not None and renewed.claim.state is ClaimState.active

    async def test_only_waterings_are_claimable(self, subject: Subject[Tasks]) -> None:
        arr = arr_of(subject)
        chore = await occurrence(
            arr, subject, "monstera", TaskKind.rotate, key="r", origin=TaskOrigin.recurrence
        )
        with pytest.raises(Refused) as err:
            await subject.impl.claim(arr.helper, chore)
        assert err.value.code == "not_claimable"

    async def test_a_not_ready_reading_cancels_the_claim(self, subject: Subject[Tasks]) -> None:
        arr = arr_of(subject)
        occ = await occurrence(arr, subject, "monstera", key="w")
        await subject.impl.claim(arr.helper, occ)
        await arr.bundle.care.record_reading(
            arr.admin,
            pid(arr, "monstera"),
            ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.moist),
        )
        released = await subject.impl.get(occ)
        assert released.claim is not None and released.claim.state is ClaimState.released
        assert released.state is TaskState.open

    async def test_release_and_answer_claim_rules(self, subject: Subject[Tasks]) -> None:
        arr = arr_of(subject)
        mine = await occurrence(arr, subject, "monstera", key="w1")
        await subject.impl.claim(arr.admin, mine)
        await denied(subject.impl.release_claim(arr.helper, mine))
        await denied(subject.impl.answer_claim(arr.helper, mine, watered=False))
        for actor in (SYSTEM, STRANGER):
            await denied(subject.impl.release_claim(actor, mine))
        released = await subject.impl.release_claim(arr.admin, mine)
        assert released.claim is not None and released.claim.state is ClaimState.released
        assert len(await arr.events("claim_released")) == 1
        theirs = await occurrence(arr, subject, "aloe", key="w2")
        await subject.impl.claim(arr.helper, theirs)
        assert (
            await subject.impl.release_claim(arr.admin, theirs)
        ).claim is not None  # the admin may release anyone's

    async def test_answering_a_claim(self, subject: Subject[Tasks]) -> None:
        arr = arr_of(subject)
        plant = pid(arr, "monstera")
        occ, _ = await self._ready_watering(subject)
        await subject.impl.claim(arr.helper, occ)
        subject.clock.advance(3 * HOUR)
        await subject.impl.expire_claims(subject.clock.now())
        result = await subject.impl.answer_claim(
            arr.helper, occ, watered=True, happened_at=subject.clock.now() - 2 * HOUR
        )
        assert isinstance(result, Completed)
        entries = await arr.bundle.care.entries(plant)
        assert len(entries) == 1 and entries[0].happened_at == subject.clock.now() - 2 * HOUR
        assert entries[0].member_id == arr.helper.member_id
        other = await occurrence(arr, subject, "aloe", key="w2")
        await subject.impl.claim(arr.helper, other)
        await subject.impl.answer_claim(arr.helper, other, watered=False)
        left = await subject.impl.get(other)
        assert (
            left.state is TaskState.open
            and left.claim is not None
            and left.claim.state is ClaimState.released
        )
        assert await arr.bundle.care.entries(pid(arr, "aloe")) == ()

    async def _open_check(self, subject: Subject[Tasks], plant: str, key: str) -> OccurrenceId:
        return await occurrence(
            arr_of(subject),
            subject,
            plant,
            TaskKind.check,
            key=key,
            origin=TaskOrigin.first_check,
            earliest=0,
            latest=1,
        )

    async def test_a_completion_lists_the_occurrences_its_care_entry_resolved(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        water, revision = await self._ready_watering(subject)
        check = await self._open_check(subject, "monstera", "check-1")
        elsewhere = await self._open_check(subject, "aloe", "check-2")
        done = await subject.impl.complete(
            arr.helper, water, revision, self._watered(), operation_id=op(1)
        )
        assert isinstance(done, Completed)
        assert (await subject.impl.get(check)).state is TaskState.done
        assert (await subject.impl.get(elsewhere)).state is TaskState.open
        (event,) = [e for e in await arr.events("occurrence_resolved") if e.occurrence_id == water]
        assert event.resolved_occurrence_ids == (check,)
        assert [
            e for e in await arr.events("occurrence_resolved") if e.occurrence_id == check
        ] == []  # listed in the completion's event, never a second one

    async def test_a_completion_that_resolves_nothing_else_lists_none(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        water, revision = await self._ready_watering(subject)
        await subject.impl.complete(
            arr.helper, water, revision, self._watered(), operation_id=op(1)
        )
        chore = await occurrence(
            arr,
            subject,
            "aloe",
            TaskKind.rotate,
            key="r",
            origin=TaskOrigin.recurrence,
            earliest=-7,
            latest=7,
        )
        await subject.impl.complete(
            arr.helper,
            chore,
            0,
            CompletionInput(response=TaskResponse.done),
            operation_id=op(2),
        )
        events = [
            e for e in await arr.events("occurrence_resolved") if e.occurrence_id in (water, chore)
        ]
        assert len(events) == 2 and all(e.resolved_occurrence_ids == () for e in events)

    async def test_a_reading_completion_lists_the_occurrences_its_reading_resolved(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        first = await self._open_check(subject, "monstera", "check-1")
        second = await self._open_check(subject, "monstera", "check-2")
        done = await subject.impl.complete(
            arr.helper,
            first,
            0,
            CompletionInput(
                response=TaskResponse.reading,
                check_kind=CheckKind.finger_depth,
                level=ReadingLevel.moist,
            ),
            operation_id=op(1),
        )
        assert isinstance(done, Completed)
        assert (await subject.impl.get(second)).state is TaskState.done
        (event,) = [e for e in await arr.events("occurrence_resolved") if e.occurrence_id == first]
        assert event.resolved_occurrence_ids == (second,)

    async def test_answering_a_claim_lists_the_occurrences_its_care_entry_resolved(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        water, _ = await self._ready_watering(subject)
        check = await self._open_check(subject, "monstera", "check-1")
        await subject.impl.claim(arr.helper, water)
        await subject.impl.answer_claim(arr.helper, water, watered=True)
        assert (await subject.impl.get(check)).state is TaskState.done
        (event,) = [e for e in await arr.events("occurrence_resolved") if e.occurrence_id == water]
        assert event.resolved_occurrence_ids == (check,)

    async def test_bulk_completed_lists_the_occurrences_its_care_entries_resolved(
        self, subject: Subject[Tasks]
    ) -> None:
        arr = arr_of(subject)
        first, _ = await self._ready_watering(subject, "monstera")
        second, _ = await self._ready_watering(subject, "sansevieria")
        check = await self._open_check(subject, "sansevieria", "check-1")
        await subject.impl.complete_bulk(arr.helper, (first, second), operation_id=op(1))
        assert (await subject.impl.get(check)).state is TaskState.done
        (event,) = await arr.events("bulk_completed")
        assert event.resolved_occurrence_ids == (check,)

    async def test_a_removed_claimant_releases_their_claims(self, subject: Subject[Tasks]) -> None:
        arr = arr_of(subject)
        occ = await occurrence(arr, subject, "monstera", key="w")
        await subject.impl.claim(arr.helper, occ)
        await arr.bundle.users.remove_member(
            arr.admin, cast(MemberId, arr.helper.member_id), purge_conversations=False
        )
        released = await subject.impl.get(occ)
        assert released.claim is not None and released.claim.state is ClaimState.released
