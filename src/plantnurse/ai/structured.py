"""Wire schemas for structured outputs, the schema walk and the schema hash (ai-routes.md 3.4)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel

from plantnurse.ai.errors import SchemaError
from plantnurse.domain.canonical import content_hash

# Constraints structured outputs do not support (the SDK would strip them and then fail validation).
FORBIDDEN_KEYS = frozenset(
    {
        "minLength",
        "maxLength",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minItems",
        "maxItems",
        "uniqueItems",
        "minProperties",
        "maxProperties",
    }
)
_REF_PREFIX = "#/$defs/"


def wire_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The JSON schema sent for `model`: every object closed (`additionalProperties: false`), every
    property required, no defaults, no titles. Optional values stay `anyOf [T, null]`."""
    schema = model.model_json_schema(mode="validation")
    _normalise(schema)
    return schema


def _normalise(node: Any) -> None:
    if isinstance(node, list):
        for item in node:
            _normalise(item)
        return
    if not isinstance(node, dict):
        return
    node.pop("default", None)
    node.pop("title", None)
    properties = node.get("properties")
    if isinstance(properties, dict):
        node["additionalProperties"] = False
        node["required"] = list(properties)
        for sub in properties.values():
            _normalise(sub)
    elif node.get("type") == "object":
        node["additionalProperties"] = False
        node.setdefault("properties", {})
        node["required"] = []
    for key, value in node.items():
        if key not in ("properties", "enum", "const", "required"):
            _normalise(value)


def _nodes(schema: Any) -> Iterator[dict[str, Any]]:
    """Every schema node (not property names)."""
    if isinstance(schema, list):
        for item in schema:
            yield from _nodes(item)
    elif isinstance(schema, dict):
        yield schema
        for key, value in schema.items():
            if key in ("properties", "$defs"):
                for sub in value.values():
                    yield from _nodes(sub)
            elif key not in ("enum", "const", "required"):
                yield from _nodes(value)


def _refs(node: Any) -> set[str]:
    return {
        n["$ref"][len(_REF_PREFIX) :]
        for n in _nodes(node)
        if isinstance(n.get("$ref"), str) and n["$ref"].startswith(_REF_PREFIX)
    }


def check_schema(schema: dict[str, Any]) -> None:
    """Raise SchemaError for any unsupported limit or any recursive reference."""
    for node in _nodes(schema):
        bad = FORBIDDEN_KEYS.intersection(node)
        if bad:
            raise SchemaError(f"schema carries unsupported keyword {sorted(bad)[0]}")
    defs = schema.get("$defs", {})
    graph = {name: _refs(body) for name, body in defs.items()}
    unresolved = _refs({k: v for k, v in schema.items() if k != "$defs"}) - set(graph)
    if unresolved:
        raise SchemaError("schema refers to an undefined definition")

    visiting: set[str] = set()
    done: set[str] = set()

    def visit(name: str) -> None:
        if name in done:
            return
        if name in visiting:
            raise SchemaError("schema is recursive")
        visiting.add(name)
        for ref in graph.get(name, ()):
            visit(ref)
        visiting.discard(name)
        done.add(name)

    for name in graph:
        visit(name)
    if "$ref" in schema and schema["$ref"] == "#":
        raise SchemaError("schema is recursive")


def schema_hash(schema: dict[str, Any]) -> str:
    """SHA-256 of the canonical JSON (sorted keys) of the schema actually sent."""
    return content_hash(schema)
