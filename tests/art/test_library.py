"""Behaviour of the real ArtService beyond the conformance suite: the acceptance criteria 1 to 8."""

from __future__ import annotations

import asyncio
import hashlib
import stat
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal

import httpx
import pytest
from PIL import Image

from plantnurse.art import constants as C
from plantnurse.art.prompts import prompt_for, prompt_hash
from plantnurse.art.provider import MetaProvider
from plantnurse.domain.art import (
    ART_IMAGE_COST_USD,
    ART_SIZES,
    ArtAsset,
    GenerationReport,
    asset_kind,
)
from plantnurse.domain.enums import ArtState
from plantnurse.domain.errors import PermissionDenied, Refused
from plantnurse.domain.ids import AssetKey
from tests.art.arrange import ArtWorld

KEY = "LLM_1_sentinel_secret"


async def generate(world: ArtWorld) -> GenerationReport:
    return await world.service.generate_missing(world.admin)


def states(world: ArtWorld) -> list[tuple[str, int, str]]:
    return world.arrange._sql("SELECT key, version, state FROM art_assets ORDER BY id")


# -- 1. no key, art off: the provider is never reached ---------------------------------------


async def test_without_a_key_or_with_art_off_nothing_is_requested(world: ArtWorld) -> None:
    requests: list[httpx.Request] = []

    def spy(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(500)

    world.service._provider = MetaProvider(KEY, transport=httpx.MockTransport(spy))
    admin = world.admin
    asset_id = (await generate_one(world)).asset_id  # approved art exists to regenerate
    world.arrange.meta_key(False)
    for call in (
        world.service.generate_missing(admin),
        world.service.regenerate(admin, asset_id),
        world.service.restyle(admin),
    ):
        with pytest.raises(Refused) as no_key:
            await call
        assert no_key.value.code == "no_key"
    world.arrange.meta_key(True)
    world.arrange.art_on(False)
    for call in (
        world.service.generate_missing(admin),
        world.service.regenerate(admin, asset_id),
        world.service.restyle(admin),
    ):
        with pytest.raises(Refused) as off:
            await call
        assert off.value.code == "art_off"
    assert requests == []


async def generate_one(world: ArtWorld) -> ArtAsset:
    """One approved asset made through the scripted provider (then the caller swaps providers)."""
    saved = world.service._provider
    world.service._provider = world.provider
    try:
        world.service.cap = 1
        report = await generate(world)
        world.service.cap = 500
    finally:
        world.service._provider = saved
    return await world.service.approve(world.admin, report.generated[0].asset_id)


async def test_a_real_provider_with_blocked_sockets_is_never_called_when_art_is_off(
    world: ArtWorld,
) -> None:
    """No transport given: a request would hit the blocked network and raise, not refuse."""
    world.service._provider = MetaProvider(KEY)
    world.arrange.art_on(False)
    with pytest.raises(Refused) as caught:
        await generate(world)
    assert caught.value.code == "art_off"
    world.arrange.art_on(True)
    world.arrange.meta_key(False)
    with pytest.raises(Refused) as no_key:
        await generate(world)
    assert no_key.value.code == "no_key"


async def test_the_refusals_come_in_the_contract_order(world: ArtWorld) -> None:
    arrange = world.arrange
    world.service.cap = 0
    arrange.running(True)
    arrange.art_on(False)
    arrange.meta_key(False)
    codes = []
    fixes: tuple[Callable[[], object], ...] = (
        lambda: None,
        lambda: arrange.meta_key(True),
        lambda: arrange.art_on(True),
        lambda: arrange.running(False),
    )
    for fix in fixes:
        fix()
        with pytest.raises(Refused) as caught:
            await generate(world)
        codes.append(caught.value.code)
    assert codes == ["no_key", "art_off", "already_running", "cap_reached"]
    assert world.provider.calls == 0
    assert world.service._busy is False


async def test_two_generation_calls_at_once_refuse_the_second(world: ArtWorld) -> None:
    first, second = await asyncio.gather(generate(world), generate(world), return_exceptions=True)
    refused = [r for r in (first, second) if isinstance(r, Refused)]
    assert [r.code for r in refused] == ["already_running"]
    assert world.service._busy is False


# -- 2. get never generates ------------------------------------------------------------------


async def test_get_and_the_reads_never_call_the_provider(world: ArtWorld) -> None:
    await generate_one(world)
    calls = world.provider.calls
    world.service._provider = None  # type: ignore[assignment]  # any use would raise
    lib = world.service
    for key in ("species:ficus", "ui:onboarding.welcome", "backdrop:1", "avatar:2", "splash:1"):
        await lib.get(AssetKey(key))
    await lib.pending()
    await lib.usage()
    await lib.disclosure()
    await lib.verify_store()
    assert world.provider.calls == calls


async def test_a_served_file_that_went_missing_is_none_and_never_regenerated(
    world: ArtWorld,
) -> None:
    asset = await generate_one(world)
    world.arrange.delete_file(asset.asset_id)
    calls = world.provider.calls
    assert await world.service.get(asset.key) is None
    assert world.provider.calls == calls
    report = await world.service.verify_store()
    assert [p.problem for p in report.problems] == ["missing"]


async def test_a_changed_file_is_a_hash_mismatch(world: ArtWorld) -> None:
    asset = await generate_one(world)
    image = await world.service.get(asset.key)
    assert image is not None
    image.path.write_bytes(b"tampered")
    report = await world.service.verify_store()
    assert [p.problem for p in report.problems] == ["hash_mismatch"]


# -- 3. approval -----------------------------------------------------------------------------


async def test_pending_then_approved_or_rejected_by_the_admin_only(world: ArtWorld) -> None:
    lib, admin = world.service, world.admin
    await generate(world)
    first, second = (await lib.pending())[:2]
    assert await lib.get(first.asset.key) is None
    for actor in (world.helper, world.arrange.actor("system")):
        for call in (
            lib.approve(actor, first.asset.asset_id),
            lib.reject(actor, first.asset.asset_id),
        ):
            with pytest.raises(PermissionDenied):
                await call
    assert world.arrange.events("art_asset_decided") == ()
    assert first.path.exists()
    approved = await lib.approve(admin, first.asset.asset_id)
    assert approved.state is ArtState.approved
    assert approved.decided_by == admin.member_id
    assert approved.decided_at == world.clock.now()
    image = await lib.get(first.asset.key)
    assert image is not None and image.asset_id == approved.asset_id
    rejected = await lib.reject(admin, second.asset.asset_id)
    assert rejected.state is ArtState.rejected
    assert await lib.get(second.asset.key) is None
    assert not second.path.exists()  # the rejected file goes
    again = await lib.regenerate(
        admin, second.asset.asset_id
    )  # a rejected asset may be regenerated
    assert (again.key, again.version, again.state) == (second.asset.key, 2, ArtState.pending)
    assert world.arrange.events("art_asset_decided") == (
        {"key": first.asset.key, "version": 1, "state": "approved"},
        {"key": second.asset.key, "version": 1, "state": "rejected"},
    )


async def test_pending_is_oldest_first_then_by_key_and_never_calls_the_provider(
    world: ArtWorld,
) -> None:
    await generate(world)
    first_batch = [p.asset.key for p in await world.service.pending()]
    assert first_batch == sorted(first_batch)
    world.clock.advance(timedelta(hours=1))
    target = (await world.service.pending())[0].asset
    await world.service.reject(world.admin, target.asset_id)
    await world.service.regenerate(world.admin, target.asset_id)
    last = (await world.service.pending())[-1]
    assert last.asset.key == target.key and last.asset.version == 2


async def test_a_rejected_file_shared_by_two_rows_stays_until_the_last_is_rejected(
    world: ArtWorld,
) -> None:
    world.arrange.script_provider("same", "same")
    world.service.cap = 2
    report = await generate(world)
    a, b = report.generated
    assert a.sha256 == b.sha256
    shared = (await world.service.pending())[0].path
    await world.service.reject(world.admin, a.asset_id)
    assert shared.exists()
    await world.service.reject(world.admin, b.asset_id)
    assert not shared.exists()


# -- 4 and 5. regeneration, one asset per key, style bumps -------------------------------------


async def test_generate_missing_twice_makes_each_asset_once_and_a_species_adds_one(
    world: ArtWorld,
) -> None:
    world.arrange.add_plant("monstera deliciosa")
    world.arrange.add_plant("monstera deliciosa")  # the same species twice is one asset
    world.arrange.add_plant(None)  # no species, no asset
    first = await generate(world)
    keys = [a.key for a in first.generated]
    assert len(keys) == len(set(keys))
    assert keys[0] == "species:monstera deliciosa"
    calls = world.provider.calls
    assert (await generate(world)).generated == ()
    assert world.provider.calls == calls
    world.arrange.add_plant("ficus lyrata")
    added = await generate(world)
    assert [a.key for a in added.generated] == ["species:ficus lyrata"]


async def test_catalogue_order_is_species_ascending_then_the_fixed_list(world: ArtWorld) -> None:
    for species in ("zamioculcas", "aloe vera", "monstera deliciosa"):
        world.arrange.add_plant(species)
    report = await generate(world)
    keys = [a.key for a in report.generated]
    assert keys[:3] == ["species:aloe vera", "species:monstera deliciosa", "species:zamioculcas"]
    assert keys[3] == "ui:onboarding.welcome"
    assert keys[-8:] == [
        "backdrop:1",
        "backdrop:2",
        "backdrop:3",
        "avatar:1",
        "avatar:2",
        "avatar:3",
        "splash:1",
        "splash:2",
    ]


async def test_a_style_bump_alone_changes_nothing(world: ArtWorld) -> None:
    await generate(world)
    first = (await world.service.pending())[0].asset
    approved = await world.service.approve(world.admin, first.asset_id)
    calls, before = world.provider.calls, states(world)
    world.arrange.bump_style()
    assert (await generate(world)).generated == ()
    served = await world.service.get(approved.key)
    assert served is not None and served.asset_id == approved.asset_id
    assert world.provider.calls == calls and states(world) == before
    report = await world.service.restyle(world.admin)
    assert [a.key for a in report.generated] == [approved.key]
    assert report.generated[0].style_version == "house-2"
    served_after = await world.service.get(approved.key)
    assert served_after is not None and served_after.asset_id == approved.asset_id


async def test_regenerating_a_key_outside_the_catalogue_is_refused(world: ArtWorld) -> None:
    plant = world.arrange.add_plant("ficus lyrata")
    report = await generate(world)
    species = next(a for a in report.generated if a.key == "species:ficus lyrata")
    await world.service.reject(world.admin, species.asset_id)
    world.arrange.archive_plant(plant)
    with pytest.raises(Refused) as caught:
        await world.service.regenerate(world.admin, species.asset_id)
    assert caught.value.code == "not_in_catalogue"


# -- 7. spend guard ----------------------------------------------------------------------------


async def test_each_stored_image_costs_one_cent_and_failures_cost_nothing(world: ArtWorld) -> None:
    world.arrange.script_provider("empty", "uniform")  # the first key fails twice
    report = await generate(world)
    (failed_key,) = report.failed
    assert all(a.cost_usd == ART_IMAGE_COST_USD == Decimal("0.01") for a in report.generated)
    usage = await world.service.usage()
    assert usage.generated == len(report.generated)
    assert usage.cost_usd == Decimal("0.01") * len(report.generated)
    rows = world.arrange._sql(
        "SELECT state, cost_usd, sha256, path FROM art_assets WHERE key = ?", failed_key
    )
    assert rows == [("failed", "0", None, None)]
    stored = world.arrange._sql("SELECT DISTINCT cost_usd FROM art_assets WHERE state = 'pending'")
    assert stored == [("0.01",)]
    # the failed key is missing again and comes back as version 2
    retry = await generate(world)
    assert [(a.key, a.version) for a in retry.generated] == [(failed_key, 2)]


async def test_the_cap_stops_with_a_message_and_never_overshoots(world: ArtWorld) -> None:
    world.service.cap = 4
    report = await generate(world)
    assert report.stopped_at_cap and len(report.generated) == 4
    with pytest.raises(Refused) as caught:
        await generate(world)
    assert caught.value.code == "cap_reached"
    assert caught.value.detail == "4 of 4 images generated"
    usage = await world.service.usage()
    assert (usage.generated, usage.cap, usage.generation_available) == (4, 4, False)
    # rejected images still count: the cap is on images ever stored
    await world.service.reject(world.admin, report.generated[0].asset_id)
    assert (await world.service.usage()).generated == 4


# -- 8. the check and its limit ----------------------------------------------------------------


async def test_bad_results_are_retried_once_then_failed_and_a_lettered_image_lands_pending(
    world: ArtWorld,
) -> None:
    world.arrange.script_provider("empty", "wrong_size", "uniform", "good", "lettered")
    report = await world.service.generate_missing(world.admin)
    assert len(report.failed) == 1  # empty then wrong_size: failed after the one retry
    first_ok = report.generated[0]  # uniform was retried and the retry was good
    assert world.provider.prompts[2] == world.provider.prompts[3] == prompt_for(first_ok.key)
    lettered = report.generated[1]  # the lettered image passed the check
    assert lettered.state is ArtState.pending
    assert await world.service.get(lettered.key) is None  # and it waits for the admin


async def test_a_too_small_result_is_rejected_and_a_large_one_is_stored_as_a_png_at_size(
    world: ArtWorld,
) -> None:
    world.arrange.script_provider("small", "small", "large")
    report = await world.service.generate_missing(world.admin)
    assert len(report.failed) == 1  # small twice: failed after the one retry
    assert report.failed[0] != report.generated[0].key
    large = report.generated[0]  # the third call was "large"
    path = next(p.path for p in await world.service.pending() if p.asset.asset_id == large.asset_id)
    with Image.open(path) as image:
        assert image.format == "PNG"
        assert image.size == ART_SIZES[large.kind]
    assert large.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()


# -- files, prompts recorded --------------------------------------------------------------------


async def test_files_are_the_providers_bytes_content_addressed_with_mode_600(
    world: ArtWorld,
) -> None:
    report = await generate(world)
    asset = report.generated[0]
    assert asset.sha256 is not None
    (row,) = world.arrange._sql(
        "SELECT path, sha256, prompt_hash FROM art_assets WHERE id = ?", asset.asset_id
    )
    path = world.settings.data_dir / row[0]
    assert row[0] == f"art/{asset.sha256[:2]}/{asset.sha256}.png"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == asset.sha256
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert row[2] == prompt_hash(world.provider.prompts[0], C.STYLE_VERSION)
    assert world.provider.prompts == [prompt_for(a.key) for a in report.generated]
    assert not list(world.settings.art_dir.rglob("*.tmp"))


async def test_the_provider_gets_the_kind_size_and_never_a_reference(world: ArtWorld) -> None:
    report = await generate(world)
    assert world.provider.references == [None] * world.provider.calls
    for asset in report.generated:
        assert asset_kind(asset.key) == asset.kind
    assert {ART_SIZES[a.kind] for a in report.generated} == set(ART_SIZES.values())


async def test_file_ids_are_kept_on_pending_versions_too(world: ArtWorld) -> None:
    await generate(world)
    pending = (await world.service.pending())[0].asset
    await world.service.set_file_id(pending.asset_id, "TG-FILE")
    assert (await world.service.pending())[0].asset.telegram_file_id == "TG-FILE"


async def test_usage_and_disclosure(world: ArtWorld) -> None:
    usage = await world.service.usage()
    assert usage.generation_available and usage.key_configured and usage.art_on
    assert usage.cap == 500 and usage.generated == 0 and usage.missing > 0
    assert usage.portrait_available is False
    world.arrange.art_on(False)
    assert (await world.service.usage()).generation_available is False
