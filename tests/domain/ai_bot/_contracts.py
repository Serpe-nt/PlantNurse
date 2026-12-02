"""Reads the two contract files this task mirrors."""

from __future__ import annotations

import ast
import re
import textwrap
from pathlib import Path

CONTRACTS = Path(__file__).resolve().parents[3] / "docs" / "contracts"
MODULES = {
    "ai-routes.md": "plantnurse.domain.ai",
    "bot-framework.md": "plantnurse.domain.bot_framework",
}
# Declared in the contract files but built elsewhere (the contract names their home).
NOT_HERE = {
    "ai-routes.md": {"ModelCheck", "ReferenceCount", "ReferenceReport"},  # ai.probe, ai.reference
    "bot-framework.md": {
        "SendState",  # plantnurse.bot.ui.out and the rest of section 9: T13's code
        "SendResult",
        "EditOutcome",
        "SentRecord",
        "TelegramOut",
        "Navigator",
        "Page",
        "AlbumCollector",
        "RecordedMessage",  # section 16: T04's recording transport
        "RecordingSession",
    },
}
# Module-level names the contract assigns and the module must define.
ASSIGNED = {
    "ai-routes.md": [
        "AiFailureKind",
        "ProfileFlagCode",
        "InconclusiveReason",
        "AiErrorKind",
        "ChatEvent",
        "RouterOutcome",
    ],
    "bot-framework.md": ["CardImageProvider", "StartScreenResolver", "BOT_COMMANDS"],
}
_BLOCK = re.compile(r"```python\n(.*?)```", re.S)
_HEADING = re.compile(r"^## Protocol: (\w+)\s*$", re.M)


def text(name: str) -> str:
    return (CONTRACTS / name).read_text(encoding="utf-8")


def blocks(name: str) -> list[ast.Module]:
    """Every Python block of the contract, parsed (a block that does not parse fails the test)."""
    return [ast.parse(textwrap.dedent(code)) for code in _BLOCK.findall(text(name))]


def classes(name: str) -> dict[str, ast.ClassDef]:
    return {
        node.name: node
        for tree in blocks(name)
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name not in NOT_HERE.get(name, set())
    }


def protocol_headings(name: str) -> list[str]:
    return _HEADING.findall(text(name))


def base_names(node: ast.ClassDef) -> list[str]:
    """Base class names, with the subscript of Protocol[E] and Generic[P] dropped."""
    out = []
    for b in node.bases:
        target = b.value if isinstance(b, ast.Subscript) else b
        out.append(ast.unparse(target))
    return out


def is_protocol(node: ast.ClassDef) -> bool:
    return "Protocol" in base_names(node)


def methods(node: ast.ClassDef) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [n for n in node.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]


def fields(node: ast.ClassDef) -> list[str]:
    return [
        n.target.id
        for n in node.body
        if isinstance(n, ast.AnnAssign)
        and isinstance(n.target, ast.Name)
        and not ast.unparse(n.annotation).startswith("ClassVar")
    ]


def section(name: str, start: str, end: str) -> str:
    body = text(name)
    a = body.index(start)
    return body[a : body.index(end, a)]
