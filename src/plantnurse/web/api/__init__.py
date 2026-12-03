"""Router discovery (web-api.md section 1.1): every module here with a module-level APIRouter."""

from __future__ import annotations

import importlib
import pkgutil

from fastapi import APIRouter


def discover_routers() -> tuple[APIRouter, ...]:
    """The `router` of every module in this package that has one, in sorted module-name order."""
    found: list[APIRouter] = []
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda i: i.name):
        router = getattr(importlib.import_module(f"{__name__}.{info.name}"), "router", None)
        if isinstance(router, APIRouter):
            found.append(router)
    return tuple(found)
