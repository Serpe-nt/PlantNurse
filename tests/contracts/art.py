"""Conformance suite for ArtLibrary (art.md, "Conformance" points 1 to 15).

`arrange` is an `ArtArrange`: actors admin / helper / system, `art_on`, `meta_key`, `cap`, `running`,
`script_provider`, `provider_calls`, `add_plant`, `archive_plant`, `bump_style`, `delete_file`, `events` and
`art_dir`. Provider results are "good", "empty", "wrong_size" (a wrong aspect ratio), "uniform", "error", "small" (right ratio, smaller than
the kind's size), "large" (right ratio within 1 %, bigger; identical bytes every call of a kind), one per provider
call, then "good". A fresh subject has art on, a key and the default cap.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Protocol

import pytest
from PIL import Image

from plantnurse.domain.actor import Actor
from plantnurse.domain.art import (
    APPROVAL_NOTE,
    ART_IMAGE_COST_USD,
    ART_SIZES,
    DISCLOSURE,
    DISCLOSURE_TEXT,
    ArtAsset,
    ArtLibrary,
    GenerationReport,
    asset_kind,
)
from plantnurse.domain.enums import ArtState, Language
from plantnurse.domain.errors import NotFound, PermissionDenied, Refused, ValidationFailed
from plantnurse.domain.ids import ArtAssetId, AssetKey, PlantId
from tests.contracts.subject import Subject

FORBIDDEN = ("banner", "season", "weather", "nudge", "care_message")


class ArtArrange(Protocol):
    def actor(self, name: str) -> Actor: ...
    def art_on(self, on: bool = True) -> None: ...
    def meta_key(self, on: bool = True) -> None: ...
    def cap(self, n: int) -> None: ...
    def running(self, on: bool = True) -> None: ...
    def script_provider(self, *results: str) -> None: ...
    def provider_calls(self) -> int: ...
    def add_plant(self, species_key: str | None) -> PlantId: ...
    def archive_plant(self, plant_id: PlantId) -> None: ...
    def bump_style(self) -> None: ...
    def delete_file(self, asset_id: ArtAssetId) -> None: ...
    def events(self, event_type: str) -> tuple[dict[str, Any], ...]: ...
    def art_dir(self) -> Path: ...


def _arrange(subject: Subject[Any]) -> ArtArrange:
    arrange: ArtArrange = subject.arrange
    return arrange


async def _generate(subject: Subject[ArtLibrary]) -> GenerationReport:
    return await subject.impl.generate_missing(_arrange(subject).actor("admin"))


async def _approve_first(subject: Subject[ArtLibrary], n: int = 1) -> list[ArtAsset]:
    admin = _arrange(subject).actor("admin")
    pending = await subject.impl.pending()
    return [await subject.impl.approve(admin, p.asset.asset_id) for p in pending[:n]]


class ArtLibraryConformance:
    async def test_art_off_serves_nothing_and_refuses_generation(
        self, subject: Subject[ArtLibrary]
    ) -> None:
        arrange, lib = _arrange(subject), subject.impl
        admin = arrange.actor("admin")
        await _generate(subject)
        (approved,) = await _approve_first(subject)
        assert await lib.get(approved.key) is not None
        arrange.art_on(False)
        calls = arrange.provider_calls()
        assert await lib.get(approved.key) is None
        for call in (
            lib.generate_missing(admin),
            lib.regenerate(admin, approved.asset_id),
            lib.restyle(admin),
        ):
            with pytest.raises(Refused) as caught:
                await call
            assert caught.value.code == "art_off"
        assert arrange.provider_calls() == calls

    async def test_without_a_key_generation_is_refused_but_approved_art_is_served(
        self, subject: Subject[ArtLibrary]
    ) -> None:
        arrange, lib = _arrange(subject), subject.impl
        admin = arrange.actor("admin")
        await _generate(subject)
        (approved,) = await _approve_first(subject)
        arrange.meta_key(False)
        calls = arrange.provider_calls()
        for call in (
            lib.generate_missing(admin),
            lib.regenerate(admin, approved.asset_id),
            lib.restyle(admin),
        ):
            with pytest.raises(Refused) as caught:
                await call
            assert caught.value.code == "no_key"
        assert arrange.provider_calls() == calls
        assert await lib.get(approved.key) is not None

    async def test_generate_missing_covers_the_catalogue_once(
        self, subject: Subject[ArtLibrary]
    ) -> None:
        arrange, lib = _arrange(subject), subject.impl
        arrange.add_plant("monstera deliciosa")
        missing = (await lib.usage()).missing
        report = await _generate(subject)
        assert len(report.generated) == missing
        assert report.failed == ()
        pending = await lib.pending()
        assert len(pending) == missing
        keys = [p.asset.key for p in pending]
        assert len(set(keys)) == missing
        assert "species:monstera deliciosa" in keys
        for p in pending:
            assert p.note == APPROVAL_NOTE
            assert p.asset.state is ArtState.pending
            assert asset_kind(p.asset.key) == p.asset.kind
            assert not any(w in p.asset.key or w in p.asset.kind for w in FORBIDDEN)
            assert await lib.get(p.asset.key) is None
        calls = arrange.provider_calls()
        again = await _generate(subject)
        assert again.generated == ()
        assert arrange.provider_calls() == calls

    async def test_approve_serves_the_file_once(self, subject: Subject[ArtLibrary]) -> None:
        arrange, lib = _arrange(subject), subject.impl
        await _generate(subject)
        (asset,) = await _approve_first(subject)
        assert asset.state is ArtState.approved
        image = await lib.get(asset.key)
        assert image is not None
        assert image.asset_id == asset.asset_id
        assert image.path.is_absolute()
        assert arrange.art_dir() in image.path.parents
        assert hashlib.sha256(image.path.read_bytes()).hexdigest() == image.sha256 == asset.sha256
        assert (image.width, image.height) == ART_SIZES[asset.kind]
        assert Image.open(image.path).size == ART_SIZES[asset.kind]
        assert len(arrange.events("art_asset_decided")) == 1
        again = await lib.approve(arrange.actor("admin"), asset.asset_id)
        assert again == asset
        assert len(arrange.events("art_asset_decided")) == 1

    async def test_only_the_admin_decides_or_generates(self, subject: Subject[ArtLibrary]) -> None:
        arrange, lib = _arrange(subject), subject.impl
        await _generate(subject)
        target = (await lib.pending())[0].asset
        calls = arrange.provider_calls()
        for who in ("helper", "system"):
            actor = arrange.actor(who)
            for call in (
                lib.approve(actor, target.asset_id),
                lib.reject(actor, target.asset_id),
                lib.generate_missing(actor),
                lib.regenerate(actor, target.asset_id),
                lib.restyle(actor),
            ):
                with pytest.raises(PermissionDenied):
                    await call
        assert arrange.provider_calls() == calls
        assert (await lib.pending())[0].asset.state is ArtState.pending

    async def test_reject_then_regenerate(self, subject: Subject[ArtLibrary]) -> None:
        arrange, lib = _arrange(subject), subject.impl
        admin = arrange.actor("admin")
        await _generate(subject)
        target = (await lib.pending())[0].asset
        rejected = await lib.reject(admin, target.asset_id)
        assert rejected.state is ArtState.rejected
        assert await lib.get(target.key) is None
        assert await lib.reject(admin, target.asset_id) == rejected
        with pytest.raises(Refused) as not_pending:
            await lib.approve(admin, target.asset_id)
        assert not_pending.value.code == "not_pending"
        newer = await lib.regenerate(admin, target.asset_id)
        assert (newer.key, newer.version, newer.state) == (
            target.key,
            target.version + 1,
            ArtState.pending,
        )
        with pytest.raises(Refused) as already:
            await lib.regenerate(admin, newer.asset_id)
        assert already.value.code == "already_pending"
        with pytest.raises(NotFound):
            await lib.approve(admin, ArtAssetId(999_999))

    async def test_regenerating_an_approved_key_keeps_serving_the_old_version(
        self, subject: Subject[ArtLibrary]
    ) -> None:
        arrange, lib = _arrange(subject), subject.impl
        admin = arrange.actor("admin")
        await _generate(subject)
        (old,) = await _approve_first(subject)
        new = await lib.regenerate(admin, old.asset_id)
        served = await lib.get(old.key)
        assert served is not None
        assert served.asset_id == old.asset_id
        pending = {p.asset.asset_id: p for p in await lib.pending()}
        assert pending[new.asset_id].served_asset_id == old.asset_id
        await lib.approve(admin, new.asset_id)
        now_served = await lib.get(old.key)
        assert now_served is not None
        assert now_served.asset_id == new.asset_id

    async def test_a_new_species_adds_one_key(self, subject: Subject[ArtLibrary]) -> None:
        arrange = _arrange(subject)
        await _generate(subject)
        before = {p.asset.key for p in await subject.impl.pending()}
        plant = arrange.add_plant("ficus lyrata")
        report = await _generate(subject)
        assert [a.key for a in report.generated] == ["species:ficus lyrata"]
        assert "species:ficus lyrata" not in before
        arrange.archive_plant(plant)

    async def test_the_cap_stops_generation(self, subject: Subject[ArtLibrary]) -> None:
        arrange, lib = _arrange(subject), subject.impl
        arrange.cap(3)
        report = await _generate(subject)
        assert len(report.generated) == 3
        assert report.stopped_at_cap is True
        with pytest.raises(Refused) as caught:
            await _generate(subject)
        assert caught.value.code == "cap_reached"
        usage = await lib.usage()
        assert usage.generated == 3
        assert usage.cost_usd == 3 * ART_IMAGE_COST_USD
        assert usage.generation_available is False

    async def test_bad_provider_output_is_retried_once_then_failed(
        self, subject: Subject[ArtLibrary]
    ) -> None:
        arrange, lib = _arrange(subject), subject.impl
        total = (await lib.usage()).missing
        arrange.script_provider("uniform", "wrong_size")
        report = await _generate(subject)
        assert len(report.failed) == 1
        assert len(report.generated) == total - 1
        failed_key = report.failed[0]
        assert all(p.asset.key != failed_key for p in await lib.pending())
        assert (await lib.usage()).generated == total - 1
        assert (await lib.usage()).missing == 1

    async def test_a_wrong_ratio_or_a_smaller_result_is_rejected_after_one_retry(
        self, subject: Subject[ArtLibrary]
    ) -> None:
        arrange, lib = _arrange(subject), subject.impl
        total = (await lib.usage()).missing
        arrange.script_provider("wrong_size", "wrong_size", "small", "small")
        report = await _generate(subject)
        assert len(report.failed) == 2
        assert len(report.generated) == total - 2
        assert (await lib.usage()).generated == total - 2
        assert arrange.provider_calls() == total + 2

    async def test_a_large_result_is_stored_as_a_png_at_the_kind_size_deterministically(
        self, subject: Subject[ArtLibrary]
    ) -> None:
        arrange, lib = _arrange(subject), subject.impl
        arrange.script_provider("large", "large")
        report = await _generate(subject)
        assert report.failed == ()
        first, second = report.generated[:2]
        assert first.kind == second.kind  # both keys get the same provider bytes
        assert first.sha256 is not None
        assert first.sha256 == second.sha256  # the same input bytes store the same file
        for asset in (first, second):
            await lib.approve(arrange.actor("admin"), asset.asset_id)
            image = await lib.get(asset.key)
            assert image is not None
            with Image.open(image.path) as stored:
                assert stored.format == "PNG"
                assert stored.size == ART_SIZES[asset.kind]
            assert hashlib.sha256(image.path.read_bytes()).hexdigest() == asset.sha256

    async def test_one_bad_result_then_a_good_one_counts_once(
        self, subject: Subject[ArtLibrary]
    ) -> None:
        arrange, lib = _arrange(subject), subject.impl
        total = (await lib.usage()).missing
        arrange.script_provider("empty")
        report = await _generate(subject)
        assert report.failed == ()
        assert len(report.generated) == total
        assert (await lib.usage()).generated == total
        assert arrange.provider_calls() == total + 1

    async def test_repeated_provider_errors_stop_the_run(
        self, subject: Subject[ArtLibrary]
    ) -> None:
        arrange = _arrange(subject)
        arrange.script_provider("error", "error", "error")
        report = await _generate(subject)
        assert report.stopped_on_errors is True
        assert len(report.failed) == 3
        assert report.generated == ()
        assert (await subject.impl.usage()).generated == 0

    async def test_a_style_bump_changes_nothing_until_restyle(
        self, subject: Subject[ArtLibrary]
    ) -> None:
        arrange, lib = _arrange(subject), subject.impl
        await _generate(subject)
        approved = await _approve_first(subject, 2)
        arrange.bump_style()
        for a in approved:
            image = await lib.get(a.key)
            assert image is not None
            assert image.asset_id == a.asset_id
        report = await lib.restyle(arrange.actor("admin"))
        assert sorted(g.key for g in report.generated) == sorted(a.key for a in approved)
        for a in approved:
            image = await lib.get(a.key)
            assert image is not None
            assert image.asset_id == a.asset_id
        again = await lib.restyle(arrange.actor("admin"))
        assert again.generated == ()

    async def test_file_ids(self, subject: Subject[ArtLibrary]) -> None:
        lib = subject.impl
        await _generate(subject)
        (asset,) = await _approve_first(subject)
        await lib.set_file_id(asset.asset_id, "FILE")
        await lib.set_file_id(asset.asset_id, "FILE")
        image = await lib.get(asset.key)
        assert image is not None
        assert image.telegram_file_id == "FILE"
        await lib.set_file_id(asset.asset_id, None)
        cleared = await lib.get(asset.key)
        assert cleared is not None
        assert cleared.telegram_file_id is None
        with pytest.raises(NotFound):
            await lib.set_file_id(ArtAssetId(999_999), "X")

    async def test_bad_keys_raise(self, subject: Subject[ArtLibrary]) -> None:
        for key in (
            "banner:1",
            "species:Monstera",
            "backdrop:0",
            "backdrop:01",
            "ui:empty.nothing",
        ):
            with pytest.raises(ValidationFailed):
                await subject.impl.get(AssetKey(key))

    async def test_disclosure_and_portrait(self, subject: Subject[ArtLibrary]) -> None:
        arrange, lib = _arrange(subject), subject.impl
        assert await lib.disclosure() == DISCLOSURE
        assert await lib.disclosure(lang=Language.uk) == DISCLOSURE_TEXT[Language.uk]
        arrange.meta_key(False)
        assert await lib.disclosure() is None
        arrange.meta_key(True)
        arrange.art_on(False)
        assert await lib.disclosure() is None
        assert (await lib.usage()).portrait_available is False

    async def test_verify_store_reports_a_missing_file(self, subject: Subject[ArtLibrary]) -> None:
        arrange, lib = _arrange(subject), subject.impl
        report = await _generate(subject)
        ok = await lib.verify_store()
        assert ok.ok is True
        assert ok.checked == len(report.generated)
        gone = report.generated[0]
        arrange.delete_file(gone.asset_id)
        bad = await lib.verify_store()
        assert bad.ok is False
        assert [(p.asset_id, p.problem) for p in bad.problems] == [(gone.asset_id, "missing")]
