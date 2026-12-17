"""QA8 batch 3: the species profile retry sweep and the NFC-first species key."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from plantnurse.ai.species import SqlSpeciesKnowledge, normalise
from plantnurse.ai.wiring.species import sweep_missing_profiles
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Interval
from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.enums import Compass8, ObstructionPreset, WindowSizePreset
from plantnurse.domain.ids import SpeciesKey
from plantnurse.domain.services import Inventory, NewPlant
from tests.fakes.claude_client import FakeClaudeClient, ok
from tests.fakes.factories_edges import species_output
from tests.fakes.plugin_core import FakeWorld


def test_normalise_is_a_fixed_point_for_decomposed_cyrillic_before_an_apostrophe() -> None:
    nfd = "".join(
        chr(c) for c in (0x456, 0x308, 0x2BC, 0x441)
    )  # i + diaeresis, modifier apostrophe, es
    nfc = "".join(chr(c) for c in (0x457, 0x2BC, 0x441))
    assert normalise(nfd) == normalise(nfc) == chr(0x457) + chr(0x441)
    assert normalise(normalise(nfd)) == normalise(nfd)
    short_nfd = "".join(
        chr(c) for c in (0x438, 0x306, 0x27, 0x441)
    )  # decomposed short i, ASCII apostrophe
    assert normalise(short_nfd) == normalise(chr(0x439) + "'" + chr(0x441))


class _Container:
    def __init__(self, keys: list[str | None]) -> None:
        async def plants(*_a: object, **_k: object) -> list[SimpleNamespace]:
            return [SimpleNamespace(species_key=k) for k in keys]

        self._inventory = SimpleNamespace(plants=plants)

    def has(self, protocol: type[object]) -> bool:
        return protocol is Inventory

    def get(self, protocol: type[object]) -> Any:
        return self._inventory


async def test_sweep_generates_the_profile_an_outage_left_missing(
    species: SqlSpeciesKnowledge, fake: FakeClaudeClient
) -> None:
    container: Any = _Container(["hoya carnosa", None, "hoya carnosa"])
    fake.set_available(False)
    first = await species.get_or_create("hoya carnosa")  # the species_set subscriber's one try
    assert first.profile_id is None
    assert await sweep_missing_profiles(species, container) == 0  # still down: nothing stored
    assert await species.get(first.species_key) is None
    fake.set_available(True)
    fake.script("species_profile", ok(species_output()), repeat=True)
    assert await sweep_missing_profiles(species, container) == 1
    assert await species.get(first.species_key) is not None
    before = fake.calls("species_profile")
    assert await sweep_missing_profiles(species, container) == 0  # nothing missing: no call
    assert fake.calls("species_profile") == before


async def test_sweep_probes_once_while_the_api_is_down(
    species: SqlSpeciesKnowledge, fake: FakeClaudeClient
) -> None:
    fake.set_available(False)
    container: Any = _Container(["hoya carnosa", "ficus lyrata", "monstera deliciosa"])
    assert await sweep_missing_profiles(species, container) == 0
    assert fake.calls("species_profile") == 1


async def test_register_adds_the_hourly_profile_retry_job(
    migrated_db: Settings, manual_clock: ManualClock
) -> None:
    app = build_app(migrated_db, manual_clock, None, FakeClaudeClient(), packages=["plantnurse.ai"])
    try:
        assert app.container.jobs.get("ai.retry_profiles").schedule == Interval(3600)
    finally:
        await app.container.db.close()


async def test_the_registered_job_retries_through_the_real_app_and_skips_a_stored_not_recognised(
    migrated_db: Settings, manual_clock: ManualClock, fake_services: FakeWorld
) -> None:
    fake = FakeClaudeClient()
    app = build_app(migrated_db, manual_clock, None, fake, packages=["plantnurse.ai"])
    container = app.container
    try:
        services = fake_services.services
        container.provide(Inventory, services.inventory)
        admin = await fake_services.admin()
        room = (
            await services.inventory.quick_room(
                admin,
                "Den",
                Compass8.s,
                window=WindowSizePreset.medium,
                obstruction=ObstructionPreset.open_sky,
            )
        ).id
        for key in ("hoya carnosa", "ficus lyrata"):
            await services.inventory.create_plant(
                admin, NewPlant(room_id=room, species_key=SpeciesKey(key))
            )
        job = container.jobs.get("ai.retry_profiles").fn
        now = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)

        fake.set_available(False)  # the outage: one probe, nothing stored
        await job(now)
        assert fake.calls("species_profile") == 1

        fake.set_available(True)  # recovered: hoya is generated, ficus is not recognised
        fake.script(
            "species_profile", ok(species_output(recognised=False)), match=_asks_for("Ficus")
        )
        fake.script("species_profile", ok(species_output()), repeat=True)
        await job(now)
        species = container.get(SpeciesKnowledge)
        assert fake.calls("species_profile") == 3
        assert await species.get(SpeciesKey("hoya carnosa")) is not None
        ficus = await species.get(SpeciesKey("ficus lyrata"))
        assert ficus is not None and "not_recognised" in str(ficus.flags)  # stored, flagged

        await job(now)  # both stored, not_recognised included: no further call
        assert fake.calls("species_profile") == 3
    finally:
        await container.db.close()


def _asks_for(name: str) -> Any:
    return lambda body: name in str(body)
