#!/usr/bin/env python3
"""Download the reference images of tests/ai/reference/images/manifest.toml into a git-ignored folder.

    uv run python scripts/fetch_reference_images.py            # to data/reference_images/<genus>/<file name>

It accepts only a manifest whose status is exactly "adopted" (the owner's decision; "blocked" and "proposed" are
refused) and only when every image lists its file page, file URL, genus, author, licence name, licence URL and
Commons category: no image enters the reference set without a licence the owner has adopted
(tests/ai/reference/images/LICENCE.md). Each file is fetched as a resized Commons thumbnail
(THUMB_WIDTH, a standard step: the full-size originals answer 429): the thumbnail URLs come from the Commons API
(prop=imageinfo, iiurlwidth), 50 titles per call, and a file narrower than the width comes back at its original
size. The thumbnail is saved under the name of the original file. A 429 or 503 is retried after the Retry-After the
server gives, else an exponential backoff to a cap. Files go one at a time, with a short pause between requests, under a
generic User-Agent; a file that is already present is skipped; a response that is not image/jpeg or image/png,
or is larger than 25 MB, is refused; a failure is reported and the run carries on, and the exit code is 1 when any
file failed. Names come from `plantnurse.ai.evaluation.cases.image_file_name`, the helper the reference cases
use, so the cases and the files agree. Nothing here runs in the test suite against the network (tests use a mock
transport).
"""

from __future__ import annotations

import argparse
import math
import re
import sys
import time
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx

from plantnurse.ai.evaluation.cases import image_file_name
from plantnurse.ai.reference import DEFAULT_IMAGE_DIR

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "tests" / "ai" / "reference" / "images" / "manifest.toml"
TARGET = DEFAULT_IMAGE_DIR  # git-ignored by the data/ rule; created on demand
REQUIRED = ("page_url", "url", "genus", "author", "licence", "licence_url", "category")
USER_AGENT = "PlantNurse-reference-builder/1.0"  # generic on purpose: no personal details
ALLOWED_HOSTS = (
    "upload.wikimedia.org",
    "thumb.wikimedia.org",
)  # image hosts; https only, nothing else
API_HOST = "commons.wikimedia.org"  # the only other host the client may talk to
ALLOWED_TYPES = frozenset({"image/jpeg", "image/png"})
MAX_BYTES = 25 * 1024 * 1024  # a larger response is refused
PAUSE_S = 1.0  # starting value: seconds between two requests
TIMEOUT_S = 60.0  # starting value: per request
_GENUS = re.compile(r"^[a-z]+$")
API = "https://commons.wikimedia.org/w/api.php"
# Largest standard Wikimedia thumbnail step at or below 2560 px (https://www.mediawiki.org/wiki/Common_thumbnail_sizes
# lists ..., 1280, 1920, 3840); a width off that list is refused with a 429. Starting value.
THUMB_WIDTH = 1920
RETRIES = 4  # starting value: retries after a 429 or 503, so five attempts in all
BACKOFF_S = 2.0  # starting value: first wait without a Retry-After, doubled each time
BACKOFF_CAP_S = 60.0  # starting value: longest backoff
RETRY_AFTER_CAP_S = 300.0  # starting value: longest Retry-After honoured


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


@dataclass
class Outcome:
    fetched: list[str] = field(default_factory=list)
    present: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)  # file -> why


def destination(target: Path, image: dict[str, Any]) -> Path:
    """target/<genus>/<file name>; refuses a name that could leave the folder."""
    genus, name = str(image["genus"]), image_file_name(str(image["url"]))
    if not _GENUS.match(genus) or not name or "/" in name or "\\" in name or name in {".", ".."}:
        raise ValueError(f"unsafe genus or file name: {genus!r} {name!r}")
    return target / genus / name


def title_of(image: dict[str, Any]) -> str:
    """The Commons title of the file page, e.g. 'File:Ficus lyrata.jpg' (from its page_url)."""
    return "File:" + unquote(str(image["page_url"]).rsplit("File:", 1)[-1]).replace("_", " ")


class _Busy(Exception):
    """A 429 or 503 answer; retry_after is the Retry-After header in seconds when it has one."""

    def __init__(self, retry_after: float | None) -> None:
        super().__init__("rate limited")
        self.retry_after = retry_after


def allowed(url: str | httpx.URL, hosts: Sequence[str] = ALLOWED_HOSTS) -> bool:
    """https, no user-info, and the host is exactly one of hosts."""
    u = httpx.URL(url)
    return u.scheme == "https" and not u.userinfo and u.host in hosts


def _only_allowed_hosts(response: httpx.Response) -> None:
    """Response hook: runs on every hop of a redirect chain, before the next hop is requested."""
    hosts = (*ALLOWED_HOSTS, API_HOST)
    here = response.request.url
    # the target is judged here, before httpx requests it
    target = here.join(response.headers["location"]) if response.has_redirect_location else here
    for url in (here, target):
        if not allowed(url, hosts):
            raise ValueError(f"unexpected host in {url}")


def _guard(response: httpx.Response) -> None:
    if response.status_code in (429, 503):
        try:
            wait: float | None = float(response.headers.get("retry-after", ""))
        except ValueError:  # absent, or an HTTP date: back off on our own schedule
            wait = None
        if wait is not None and not (math.isfinite(wait) and wait >= 0):  # -5, nan, inf: not a wait
            wait = None
        raise _Busy(wait)


