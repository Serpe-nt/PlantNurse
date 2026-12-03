"""Turns domain errors into the JSON bodies of web-api.md section 7. The only place that does."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from plantnurse.domain.errors import (
    Conflict,
    NotAvailable,
    NotFound,
    PermissionDenied,
    Refused,
    ValidationFailed,
)
from plantnurse.web.auth import AuthError
from plantnurse.web.deps import NotAMember
from plantnurse.web.rate_limit import RateLimited


def _json(
    status: int, body: dict[str, Any], headers: Mapping[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers=headers)


def field_path(loc: tuple[Any, ...]) -> str:
    """The error location without its first element (body, query, path), joined with dots."""
    return ".".join(str(part) for part in loc[1:])


async def _auth(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, AuthError)
    return _json(
        401, {"error": "unauthenticated", "reason": exc.reason}, {"WWW-Authenticate": "tma"}
    )


async def _not_a_member(_: Request, exc: Exception) -> Response:
    return _json(403, {"error": "not_a_member"})


async def _denied(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, PermissionDenied)
    return _json(403, {"error": "permission_denied", "operation": exc.operation})


async def _not_found(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, NotFound)
    return _json(404, {"error": "not_found", "entity": exc.entity, "id": jsonable_encoder(exc.id)})


async def _conflict(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, Conflict)
    return _json(
        409, {"error": "conflict", "reason": exc.reason, "current": jsonable_encoder(exc.current)}
    )


async def _refused(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, Refused)
    return _json(409, {"error": exc.code, "detail": exc.detail})


async def _invalid(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, ValidationFailed)
    return _json(422, {"error": "validation_failed", "field": exc.field, "reason": exc.reason})


async def _request_invalid(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, RequestValidationError)
    first = exc.errors()[0]
    return _json(
        422,
        {
            "error": "validation_failed",
            "field": field_path(tuple(first["loc"])),
            "reason": first["type"],
        },
    )


async def _unavailable(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, NotAvailable)
    return _json(503, {"error": "not_available", "reason": exc.reason.value})


async def _limited(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, RateLimited)
    return _json(
        429,
        {"error": "rate_limited", "retry_after_s": exc.retry_after_s},
        {"Retry-After": str(exc.retry_after_s)},
    )


async def _http(request: Request, exc: Exception) -> Response:
    assert isinstance(exc, StarletteHTTPException)
    if request.url.path.startswith("/api/"):
        if exc.status_code == 404:
            return _json(404, {"error": "not_found", "entity": "route", "id": None})
        if exc.status_code == 405:
            return _json(405, {"error": "method_not_allowed"}, exc.headers)
    return await http_exception_handler(request, exc)


def internal_error() -> Response:
    return _json(500, {"error": "internal"})


def install_errors(app: FastAPI) -> None:
    for exc_type, handler in (
        (AuthError, _auth),
        (NotAMember, _not_a_member),
        (PermissionDenied, _denied),
        (NotFound, _not_found),
        (Conflict, _conflict),
        (Refused, _refused),
        (ValidationFailed, _invalid),
        (RequestValidationError, _request_invalid),
        (NotAvailable, _unavailable),
        (RateLimited, _limited),
        (StarletteHTTPException, _http),
    ):
        app.add_exception_handler(exc_type, handler)
