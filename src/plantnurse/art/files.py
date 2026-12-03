"""The art file store: content-addressed, written atomically with mode 600 (app.md section 11)."""

from __future__ import annotations

import hashlib
import os
import secrets
from pathlib import Path

from plantnurse.art import constants as C


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def relative_name(sha256: str, extension: str) -> Path:
    """art/<sha256[:2]>/<sha256>.<ext>, relative to the art directory."""
    return Path(sha256[:2]) / f"{sha256}.{extension}"


def write_atomic(path: Path, data: bytes) -> None:
    """Write through a temporary name and rename, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=C.ART_DIR_MODE)
    if path.exists() and path.stat().st_size == len(data):
        return  # content-addressed: the same name holds the same bytes
    tmp = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, C.ART_FILE_MODE)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp, C.ART_FILE_MODE)  # the umask only ever removes bits; this states the mode
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def hash_file(path: Path) -> str | None:
    """SHA-256 of a file, or None when it is missing."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None
