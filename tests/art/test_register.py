"""Registration: the provider follows the configuration; the library works in an unprepared container."""

from __future__ import annotations

from pydantic import SecretStr

from plantnurse.app import App, build_app
from plantnurse.art.provider import MetaProvider, NullProvider
from plantnurse.art.service import ArtService
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.services import Household, Inventory
from tests.fakes.services import FakeServices

SECRET = "LLM_1_sentinel_secret"


def no_key(settings: Settings) -> Settings:
    """Hermetic: a META_API_KEY in the shell environment must not leak into a no-key test."""
    return settings.model_copy(update={"meta_api_key": None})


def build(settings: Settings, clock: ManualClock) -> App:
    """Only the art package, with the services fake standing in for Household and Inventory."""
    fake = FakeServices(clock)
    return build_app(
        settings,
        clock,
        None,
        None,
        packages=["plantnurse.art"],
        overrides={Household: fake.household, Inventory: fake.inventory},
    )


async def test_without_a_key_the_null_provider_is_bound(
    migrated_db: Settings, manual_clock: ManualClock
) -> None:
    app = build(no_key(migrated_db), manual_clock)
    try:
        library = app.container.get(ArtLibrary)
        assert isinstance(library, ArtService)
        assert isinstance(library._provider, NullProvider)
        assert (await library.usage()).key_configured is False
        assert await library.disclosure() is None
        assert app.container.shutdown_hooks == ()
    finally:
        await app.stop()


async def test_verify_store_works_in_a_container_that_was_built_but_never_started(
    migrated_db: Settings, manual_clock: ManualClock
) -> None:
    app = build(no_key(migrated_db), manual_clock)
    try:
        report = await app.container.get(ArtLibrary).verify_store()
        assert (report.ok, report.checked) == (True, 0)
    finally:
        await app.stop()


async def test_with_a_key_the_meta_provider_is_bound_and_closed_on_shutdown(
    migrated_db: Settings, manual_clock: ManualClock
) -> None:
    settings = migrated_db.model_copy(update={"meta_api_key": SecretStr(SECRET)})
    app = build(settings, manual_clock)
    try:
        library = app.container.get(ArtLibrary)
        assert isinstance(library, ArtService)
        assert isinstance(library._provider, MetaProvider)
        assert (await library.usage()).key_configured is True
        assert library._provider._http.headers["User-Agent"] == "art-client/1.0"
        assert len(app.container.shutdown_hooks) == 1
        assert SECRET not in repr(library._provider.__dict__)
    finally:
        await app.stop()
