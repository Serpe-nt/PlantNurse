"""QA8: switching art off mid-run stops the paid provider calls (art.md section 6)."""

from __future__ import annotations

from tests.art.arrange import ArtWorld
from tests.art.conftest import world  # noqa: F401  (fixture import)


async def test_art_switch_off_mid_run_stops_provider(world: ArtWorld) -> None:  # noqa: F811
    w = world
    provider = w.provider
    original = provider.generate

    async def flipping(prompt, size, reference=None):  # type: ignore[no-untyped-def]
        if provider.calls == 2:
            w.arrange.art_on(False)
        return await original(prompt, size, reference)

    provider.generate = flipping  # type: ignore[method-assign]
    report = await w.service.generate_missing(w.admin)
    assert provider.calls <= 3, provider.calls
    assert len(report.generated) + len(report.failed) <= 3
