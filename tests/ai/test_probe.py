"""ai/probe.py: check_models answers per model from models.retrieve, never leaking a body."""

from __future__ import annotations

from plantnurse.ai.probe import check_models
from tests.fakes import claude_client as cc
from tests.fakes.claude_client import FakeClaudeClient


async def test_models_are_found() -> None:
    fake = FakeClaudeClient()
    checks = await check_models(fake)  # type: ignore[arg-type]
    assert [(c.model, c.ok, c.detail) for c in checks] == [
        ("claude-sonnet-5-5", True, "found"),
        ("claude-opus-5-5", True, "found"),
    ]
    assert [r.surface for r in fake.requests] == ["models.retrieve", "models.retrieve"]


async def test_an_unreachable_api_is_reported_by_error_type() -> None:
    fake = FakeClaudeClient()
    fake.set_available(False)
    checks = await check_models(fake, ("claude-sonnet-5-5",))  # type: ignore[arg-type]
    assert [(c.ok, c.detail) for c in checks] == [(False, "APIConnectionError")]
    assert cc is not None
