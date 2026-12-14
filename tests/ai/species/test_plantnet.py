"""Pl@ntNet, the optional second source (acceptance 5): no key or switch off sends nothing, the switch is
read at dispatch, answers are parsed and merged by genus. The HTTP layer is a mock transport; the unit
suite runs with sockets blocked, so any real request would fail the test."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable

import httpx
import pytest

from plantnurse.ai.identify import Identifier, merge_plantnet
from plantnurse.ai.layout import Image
from plantnurse.ai.plantnet import PlantNet, PlantNetHit
from plantnurse.domain.ai import IdentificationCandidate
from plantnurse.domain.ids import SpeciesKey
from tests.ai.species.conftest import Album
from tests.fakes.claude_client import FakeClaudeClient, ok
from tests.fakes.factories_edges import identify_output
from tests.fakes.plugin_core import FakeWorld

IMAGES = (Image("image/jpeg", b"jpeg-one"), Image("image/png", b"png-two"))


def answer(*species: tuple[str, str, float]) -> dict[str, object]:
    return {
        "results": [
            {
                "score": score,
                "species": {
                    "scientificNameWithoutAuthor": name,
                    "genus": {"scientificNameWithoutAuthor": genus},
                    "commonNames": ["Common " + genus],
                },
            }
            for name, genus, score in species
        ]
    }


class Switch:
    def __init__(self, on: bool = True) -> None:
        self.on = on
        self.reads = 0

    async def __call__(self) -> bool:
        self.reads += 1
        return self.on


class Server:
    def __init__(self, status: int = 200, body: object | None = None) -> None:
        self.status = status
        self.body = body if body is not None else answer(("Ficus lyrata", "Ficus", 0.8))
        self.requests: list[httpx.Request] = []
        self.gate: asyncio.Event | None = None

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.gate is not None:
            await self.gate.wait()
        return httpx.Response(self.status, json=self.body)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)


def client(
    server: Server, switch: Switch, key: str | None = "k-test", **options: object
) -> PlantNet:
    return PlantNet(
        api_key=lambda: key,
        enabled=switch,
        transport=server.transport(),
        **options,  # type: ignore[arg-type]
    )


async def test_no_key_makes_no_request() -> None:
    server, switch = Server(), Switch()
    assert await client(server, switch, key=None).identify(IMAGES) is None
    assert await client(server, switch, key="").identify(IMAGES) is None
    assert server.requests == []


async def test_a_key_with_the_switch_off_makes_no_request() -> None:
    server, switch = Server(), Switch(on=False)
    assert await client(server, switch).identify(IMAGES) is None
    assert server.requests == [] and switch.reads == 1


async def test_a_request_queued_while_on_and_dispatched_after_off_is_not_sent() -> None:
    server, switch = Server(), Switch(on=True)
    server.gate = asyncio.Event()
    plantnet = client(server, switch, concurrency=1)
    first = asyncio.create_task(plantnet.identify(IMAGES))
    await asyncio.sleep(0.05)  # the first request holds the only slot, waiting on the server
    second = asyncio.create_task(
        plantnet.identify(IMAGES)
    )  # queued behind it: the switch is on now
    await asyncio.sleep(0.05)
    assert len(server.requests) == 1 and not second.done()
    switch.on = False  # the household turns it off while the second waits
    server.gate.set()
    assert await first is not None
    assert await second is None
    assert len(server.requests) == 1  # the queued one never left


async def test_the_request_carries_every_image_the_key_and_the_organs() -> None:
    server, switch = Server(), Switch()
    hits = await client(server, switch).identify(IMAGES)
    (request,) = server.requests
    assert request.method == "POST" and request.url.path == "/v2/identify/all"
    assert request.url.params["api-key"] == "k-test" and request.url.params["nb-results"] == "3"
    body = request.content
    assert b"jpeg-one" in body and b"png-two" in body and body.count(b'name="images"') == 2
    assert body.count(b'name="organs"') == 2 and body.count(b"auto") >= 2
    assert hits == (
        PlantNetHit(
            scientific_name="Ficus lyrata", genus="Ficus", common_name="Common Ficus", score=0.8
        ),
    )


async def test_hits_are_sorted_clamped_and_blank_names_dropped() -> None:
    body = answer(("A a", "A", 0.2), ("B b", "B", 1.7), ("", "C", 0.9))
    hits = await client(Server(body=body), Switch()).identify(IMAGES)
    assert hits is not None and [(h.scientific_name, h.score) for h in hits] == [
        ("B b", 1.0),
        ("A a", 0.2),
    ]


async def test_404_is_consulted_with_nothing_found_and_other_failures_are_not_consulted() -> None:
    assert await client(Server(status=404), Switch()).identify(IMAGES) == ()
    for status in (400, 401, 429, 500):
        assert await client(Server(status=status), Switch()).identify(IMAGES) is None
    assert await client(Server(body=["not", "an", "object"]), Switch()).identify(IMAGES) is None


async def test_a_transport_error_is_not_consulted_and_the_key_is_not_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    plantnet = PlantNet(
        api_key=lambda: "k-secret", enabled=Switch(), transport=httpx.MockTransport(boom)
    )
    with caplog.at_level("DEBUG"):
        assert await plantnet.identify(IMAGES) is None
    assert "k-secret" not in caplog.text
    assert [getattr(r, "error_type", None) for r in caplog.records] == ["ConnectError"]


async def test_a_call_that_never_finishes_ends_at_the_bound_and_is_not_consulted(
    caplog: pytest.LogCaptureFixture,
) -> None:
    server = Server()
    server.gate = asyncio.Event()  # never set
    plantnet = client(server, Switch(), timeout_s=0.05)
    with caplog.at_level("DEBUG"):
        assert await asyncio.wait_for(plantnet.identify(IMAGES), 5) is None
    assert len(server.requests) == 1
    assert [getattr(r, "error_type", None) for r in caplog.records] == ["TimeoutError"]


async def test_the_bound_covers_the_wait_for_a_slot_too() -> None:
    server = Server()
    server.gate = asyncio.Event()  # never set: two calls hold both slots
    plantnet = client(server, Switch(), timeout_s=0.5)
    hung = [asyncio.create_task(plantnet.identify(IMAGES)) for _ in range(2)]
    await asyncio.sleep(0.05)  # both are in flight
    loop = asyncio.get_running_loop()
    started = loop.time()
    assert await asyncio.wait_for(plantnet.identify(IMAGES), 5) is None  # queued behind them
    elapsed = loop.time() - started
    # one bound from its own start (0.5); slot wait then own bound gave at least 0.95. Timers only
    # run late under load, so the old code stays above the limit and the new code has 0.4 s to spare.
    assert elapsed < 0.9
    assert [await t for t in hung] == [None, None]


def cand(name: str, confidence: float, source: str = "claude") -> IdentificationCandidate:
    return IdentificationCandidate(
        species_key=SpeciesKey(name.lower()),
        scientific_name=name,
        genus=name.split()[0],
        common_name=None,
        confidence=confidence,
        features_seen=(),
        look_alikes=(),
        source=source,
    )


def hit(name: str, score: float) -> tuple[PlantNetHit, SpeciesKey]:
    return PlantNetHit(
        scientific_name=name, genus=name.split()[0], common_name=None, score=score
    ), SpeciesKey(name.lower())


def test_merge_marks_agreement_and_adds_a_genus_only_plantnet_names() -> None:
    merged = merge_plantnet(
        [cand("Ficus lyrata", 0.9), cand("Monstera deliciosa", 0.3)],
        [hit("Ficus benjamina", 0.7), hit("Pilea peperomioides", 0.6), hit("Hoya carnosa", 0.05)],
    )
    assert [(c.scientific_name, c.source) for c in merged] == [
        ("Ficus lyrata", "both"),  # same genus: agreement
        ("Monstera deliciosa", "claude"),
        ("Pilea peperomioides", "plantnet"),  # Pl@ntNet-only come after every Claude candidate
    ]
    assert merged[2].confidence == 0.6  # Hoya at 0.05 is below MIN_SCORE and left out


def test_a_weak_hit_of_the_same_genus_is_not_agreement_a_strong_one_is() -> None:
    weak = merge_plantnet(
        [cand("Ficus lyrata", 0.9)], [hit("Pilea peperomioides", 0.8), hit("Ficus benjamina", 0.02)]
    )
    assert [(c.scientific_name, c.source) for c in weak] == [
        ("Ficus lyrata", "claude"),
        ("Pilea peperomioides", "plantnet"),
    ]
    strong = merge_plantnet([cand("Ficus lyrata", 0.9)], [hit("Ficus benjamina", 0.7)])
    assert [c.source for c in strong] == ["both"]


def test_plantnet_only_candidates_follow_claudes_ordered_by_their_own_score() -> None:
    merged = merge_plantnet(
        [cand("Ficus lyrata", 0.45)], [hit("Pilea peperomioides", 0.55), hit("Hoya carnosa", 0.6)]
    )
    assert [(c.scientific_name, c.source) for c in merged] == [
        ("Ficus lyrata", "claude"),
        ("Hoya carnosa", "plantnet"),
        ("Pilea peperomioides", "plantnet"),
    ]


def test_merge_keeps_three_at_most() -> None:
    merged = merge_plantnet(
        [cand("A a", 0.9), cand("B b", 0.8)], [hit("C c", 0.7), hit("D d", 0.6), hit("E e", 0.5)]
    )
    assert len(merged) == 3


async def test_the_identifier_consults_plantnet_after_a_claude_candidate_and_does_not_cache_it(
    make_identifier: Callable[..., Identifier],
    album: Album,
    fake: FakeClaudeClient,
    fake_services: FakeWorld,
) -> None:
    server, switch = Server(body=answer(("Pilea peperomioides", "Pilea", 0.6))), Switch()
    identifier = make_identifier(plantnet=client(server, switch))
    a = await album.add((1, 2, 3))
    admin = await fake_services.admin()
    fake.script("identify", ok(identify_output(0.9, names=["Ficus lyrata"])))
    first = await identifier.identify((a,), admin)
    assert first.plantnet_consulted is True and len(server.requests) == 1
    assert [(c.scientific_name, c.source) for c in first.candidates] == [
        ("Ficus lyrata", "claude"),
        ("Pilea peperomioides", "plantnet"),
    ]
    body = server.requests[0].content
    assert (await album.stored(a)).data in body  # the stored 1568 copy, byte for byte
    switch.on = False  # the cached Claude answer is served again; Pl@ntNet is not asked
    second = await identifier.identify((a,), admin)
    assert second.from_cache is True and second.plantnet_consulted is False
    assert [c.source for c in second.candidates] == ["claude"] and len(server.requests) == 1
    assert fake.calls("identify") == 1
    assert json.dumps(first.model_dump(mode="json"))  # serialisable


async def test_a_hung_plantnet_still_returns_claudes_candidates(
    make_identifier: Callable[..., Identifier],
    album: Album,
    fake: FakeClaudeClient,
    fake_services: FakeWorld,
) -> None:
    server = Server()
    server.gate = asyncio.Event()  # never set
    identifier = make_identifier(plantnet=client(server, Switch(), timeout_s=0.05))
    a = await album.add((1, 2, 3))
    fake.script("identify", ok(identify_output(0.9, names=["Ficus lyrata"])))
    result = await asyncio.wait_for(identifier.identify((a,), await fake_services.admin()), 5)
    assert result.outcome == "identified" and result.plantnet_consulted is False
    assert [(c.scientific_name, c.source) for c in result.candidates] == [
        ("Ficus lyrata", "claude")
    ]


async def test_claudes_candidates_out_of_order_are_sorted_by_the_clamp_with_and_without_plantnet(
    make_identifier: Callable[..., Identifier],
    album: Album,
    fake: FakeClaudeClient,
    fake_services: FakeWorld,
) -> None:
    admin = await fake_services.admin()
    names = ["Ficus lyrata", "Hoya carnosa", "Monstera deliciosa"]
    for plantnet, photo in (
        (None, (1, 2, 3)),
        (client(Server(body=answer(("Pilea peperomioides", "Pilea", 0.9))), Switch()), (4, 5, 6)),
    ):
        identifier = make_identifier(plantnet=plantnet)
        a = await album.add(photo)
        fake.script("identify", ok(identify_output(0.3, 0.8, 0.5, names=names)))
        result = await identifier.identify((a,), admin)
        claude = [c for c in result.candidates if c.source == "claude"]
        assert [c.scientific_name for c in claude] == [
            "Hoya carnosa",
            "Monstera deliciosa",
            "Ficus lyrata",
        ][: len(claude)]
        assert [c.confidence for c in claude] == sorted(
            (c.confidence for c in claude), reverse=True
        )
        assert len(result.candidates) <= 3


async def test_plantnet_is_not_asked_when_claude_named_nothing(
    make_identifier: Callable[..., Identifier],
    album: Album,
    fake: FakeClaudeClient,
    fake_services: FakeWorld,
) -> None:
    server = Server()
    identifier = make_identifier(plantnet=client(server, Switch()))
    a = await album.add()
    fake.script("identify", ok(identify_output()))
    result = await identifier.identify((a,), await fake_services.admin())
    assert result.outcome == "unknown" and result.plantnet_consulted is False
    assert server.requests == []
