"""QA A1 bug 4: two identical identify requests in flight make one API call (ai-routes.md 5.2 rule 1)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from plantnurse.ai.identify import Identifier
from tests.ai.species.conftest import Album
from tests.fakes.claude_client import FakeClaudeClient, ok
from tests.fakes.factories_edges import identify_output
from tests.fakes.plugin_core import FakeWorld


async def test_two_identical_requests_in_flight_make_one_call(
    make_identifier: Callable[..., Identifier],
    album: Album,
    fake: FakeClaudeClient,
    fake_services: FakeWorld,
) -> None:
    identifier = make_identifier()
    a = await album.add((1, 2, 3))
    admin = await fake_services.admin()
    fake.script("identify", ok(identify_output(0.9)))
    gate = fake.hold("identify")
    first = asyncio.create_task(identifier.identify((a,), admin, "caption"))
    second = asyncio.create_task(identifier.identify((a,), admin, "caption"))
    await asyncio.sleep(0.1)  # both are in: one holds the lock at the API, the other waits for it
    gate.release()
    one, two = await asyncio.gather(first, second)
    assert fake.calls("identify") == 1
    assert sorted((one.from_cache, two.from_cache)) == [False, True]
    assert one.candidates == two.candidates
