"""Section 9 route output models have no limits in their JSON schema (clamps are code)."""

from __future__ import annotations

import ast
from typing import Any

import pytest
from pydantic import BaseModel, Field

from plantnurse.domain import ai
from tests.domain.ai_bot import _contracts as c

FORBIDDEN = {
    "maxLength",
    "minLength",
    "maximum",
    "minimum",
    "exclusiveMaximum",
    "exclusiveMinimum",
    "multipleOf",
    "maxItems",
    "minItems",
    "uniqueItems",
    "minProperties",
    "maxProperties",
}


def _output_model_names() -> list[str]:
    block = c.section("ai-routes.md", "## 9. Route output models", "## 10. Clamps")
    tree = ast.parse(block[block.index("```python") + 10 : block.rindex("```")])
    return [n.name for n in tree.body if isinstance(n, ast.ClassDef)]


def _limits(schema: Any, path: str = "") -> list[str]:
    """Every schema keyword in the tree that sets a limit; property names are not keywords."""
    found: list[str] = []
    if isinstance(schema, dict):
        for key, value in schema.items():
            if key in FORBIDDEN:
                found.append(f"{path}/{key}")
            if key == "properties" and isinstance(value, dict):
                for prop, sub in value.items():
                    found += _limits(sub, f"{path}/properties/{prop}")
            else:
                found += _limits(value, f"{path}/{key}")
    elif isinstance(schema, list):
        for i, item in enumerate(schema):
            found += _limits(item, f"{path}[{i}]")
    return found


def test_the_section_9_models_are_all_found() -> None:
    names = _output_model_names()
    assert len(names) == 16  # 14, plus TranslateItem and TranslateOutput (i18n.md, 2026-12-16)
    assert {"IdentifyOutput", "DecisionOutput", "WeeklyReviewOutput", "ExtraTaskOut"} <= set(names)


@pytest.mark.parametrize("name", _output_model_names())
def test_route_output_schema_has_no_limits(name: str) -> None:
    model = getattr(ai, name)
    assert issubclass(model, BaseModel)
    assert _limits(model.model_json_schema()) == []


def test_the_limit_finder_finds_limits() -> None:
    class Limited(BaseModel):
        n: int = Field(ge=1, le=5)
        s: str = Field(max_length=3)
        xs: list[int] = Field(max_length=2)

    assert len(_limits(Limited.model_json_schema())) == 4
