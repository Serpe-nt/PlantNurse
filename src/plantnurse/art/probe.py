"""The doctor's key check (art.md "Module function for the doctor").

GET {base}/models with the key. Meta's pricing page bills only generated images ($0.01 each); it lists
no charge for listing models, and the call generates nothing. The docs do not describe a free key
check explicitly, so this is the least that exercises the key (an unauthenticated /status exists but
cannot test a key). The reason never contains the key.
"""

from __future__ import annotations

from typing import Literal

import httpx

from plantnurse.art import constants as C


async def check_meta_key(
    api_key: str, client: httpx.AsyncClient
) -> tuple[Literal["pass", "fail", "skip"], str]:
    try:
        response = await client.get(
            C.META_BASE_URL + C.META_MODELS_PATH,
            headers={"Authorization": f"Bearer {api_key}", "User-Agent": C.CLIENT_NAME},
        )
    except httpx.HTTPError as exc:
        return "fail", f"no answer from Meta ({type(exc).__name__})"
    if response.status_code == 200:
        return "pass", "Meta accepted the key"
    if response.status_code in (401, 403):
        return "fail", f"Meta rejected the key (HTTP {response.status_code})"
    return "fail", f"unexpected answer from Meta (HTTP {response.status_code})"
