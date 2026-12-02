"""The supervisor: instance lock, logging, the app, signals, one shutdown path (app.md section 7).

Exit codes: 0 after a signal shutdown, 1 when any loop ended or startup failed, 2 when another
instance holds the lock.
"""

from __future__ import annotations

import asyncio
import fcntl
import logging
import os
import signal
from typing import Any

from aiogram.client.session.base import BaseSession

from plantnurse.app import App, build_app
from plantnurse.clock import Clock, SystemClock
from plantnurse.config import Settings
from plantnurse.logging import configure_logging

logger = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_LOOP_ENDED = 1
EXIT_REFUSED = 2


def take_lock(settings: Settings) -> int | None:
    """An exclusive non-blocking flock on DATA_DIR/plantnurse.lock; None when it is held.
    The descriptor stays open for the life of the process."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(settings.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    return fd


async def run_app(
    app: App, *, shutdown: asyncio.Event | None = None, install_signals: bool = True
) -> int:
    """Prepare and start `app`, wait, and shut down. `shutdown` is what SIGTERM and SIGINT set;
    tests may set it directly."""
    loop = asyncio.get_running_loop()
    requested = shutdown if shutdown is not None else asyncio.Event()
    installed: list[signal.Signals] = []
    if install_signals:
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, requested.set)
            installed.append(sig)
    waiters: list[asyncio.Task[Any]] = []
    try:
        try:
            await app.prepare()
            await app.start()
        except Exception as exc:
            logger.error("startup failed", extra={"error_type": type(exc).__name__})
            return EXIT_LOOP_ENDED
        waiters = [asyncio.ensure_future(app.wait()), asyncio.ensure_future(requested.wait())]
        await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
        if requested.is_set():
            logger.info("shutdown requested")
            return EXIT_OK
        logger.error("a loop ended; shutting down", extra={"loops": list(app.ended)})
        return EXIT_LOOP_ENDED
    finally:
        for waiter in waiters:
            waiter.cancel()
        await asyncio.gather(*waiters, return_exceptions=True)
        await app.stop()
        for sig in installed:
            loop.remove_signal_handler(sig)


async def supervise(
    settings: Settings,
    *,
    transport: BaseSession | None,
    ai_client: Any | None,
    clock: Clock | None = None,
) -> int:
    fd = take_lock(settings)
    configure_logging(settings)
    if fd is None:
        logger.error("another PlantNurse instance holds %s", settings.lock_path)
        return EXIT_REFUSED
    try:
        app = build_app(settings, clock or SystemClock(), transport, ai_client)
        return await run_app(app)
    finally:
        os.close(fd)
