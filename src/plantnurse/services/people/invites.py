"""Invite codes: 192 random bits as base64url, kept only as a SHA-256 hash."""

from __future__ import annotations

import base64
import hashlib
import secrets

from plantnurse.services.common.constants import INVITE_CODE_BYTES


def new_code() -> str:
    """32 characters of A-Z a-z 0-9 _ - ; the bot adds its `inv_` prefix, keeping the start
    parameter under 60 characters."""
    return base64.urlsafe_b64encode(secrets.token_bytes(INVITE_CODE_BYTES)).decode().rstrip("=")


def code_hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()
