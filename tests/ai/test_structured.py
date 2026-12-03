"""Acceptance 7 (schema half): the schema walk, wire schemas and the hash."""

from __future__ import annotations

from typing import Literal

import pytest
from pydantic import BaseModel, Field

from plantnurse.ai.errors import SchemaError
from plantnurse.ai.routes import ROUTES
from plantnurse.ai.structured import check_schema, schema_hash, wire_schema
from plantnurse.domain import ai as domain_ai
from plantnurse.domain.enums import Route
from tests.ai.stubs import StubOut


class Inner(BaseModel):
    kind: Literal["a", "b"]
    note: str | None = None


class Outer(BaseModel):
    items: tuple[Inner, ...]
    best: Inner | None = None
    title: str = "x"  # a property named like a keyword the normaliser strips elsewhere


def test_stub_schema_is_closed_required_and_limitless() -> None:
    schema = wire_schema(StubOut)
    check_schema(schema)
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["answer", "score", "tags"]


def test_optional_values_stay_nullable_and_every_property_is_required() -> None:
    schema = wire_schema(Outer)
    inner = schema["$defs"]["Inner"]
    assert inner["required"] == ["kind", "note"] and inner["additionalProperties"] is False
    assert {"type": "null"} in inner["properties"]["note"]["anyOf"]
    assert "default" not in inner["properties"]["note"]
    assert schema["required"] == ["items", "best", "title"]
    assert "title" in schema["properties"]  # a property called title survives
    check_schema(schema)


@pytest.mark.parametrize(
    "key", ["minLength", "maxLength", "minimum", "maximum", "multipleOf", "minItems", "maxItems"]
)
def test_a_schema_with_a_limit_is_rejected(key: str) -> None:
    class Limited(BaseModel):
        a: int = Field(ge=1, le=5)
        b: str = Field(min_length=1, max_length=4)
        c: list[int] = Field(min_length=1, max_length=3)
        d: float = Field(multiple_of=0.5)

    with pytest.raises(SchemaError):
        check_schema(Limited.model_json_schema())
    bare = {"type": "object", "properties": {"x": {"type": "integer", key: 1}}}
    with pytest.raises(SchemaError):
        check_schema(bare)


def test_a_property_named_like_a_limit_is_not_a_limit() -> None:
    check_schema({"type": "object", "properties": {"minimum": {"type": "integer"}}})


def test_recursive_schemas_are_rejected() -> None:
    class Node(BaseModel):
        children: tuple[Node, ...]

    with pytest.raises(SchemaError):
        check_schema(wire_schema(Node))


def test_schema_hash_is_stable_and_depends_on_the_schema() -> None:
    one, two = wire_schema(StubOut), wire_schema(StubOut)
    assert schema_hash(one) == schema_hash(two) and len(schema_hash(one)) == 64
    assert schema_hash(one) != schema_hash(wire_schema(Inner))


@pytest.mark.parametrize(
    "name", sorted({n for spec in ROUTES.values() for n in spec.output_models})
)
def test_every_contract_output_model_has_a_clean_wire_schema(name: str) -> None:
    check_schema(wire_schema(getattr(domain_ai, name)))


def test_every_structured_route_names_a_model() -> None:
    for route in Route:
        spec = ROUTES[route]
        assert bool(spec.output_models) == (spec.output == "structured")
