"""Telegram initData validation (web-api.md section 3). Pure: no I/O, no logging of the credential."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from urllib.parse import parse_qsl

from plantnurse.config import DEFAULTS
from plantnurse.web.constants import AUTH_SCHEME

REASONS = ("missing", "malformed", "missing_hash", "bad_hash", "expired", "future")


class AuthError(Exception):
    """A 401. `reason` is one of REASONS; the message never carries the credential."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def init_data_from_header(authorization: str | None) -> str:
    """The raw initData of `Authorization: tma <initData>`; any other shape is "missing"."""
    prefix = AUTH_SCHEME + " "
    if authorization is None or authorization[: len(prefix)].lower() != prefix:
        raise AuthError("missing")
    init_data = authorization[len(prefix) :]
    if not init_data:
        raise AuthError("missing")
    return init_data


def sign(fields: dict[str, str], bot_token: str) -> str:
    """The hash Telegram computes over `fields` (every field but hash). Used by validation and by tests."""
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()) if k != "hash")
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    return hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()


def validate_init_data(init_data: str, bot_token: str, now: datetime) -> int:
    """Return the Telegram user ID, or raise AuthError. Order: parse, hash, auth_date, user."""
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise AuthError("malformed") from None
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise AuthError("malformed")
    received = fields.get("hash")
    if received is None:
        raise AuthError("missing_hash")
    # Bytes, not str: compare_digest raises TypeError on a non-ASCII str, which would be a 500.
    if not hmac.compare_digest(sign(fields, bot_token).encode(), received.encode()):
        raise AuthError("bad_hash")

    raw_date = fields.get("auth_date", "")
    if not (raw_date.isascii() and raw_date.isdigit()):
        raise AuthError("malformed")
    try:
        auth_date = datetime.fromtimestamp(int(raw_date), UTC)
    except (OverflowError, OSError, ValueError):
        raise AuthError("malformed") from None
    if now - auth_date > DEFAULTS.initdata_max_age:
        raise AuthError("expired")
    if auth_date - now > DEFAULTS.initdata_future_skew:
        raise AuthError("future")

    try:
        user = json.loads(fields.get("user", ""))
    except (ValueError, RecursionError):  # bad JSON, a huge number, or absurd nesting
        raise AuthError("malformed") from None
    user_id = user.get("id") if isinstance(user, dict) else None
    if not isinstance(user_id, int) or isinstance(user_id, bool):
        raise AuthError("malformed")
    return user_id
