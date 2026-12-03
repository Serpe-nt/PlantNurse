"""Acceptance 4 and the layout rules of ai-routes.md 3.1 and 3.2."""

from __future__ import annotations

import base64
import json
from typing import Any

import pytest

from plantnurse.ai import layout
from plantnurse.ai.errors import DateGuardViolation, LayoutError
from plantnurse.ai.layout import Image, Parts, PromptText, Turn, build_request
from plantnurse.ai.routes import ROUTES
from plantnurse.domain.enums import Route
from tests.ai import stubs


def req(route: Route, **changes: Any) -> dict[str, Any]:
    b = stubs.binding(route)
    return build_request(ROUTES[route], b.a, b.r, stubs.parts(route, **changes))


def test_system_is_a_then_r_with_the_marker_on_r_only() -> None:
    system = req(Route.diagnose)["system"]
    assert [b["type"] for b in system] == ["text", "text"]
    assert system[0]["text"] == layout.load_prompt("shared_v1").text
    assert "cache_control" not in system[0]
    assert system[1]["cache_control"] == {"type": "ephemeral"}


def test_chat_has_a_one_hour_marker_and_a_one_hour_tail() -> None:
    request = req(Route.chat)
    assert request["system"][1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert request["cache_control"] == {"type": "ephemeral", "ttl": "1h"}


def test_policy_none_carries_no_marker() -> None:
    request = req(Route.router)
    assert "cache_control" not in json.dumps(request)


def test_first_user_message_order_and_no_empty_blocks() -> None:
    request = req(Route.chat, summary="Summary stub.", dossier="Dossier stub.")
    content = request["messages"][0]["content"]
    assert [b["type"] for b in content] == ["text", "text", "image", "text"]
    assert content[0]["text"] == "Dossier stub." and content[1]["text"] == "Summary stub."
    bare = req(Route.router, input_text="hi")["messages"][0]["content"]
    assert bare == [{"type": "text", "text": "hi"}]


def test_images_are_the_exact_bytes_base64() -> None:
    block = req(Route.diagnose)["messages"][0]["content"][1]
    assert base64.b64decode(block["source"]["data"]) == stubs.PNG
    assert block["source"]["media_type"] == "image/jpeg"


def test_images_on_a_route_without_a_cap_raise() -> None:
    with pytest.raises(LayoutError):
        req(Route.router, images=(Image("image/jpeg", b"x"),))


def test_g_is_a_system_message_right_after_the_first_user_message() -> None:
    messages = req(Route.diagnose)["messages"]
    assert [m["role"] for m in messages] == ["user", "system"]
    assert isinstance(messages[1]["content"], str)


def test_same_plant_different_input_and_g_share_bytes_through_the_system_block() -> None:
    one = req(Route.diagnose, input_text="first", guard="G one")
    two = req(Route.diagnose, input_text="second input", guard="G two, longer")
    assert json.dumps(one["system"], sort_keys=True) == json.dumps(two["system"], sort_keys=True)
    assert one["messages"][0]["content"][0] == two["messages"][0]["content"][0]  # B too


@pytest.mark.parametrize(
    "later",
    [
        (Turn("assistant", "a"), Turn("system", "late"), Turn("user", "u")),  # after an assistant
        (Turn("system", "one"), Turn("system", "two")),  # two in a row
        (Turn("user", "u"), Turn("system", "n"), Turn("user", "u2")),  # followed by a user
        (Turn("assistant", "a"),),  # the last message is an assistant message
    ],
)
def test_misplaced_system_messages_and_prefill_raise(later: tuple[Turn, ...]) -> None:
    with pytest.raises(LayoutError):
        req(Route.chat, later=later)


def test_chat_turns_are_appended_as_text_and_a_trailing_note_is_allowed() -> None:
    later = (Turn("assistant", "earlier answer"), Turn("user", "next"), Turn("system", "moved"))
    messages = req(Route.chat, later=later)["messages"]
    assert [m["role"] for m in messages] == ["user", "system", "assistant", "user", "system"]
    assert messages[2]["content"] == [{"type": "text", "text": "earlier answer"}]


@pytest.mark.parametrize("bad", [[], [{"role": "system", "content": "x"}]])
def test_check_messages_rejects_empty_and_leading_system(bad: list[dict[str, Any]]) -> None:
    with pytest.raises(LayoutError):
        layout.check_messages(bad)


def test_an_empty_first_message_raises() -> None:
    with pytest.raises(LayoutError):
        req(Route.router, input_text="", dossier=None)


def test_date_guard_runs_on_a_r_and_b_but_not_in_fences() -> None:
    spec = ROUTES[Route.diagnose]
    a = layout.load_prompt("shared_v1")
    r = PromptText("r_v1", "# route: diagnose\n\nPlain.")
    with pytest.raises(DateGuardViolation):
        build_request(spec, a, r, Parts(input_text="x", dossier="Last watered 2026-12-01."))
    with pytest.raises(DateGuardViolation):
        build_request(spec, a, PromptText("r_v1", "Check at 07:55."), Parts(input_text="x"))
    ok = Parts(
        input_text="x", dossier='Note <data label="note" source="user">on 2026-12-01 07:55</data>'
    )
    build_request(spec, a, r, ok)
    allowed = Parts(
        input_text="x",
        dossier="new to the home since November 2026",
        allow=("new to the home since November 2026",),
    )
    build_request(spec, a, r, allowed)


def test_prompt_files() -> None:
    a = layout.load_prompt("shared_v1")
    assert a.version == "shared_v1" and len(a.text) > 2_400  # well over 600 tokens
    with pytest.raises(LayoutError):
        layout.latest_prompt("no_such_route")
    with pytest.raises(LayoutError):
        layout.load_prompt("missing_v9")
