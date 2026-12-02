"""python -m plantnurse [--dev-only]"""

from __future__ import annotations

import argparse
import asyncio
import sys

from plantnurse.config import Settings, SettingsError
from plantnurse.supervisor import EXIT_REFUSED, supervise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="plantnurse")
    parser.add_argument("--dev-only", action="store_true", help="refuse to run unless ENV=dev")
    args = parser.parse_args(argv)
    try:
        settings = Settings()
    except SettingsError as exc:
        print(exc, file=sys.stderr)
        return EXIT_REFUSED
    if args.dev_only and settings.env != "dev":
        print("make run is for ENV=dev only", file=sys.stderr)
        return EXIT_REFUSED

    from aiogram.client.session.aiohttp import AiohttpSession
    from anthropic import AsyncAnthropic

    transport = None if settings.telegram_offline else AiohttpSession()
    ai_client = AsyncAnthropic(api_key=settings.anthropic_api_key.get_secret_value())
    return asyncio.run(supervise(settings, transport=transport, ai_client=ai_client))


if __name__ == "__main__":
    sys.exit(main())
