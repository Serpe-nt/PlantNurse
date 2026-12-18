"""QA round 9 Q29, M016.spend.1: art switched off during an attempt makes no second paid call."""

from __future__ import annotations

from tests.art.arrange import ArtWorld, ScriptedProvider


class _SwitchOffDuringFirstCall(ScriptedProvider):
    """The admin switches art off while the first provider call is in flight."""

    def __init__(self, world: ArtWorld) -> None:
        super().__init__()
        self._world = world

    async def generate(
        self, prompt: str, size: tuple[int, int], reference: bytes | None = None
    ) -> bytes:
        if self.calls == 0:
            self._world.arrange.art_on(False)
        return await super().generate(prompt, size, reference)


async def test_output_check_retry_is_not_paid_after_art_is_switched_off(
    world: ArtWorld,
) -> None:
    provider = _SwitchOffDuringFirstCall(world)
    provider.queue.extend(["uniform", "good"])  # the first result fails the output check
    world.service._provider = provider

    report = await world.service.generate_missing(world.admin)

    assert provider.calls == 1
    assert report.generated == ()
