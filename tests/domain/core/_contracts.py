"""Reads the contract files the T02b modules mirror."""

from __future__ import annotations

import ast
import re
from pathlib import Path

CONTRACTS = Path(__file__).resolve().parents[3] / "docs" / "contracts"
MODULES = {
    "services.md": "plantnurse.domain.services",
    "events.md": "plantnurse.domain.events",
    "engine.md": "plantnurse.domain.engine",
    "nudges.md": "plantnurse.domain.nudges",
    "care-advisor.md": "plantnurse.domain.care_advisor",
}
BLOCK = re.compile(r"```python\n(.*?)```", re.S)
HEADING = re.compile(r"^## Protocol: (\w+)\s*$", re.M)
NEXT_H2 = re.compile(r"^## ", re.M)


def text(name: str) -> str:
    return (CONTRACTS / name).read_text(encoding="utf-8")


def blocks(name: str) -> list[ast.Module]:
    """Every Python block of the contract, parsed (a block that does not parse fails the test)."""
    return [ast.parse(code) for code in BLOCK.findall(text(name))]


def classes(name: str) -> dict[str, ast.ClassDef]:
    return {
        node.name: node
        for tree in blocks(name)
        for node in tree.body
        if isinstance(node, ast.ClassDef)
    }


def protocol_names(name: str) -> list[str]:
    return HEADING.findall(text(name))


def is_protocol(node: ast.ClassDef) -> bool:
    return any(isinstance(b, ast.Name) and b.id == "Protocol" for b in node.bases)


def methods(node: ast.ClassDef) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [n for n in node.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]


def fields(node: ast.ClassDef) -> list[str]:
    return [
        n.target.id
        for n in node.body
        if isinstance(n, ast.AnnAssign)
        and isinstance(n.target, ast.Name)
        and ast.unparse(n.annotation) != "ClassVar[str]"
    ]
