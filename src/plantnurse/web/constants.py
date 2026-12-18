"""Constants of the Mini App backend (web-api.md section 15). Each value has a one-line note."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

# The exact policy of web-api.md section 5.1: scripts from the app and telegram.org, framing by Telegram Web only.
CSP: Final = (
    "default-src 'self'; script-src 'self' https://telegram.org; style-src 'self'; "
    "img-src 'self' blob: data:; connect-src 'self'; font-src 'self'; object-src 'none'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors https://web.telegram.org"
)
# Headers a reverse proxy adds; their presence means the peer address is not the real client (lower case).
FORWARDING_HEADERS: Final = frozenset(
    {"x-forwarded-for", "x-real-ip", "forwarded", "cf-connecting-ip"}
)
# The only peers the development bypass admits.
LOOPBACK_PEERS: Final = frozenset({"127.0.0.1", "::1"})
# The sliding window of the per-member request and write limits.
RATE_WINDOW: Final = timedelta(seconds=10)
# The sliding window of the global failed-authentication limit.
FAILED_AUTH_WINDOW: Final = timedelta(seconds=60)
# Starting value: most timeline entries one plant timeline response carries.
TIMELINE_LIMIT: Final = 1000
# Largest id or revision SQLite can hold (signed 64 bits); anything above never reaches the database.
MAX_DB_INT: Final = 2**63 - 1
# Most millilitres one care entry may carry (100 litres); a larger value is a typing slip.
CARE_AMOUNT_MAX_ML: Final = 100_000
# Starting value: how many recent items a screen shows without paging.
RECENT_LIMIT: Final = 20

# Methods that count as writes for the write limit.
WRITE_METHODS: Final = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# The HTTP scheme of the Telegram credential (compared case-insensitively).
AUTH_SCHEME: Final = "tma"
# Hashed files under /app/assets/ never change, so clients may keep them for a year.
IMMUTABLE_CACHE: Final = "public, max-age=31536000, immutable"
# Every other response must be fetched again.
NO_STORE: Final = "no-store"
# An asset (or root file) name: letters, digits, dot, dash, underscore; no subdirectories.
ASSET_NAME_PATTERN: Final = r"^[A-Za-z0-9._-]+$"
# The longest file name a filesystem accepts; a longer one cannot exist, so it is not looked up.
ASSET_NAME_MAX: Final = 255
# Content types by extension (web-api.md section 2.2 rule 5).
CONTENT_TYPES: Final = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
    ".json": "application/json",
}
DEFAULT_CONTENT_TYPE: Final = "application/octet-stream"
