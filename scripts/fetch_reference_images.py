#!/usr/bin/env python3
"""Download the reference images of tests/ai/reference/images/manifest.toml into a git-ignored folder.

It accepts only a manifest whose status is "adopted" (the owner's decision; "blocked" and "proposed" are refused) and
only when every image lists its file page, file URL, genus, author, licence name, licence URL and Commons
category: no image enters the reference set without a licence the owner has adopted
(tests/ai/reference/images/LICENCE.md). When the downloader is written it names each file with
`plantnurse.ai.evaluation.cases.image_file_name`, the helper the reference cases use, so both agree. The dev who
wrote it has not run it.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path

MANIFEST = Path("tests/ai/reference/images/manifest.toml")
TARGET = Path("data/reference_images")  # git-ignored by the data/ rule; created on demand
REQUIRED = ("page_url", "url", "genus", "author", "licence", "licence_url", "category")


def refusal(manifest: Path = MANIFEST) -> str | None:
    """Why nothing may be downloaded, or None when every listed image has all its licence fields."""
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    status = data.get("status")
    if status != "adopted":
        return f"{status}: {data.get('reason', 'no reason given')} (only an adopted manifest is fetched; see LICENCE.md)"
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
    return 3  # shortcut: the downloader is written once the owner has adopted the manifest


if __name__ == "__main__":
    raise SystemExit(main())
