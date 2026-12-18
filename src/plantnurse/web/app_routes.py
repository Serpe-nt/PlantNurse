"""/app/: the built frontend, assets from the retained set, and the SPA fallback (web-api.md section 2)."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response

from plantnurse.web.constants import (
    ASSET_NAME_MAX,
    ASSET_NAME_PATTERN,
    CONTENT_TYPES,
    DEFAULT_CONTENT_TYPE,
)
from plantnurse.web.deps import state_of

router = APIRouter(include_in_schema=False)
_NAME = re.compile(ASSET_NAME_PATTERN)


def _not_found(entity: str) -> Response:
    return JSONResponse({"error": "not_found", "entity": entity, "id": None}, status_code=404)


def _file(path: Path) -> Response:
    return FileResponse(path, media_type=CONTENT_TYPES.get(path.suffix, DEFAULT_CONTENT_TYPE))


def _safe_name(name: str) -> bool:
    return len(name) <= ASSET_NAME_MAX and bool(_NAME.match(name)) and ".." not in name


@router.get("/app")
async def app_root() -> Response:
    return RedirectResponse("/app/", status_code=308)


@router.api_route("/app/{path:path}", methods=["GET", "HEAD"])
async def app_path(path: str, request: Request) -> Response:
    settings = state_of(request).container.settings
    index = settings.webapp_dist_dir / "index.html"
    if not index.is_file():
        return _not_found("webapp")
    if path == "assets" or path.startswith("assets/"):
        name = path.removeprefix("assets/")
        file = settings.webapp_dir / "assets" / name
        if path == "assets" or not _safe_name(name) or not file.is_file():
            return _not_found("asset")
        return _file(file)
    root_file = settings.webapp_dist_dir / path
    if path and _safe_name(path) and root_file.is_file():
        return _file(root_file)
    return _file(index)  # the SPA fallback
