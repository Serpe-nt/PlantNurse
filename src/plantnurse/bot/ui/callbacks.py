"""Callback data: the core forms (bot-framework.md section 5 rule 7) and the screen-open packing.

Payloads carry identifiers, page numbers and enum codes, never a position in a list or any text.
"""

from __future__ import annotations

import types
from enum import StrEnum
from typing import Annotated, Any, Final, Union, get_args, get_origin

from aiogram.filters.callback_data import CallbackData
from pydantic import Field

from plantnurse.domain.bot_framework import (
    BotRegistry,
    Button,
    ButtonIntent,
    ScreenParams,
)
from plantnurse.domain.errors import NotFound, ValidationFailed

OPEN_PREFIX: Final = "cgo"
BACK_DATA: Final = "cbk"
NOOP_DATA: Final = "cnp"
UNAVAILABLE_PREFIX: Final = "cun"


class BackCallback(CallbackData, prefix="cbk"):
    """Back one entry on the back stack."""


class NoopCallback(CallbackData, prefix="cnp"):
    """The page indicator: does nothing."""


class UnavailableCallback(CallbackData, prefix="cun"):
    """A tap on an unavailable button (the framework redraws with its reason)."""

    key: Annotated[str, Field(max_length=16)]


def _base(annotation: Any) -> Any:
    """Strip Optional, Annotated and NewType down to the packable type."""
    if get_origin(annotation) in (Union, types.UnionType):
        rest = [a for a in get_args(annotation) if a is not type(None)]
        annotation = rest[0] if len(rest) == 1 else annotation
    if get_origin(annotation) is Annotated:
        annotation = get_args(annotation)[0]
    return getattr(annotation, "__supertype__", annotation)


def _pack_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value.value) if isinstance(value, StrEnum) else str(value)


def _unpack_value(raw: str, annotation: Any, optional: bool) -> Any:
    if raw == "" and optional:
        return None
    base = _base(annotation)
    if base is bool:
        if raw not in ("0", "1"):
            raise ValueError("bad bool")
        return raw == "1"
    if base is int:
        return int(raw)
    if isinstance(base, type) and issubclass(base, StrEnum):
        return base(raw)
    return raw


def pack_screen(code: str, params: ScreenParams) -> str:
    """cgo:<code>[:<v>...]: the params' fields in declaration order, trailing defaults omitted."""
    model = type(params)
    values = [getattr(params, name) for name in model.model_fields]
    defaults = [info.get_default(call_default_factory=True) for info in model.model_fields.values()]
    while (
        values and not model.model_fields[list(model.model_fields)[len(values) - 1]].is_required()
    ):
        if values[-1] != defaults[len(values) - 1]:
            break
        values.pop()
    return ":".join([OPEN_PREFIX, code, *(_pack_value(v) for v in values)])


def unpack_screen_params(model: type[ScreenParams], raw: list[str]) -> ScreenParams:
    """The params a cgo payload carries; ValueError for anything that does not fit."""
    fields = list(model.model_fields.items())
    if len(raw) > len(fields):
        raise ValueError("too many values")
    data: dict[str, Any] = {}
    for (name, info), value in zip(fields, raw, strict=False):
        optional = info.annotation is not None and type(None) in get_args(info.annotation)
        data[name] = _unpack_value(value, info.annotation, optional)
    try:
        return model.model_validate(data)
    except Exception as exc:  # pydantic's error carries values; keep only that it did not fit
        raise ValueError("params do not validate") from exc


def screen_callback(registry: BotRegistry, name: str, params: ScreenParams | None = None) -> str:
    screen = registry.screen(name)
    if screen is None:
        raise NotFound(entity="screen", id=name)
    if params is None:
        params = screen.params_model()
    if not isinstance(params, screen.params_model):
        raise ValidationFailed(field="params", reason="wrong_params_model")
    return pack_screen(screen.code, params)


def screen_button(
    registry: BotRegistry,
    label: str,
    name: str,
    params: ScreenParams | None = None,
    *,
    intent: ButtonIntent = ButtonIntent.neutral,
) -> Button:
    return Button(label=label, intent=intent, callback_data=screen_callback(registry, name, params))
