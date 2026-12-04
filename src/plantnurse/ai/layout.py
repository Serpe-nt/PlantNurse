"""The request assembler: one function builds the system blocks and the messages of every request.

ai-routes.md 3.1 and 3.2. Shape:

    system:   [A] shared instructions + [R] the route's prompt        <- the one explicit breakpoint
    messages: user:   [B] dossier + [S] summary + images + the input
              system: [G] today's facts and the guarded advice          (operator channel)
              ...     chat only: later turns, appended and never rewritten

Nothing here rewrites an earlier part of a live session; chat callers pass the stored snapshot (B, S, the
opening input) and the earlier turns as given. The date guard runs on A, R and B.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Any, Literal

from plantnurse.ai import dateguard
from plantnurse.ai.errors import LayoutError
from plantnurse.domain.ai import RouteSpec
from plantnurse.domain.enums import CachePolicy

Body = dict[str, Any]


@dataclass(frozen=True)
class PromptText:
    """A prompt file: its version (the file stem, such as `shared_v1`) and its text."""

    version: str
    text: str


@dataclass(frozen=True)
class Image:
    """The exact stored bytes of a photo copy; never re-encoded."""

    media_type: str
    data: bytes


@dataclass(frozen=True)
class Turn:
    """A later message of a chat session: replayed assistant turns are text only."""

    role: Literal["user", "assistant", "system"]
    text: str
    images: tuple[
        Image, ...
    ] = ()  # user turns only: the stored copies of a photo sent with the turn


@dataclass(frozen=True)
class Parts:
    dossier: str | None = None  # B, already fenced and date-guarded text
    summary: str | None = None  # S
    images: tuple[Image, ...] = ()
    input_text: str = ""  # the (fenced) input of the first user message
    guard: str | None = None  # G, a system message right after the first user message
    later: tuple[Turn, ...] = ()  # chat: the turns after the opening exchange, in order
    allow: tuple[str, ...] = ()  # stable facts the date guard lets through in A, R and B


_PROMPT_DIR = resources.files("plantnurse.ai") / "prompts"
_VERSIONED = re.compile(r"^(?P<name>.+)_v(?P<n>\d+)\.md$")


@cache
def load_prompt(stem: str) -> PromptText:
    """`prompts/<stem>.md`, for example `load_prompt("shared_v1")`."""
    path = _PROMPT_DIR / f"{stem}.md"
    if not path.is_file():
        raise LayoutError(f"prompt file {stem}.md does not exist")
    return PromptText(stem, path.read_text(encoding="utf-8"))


def latest_prompt(name: str) -> PromptText:
    """The highest version of `prompts/<name>_v<N>.md`."""
    best = -1
    for entry in _PROMPT_DIR.iterdir():
        m = _VERSIONED.match(entry.name)
        if m and m["name"] == name:
            best = max(best, int(m["n"]))
    if best < 0:
        raise LayoutError(f"no prompt file for {name}")
    return load_prompt(f"{name}_v{best}")


def check_messages(messages: Sequence[Body]) -> None:
    """A system message must follow a user message and be last or be followed by an assistant message;
    the first message is a user message; the last is never an assistant message (no prefill)."""
    if not messages:
        raise LayoutError("a request needs at least one message")
    if messages[0]["role"] != "user":
        raise LayoutError("the first message must be a user message")
    if messages[-1]["role"] == "assistant":
        raise LayoutError("the last message must not be an assistant message")
    for i, message in enumerate(messages):
        if message["role"] != "system":
            continue
        if messages[i - 1]["role"] != "user":
            raise LayoutError("a system message must immediately follow a user message")
        if i + 1 < len(messages) and messages[i + 1]["role"] != "assistant":
            raise LayoutError(
                "a system message must be last or be followed by an assistant message"
            )
        if not isinstance(message["content"], str) or not message["content"]:
            raise LayoutError("a system message is non-empty text")


def _text(text: str) -> Body:
    return {"type": "text", "text": text}


def _image(image: Image) -> Body:
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": image.media_type,
            "data": base64.standard_b64encode(image.data).decode("ascii"),
        },
    }


def build_messages(spec: RouteSpec, parts: Parts) -> list[Body]:
    if parts.images and spec.image_cap is None:
        raise LayoutError(f"route {spec.route.value} takes no images")
    first: list[Body] = []
    if parts.dossier:
        first.append(_text(parts.dossier))
    if parts.summary:
        first.append(_text(parts.summary))
    first.extend(_image(image) for image in parts.images)
    if parts.input_text:
        first.append(_text(parts.input_text))
    if not first:
        raise LayoutError("the first user message is empty")
    messages: list[Body] = [{"role": "user", "content": first}]
    if parts.guard:
        messages.append({"role": "system", "content": parts.guard})
    for turn in parts.later:
        if turn.role == "system":
            messages.append({"role": "system", "content": turn.text})
        else:
            if turn.images and (turn.role != "user" or spec.image_cap is None):
                raise LayoutError("only user turns of an image route carry images")
            messages.append(
                {"role": turn.role, "content": [*map(_image, turn.images), _text(turn.text)]}
            )
    check_messages(messages)
    return messages


def build_system(spec: RouteSpec, a: PromptText, r: PromptText) -> list[Body]:
    """Exactly two text blocks, A then R; the marker (when the policy has one) is on R only."""
    r_block = _text(r.text)
    if spec.cache_policy is CachePolicy.system_5m:
        r_block["cache_control"] = {"type": "ephemeral"}
    elif spec.cache_policy is CachePolicy.system_1h_tail_1h:
        r_block["cache_control"] = {"type": "ephemeral", "ttl": "1h"}
    return [_text(a.text), r_block]


def build_request(spec: RouteSpec, a: PromptText, r: PromptText, parts: Parts) -> Body:
    """`system`, `messages` and, for the chat policy, the top-level automatic `cache_control`."""
    dateguard.check("A", a.text, parts.allow)
    dateguard.check("R", r.text, parts.allow)
    if parts.dossier:
        dateguard.check("B", parts.dossier, parts.allow)
    body: Body = {
        "system": build_system(spec, a, r),
        "messages": build_messages(spec, parts),
    }
    if spec.cache_policy is CachePolicy.system_1h_tail_1h:
        body["cache_control"] = {"type": "ephemeral", "ttl": "1h"}
    return body
