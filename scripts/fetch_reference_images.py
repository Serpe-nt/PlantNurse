#!/usr/bin/env python3
"""Download the reference images of tests/ai/reference/images/manifest.toml into a git-ignored folder.

It refuses while the manifest is blocked or lists no image with a recorded licence: no image enters the
reference set without a licence the owner has adopted (tests/ai/reference/images/LICENCE.md). The dev who wrote
it has not run it.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path

MANIFEST = Path("tests/ai/reference/images/manifest.toml")
TARGET = Path("data/reference_images")  # git-ignored by the data/ rule; created on demand
REQUIRED = ("url", "genus", "author", "licence", "licence_url")


def refusal(manifest: Path = MANIFEST) -> str | None:
    """Why nothing may be downloaded, or None when every listed image has all its licence fields."""
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    if data.get("status") == "blocked":
        return f"blocked: {data.get('reason', 'no reason given')} (see LICENCE.md)"
    images = data.get("image", [])
    if not images:
        return "the manifest lists no image"
    for i, image in enumerate(images, start=1):
        missing = [k for k in REQUIRED if not image.get(k)]
        if missing:
            return f"image {i} lacks {', '.join(missing)}: no image without a recorded licence"
        if not str(image["url"]).startswith("https://"):
            return f"image {i} has no https URL"
    return None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--target", type=Path, default=TARGET)
    args = parser.parse_args(argv)
    why = refusal(args.manifest)
    if why is not None:
        print(f"refusing to download: {why}", file=sys.stderr)
        return 2
    print(
        "a manifest with licensed images is present, but this script has no downloader yet",
        file=sys.stderr,
    )
    return 3  # shortcut: a downloader is written once the owner adopts a source and picks the files


if __name__ == "__main__":
    raise SystemExit(main())
