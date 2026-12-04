"""What a request holds, block by block: A, R, B, S, G and the tail (ai-routes.md 3.1)."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any

CHARS_PER_TOKEN = 4  # estimate: the English prose of the prompts and the dossier


def tokens(text: str) -> int:
    """An estimate (characters over four, rounded up); the live pack measures the real count."""
    return -(-len(text) // CHARS_PER_TOKEN)


@dataclass(frozen=True)
class Blocks:
    a: str
    r: str
    b: str | None  # the dossier, when the route sends one
    s: str | None  # the rolling summary, when there is one
    g: str | None  # the system message after the first user message
    tail: tuple[str, ...]  # what comes after the first message: later turns (text)
    input: str  # the first message's own input text (the last text block)
    images: int


def split(body: dict[str, Any]) -> Blocks:
    system = body["system"]
    messages = body["messages"]
    first = messages[0]["content"]
    content = [{"type": "text", "text": first}] if isinstance(first, str) else first
    texts = [b["text"] for b in content if b["type"] == "text"]
    b = texts[0] if texts and texts[0].startswith("Plant: ") else None
    middle = texts[1:-1] if b else texts[:-1]
    s = middle[0] if middle else None
    g = next((m["content"] for m in messages[1:] if m["role"] == "system"), None)
    later = tuple(
        m["content"] if isinstance(m["content"], str) else json.dumps(m["content"], sort_keys=True)
        for m in messages[1:]
        if m["role"] != "system"
    )
    return Blocks(
        a=system[0]["text"],
        r=system[1]["text"],
        b=b,
        s=s,
        g=g,
        tail=later,
        input=texts[-1] if texts else "",
        images=sum(1 for blk in content if blk["type"] == "image"),
    )


def masked(body: dict[str, Any]) -> dict[str, Any]:
    """The body with every image's bytes replaced by a marker (JPEG bytes vary with the encoder)."""
    out = copy.deepcopy(body)

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "base64" and "data" in node:
                node["data"] = "<image bytes>"
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(out)
    return out
