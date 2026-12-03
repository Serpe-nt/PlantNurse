"""Asset retention across releases (web-api.md section 2.4).

The image's build is copied into DATA_DIR/webapp/assets/, which is what /app/assets/ serves, so a phone
holding the previous index.html can still load its files after an upgrade."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from plantnurse.config import Settings
from plantnurse.domain.canonical import canonical_json, content_hash


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _files_of(manifest: Path) -> set[str]:
    content = _read(manifest)
    files = content.get("files") if isinstance(content, dict) else None
    return {f for f in files if isinstance(f, str)} if isinstance(files, list) else set()


def retain_assets(settings: Settings) -> str:
    """Copy the build's assets, record the release, drop what neither of the last two releases names.

    Returns the release ID. The caller has checked that the build exists."""
    source = settings.webapp_dist_dir / "assets"
    names = sorted(p.name for p in source.iterdir() if p.is_file()) if source.is_dir() else []
    release_id = content_hash(names)[:16]
    root = settings.webapp_dir
    target = root / "assets"
    target.mkdir(parents=True, exist_ok=True)
    for name in names:  # names are content-hashed, so an existing name is the same file
        if not (target / name).exists():
            tmp = target / (name + ".tmp")
            shutil.copyfile(source / name, tmp)
            os.replace(tmp, target / name)

    state_path = root / "releases.json"
    state = _read(state_path)
    current = state.get("current") if isinstance(state, dict) else None
    previous = state.get("previous") if isinstance(state, dict) else None
    if release_id == current:
        return release_id  # a restart of the same image keeps the previous release
    _write_atomic(
        root / "manifests" / f"{release_id}.json",
        canonical_json({"files": names, "release_id": release_id}),
    )
    _write_atomic(state_path, canonical_json({"current": release_id, "previous": current}))
    previous = current

    keep_ids = {release_id} | ({previous} if isinstance(previous, str) else set())
    keep_files: set[str] = set()
    for manifest in (root / "manifests").glob("*.json"):
        if manifest.stem in keep_ids:
            keep_files |= _files_of(manifest)
        else:
            manifest.unlink()
    for path in target.iterdir():
        if path.name not in keep_files:
            path.unlink()
    return release_id