def with_retries[T](call: Callable[[], T], sleep: Callable[[float], None]) -> T:
    """Run call; on 429 or 503 wait the server's Retry-After (else an exponential backoff to a cap), up to RETRIES."""
    for attempt in range(RETRIES + 1):
        try:
            return call()
        except _Busy as busy:
            if attempt == RETRIES:
                raise ValueError(f"still rate limited after {RETRIES} retries") from None
            if busy.retry_after is not None:
                sleep(min(busy.retry_after, RETRY_AFTER_CAP_S))
            else:
                sleep(min(BACKOFF_S * 2**attempt, BACKOFF_CAP_S))
    raise AssertionError("unreachable")


def thumbnail_urls(
    client: httpx.Client, titles: Sequence[str], sleep: Callable[[float], None]
) -> dict[str, str]:
    """title -> thumbnail URL at THUMB_WIDTH from the Commons API, 50 titles per call (the API's limit). A file
    narrower than the width comes back with its original URL as 'thumburl' (or only 'url'): both are fine."""
    found: dict[str, str] = {}
    for start in range(0, len(titles), 50):
        params = {
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "prop": "imageinfo",
            "iiprop": "url",
            "iiurlwidth": str(THUMB_WIDTH),
            "titles": "|".join(titles[start : start + 50]),
        }

        def ask(params: dict[str, str] = params) -> Any:
            response = client.get(API, params=params)
            _guard(response)
            response.raise_for_status()
            return response.json()

        for page in with_retries(ask, sleep).get("query", {}).get("pages", []):
            info = page.get("imageinfo") or []
            url = (info[0].get("thumburl") or info[0].get("url")) if info else None
            if url:
                found[str(page["title"]).replace("_", " ")] = str(url)
    return found


def download(
    client: httpx.Client, url: str, path: Path, sleep: Callable[[float], None] = time.sleep
) -> None:
    """GET one file and write it atomically; raises on a bad status, type or size."""

    def get() -> bytes:
        with client.stream("GET", url) as response:
            if not allowed(response.url):  # also for a client without the hook
                raise ValueError(f"unexpected host in {response.url}")
            _guard(response)
            response.raise_for_status()
            kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if kind not in ALLOWED_TYPES:
                raise ValueError(f"content type {kind or 'missing'} is not image/jpeg or image/png")
            declared = response.headers.get("content-length")
            if declared is not None and declared.isdigit() and int(declared) > MAX_BYTES:
                raise ValueError(f"{declared} bytes is over the {MAX_BYTES} byte limit")
            body = bytearray()
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise ValueError(f"over the {MAX_BYTES} byte limit")
            return bytes(body)

    body = with_retries(get, sleep)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    partial.write_bytes(body)
    partial.replace(path)


def fetch_all(
    manifest: Path,
    target: Path,
    client: httpx.Client,
    *,
    pause: float = PAUSE_S,
    sleep: Callable[[float], None] = time.sleep,
) -> Outcome:
    """Every image of an adopted manifest, one at a time, as a THUMB_WIDTH thumbnail saved under the original
    file's name; a failure is recorded and the run goes on."""
    why = refusal(manifest)
    if why is not None:
        raise PermissionError(why)
    images = tomllib.loads(manifest.read_text(encoding="utf-8"))["image"]
    outcome = Outcome()
    todo: list[tuple[str, dict[str, Any], Path]] = []
    for image in images:
        label = image_file_name(str(image["url"])) or str(image["page_url"])
        try:
            path = destination(target, image)
        except ValueError as exc:
            outcome.failed[label] = f"{type(exc).__name__}: {exc}"
            continue
        if path.is_file():
            outcome.present.append(label)
        else:
            todo.append((label, image, path))
    if not todo:
        return outcome
    try:
        urls = thumbnail_urls(client, [title_of(i) for _, i, _ in todo], sleep)
    except (
        httpx.HTTPError,
        ValueError,
    ) as exc:  # no thumbnail address for any file: nothing to download
        for label, _, _ in todo:
            outcome.failed[label] = f"thumbnail lookup: {type(exc).__name__}: {exc}"
        return outcome
    asked = False
    for label, image, path in todo:
        try:
            url = urls.get(title_of(image))
            if url is None:
                raise ValueError("the Commons API returned no image for this title")
            if not allowed(url):
                raise ValueError(f"unexpected thumbnail host in {url}")
            if asked:
                sleep(pause)
            asked = True
            download(client, url, path, sleep)
            outcome.fetched.append(label)
        except (httpx.HTTPError, OSError, ValueError) as exc:
            outcome.failed[label] = f"{type(exc).__name__}: {exc}"
    return outcome


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: httpx.BaseTransport | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--target", type=Path, default=TARGET)
    parser.add_argument("--pause", type=float, default=PAUSE_S, help="seconds between two requests")
    args = parser.parse_args(argv)
    why = refusal(args.manifest)
    if why is not None:
        print(f"refusing to download: {why}", file=sys.stderr)
        return 2
    with httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=TIMEOUT_S,
        follow_redirects=True,
        event_hooks={
            "response": [_only_allowed_hosts]
        },  # every hop of a redirect, not only the first URL
        transport=transport,
    ) as client:
        outcome = fetch_all(args.manifest, args.target, client, pause=args.pause, sleep=sleep)
    for label in outcome.fetched:
        print(f"fetched {label}")
    for label, reason in outcome.failed.items():
        print(f"FAILED {label}: {reason}", file=sys.stderr)
    print(
        f"fetched {len(outcome.fetched)}, already present {len(outcome.present)}, "
        f"failed {len(outcome.failed)} (target {args.target})"
    )
    return 1 if outcome.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
