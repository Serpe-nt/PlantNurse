"""The update pipeline (bot-framework.md section 7), installed on dispatcher.update in this order:

1 error boundary and in-flight tracking, 2 private-chat gate, 3 incoming recording, 4 answer the callback,
5 throttle and per-member text queue, 6 actor resolution and stranger refusal, 6b forged-ID check,
7 handler data injection.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from aiogram import Dispatcher

from plantnurse.bot.middlewares.actor import ActorResolution
from plantnurse.bot.middlewares.answer import AnswerCallback
from plantnurse.bot.middlewares.errors import ErrorBoundary
from plantnurse.bot.middlewares.gate import PrivateGate
from plantnurse.bot.middlewares.incoming import IncomingRecording
from plantnurse.bot.middlewares.inject import HandlerData
from plantnurse.bot.middlewares.stale import StaleData
from plantnurse.bot.middlewares.throttle import Throttle

if TYPE_CHECKING:
    from plantnurse.bot.container import BotRuntime


def install(dispatcher: Dispatcher, rt: BotRuntime) -> None:
    boundary = ErrorBoundary(rt)
    for middleware in (
        boundary,
        PrivateGate(rt),
        IncomingRecording(rt),
        AnswerCallback(rt),
        Throttle(rt),
        ActorResolution(rt),
        StaleData(rt),
        HandlerData(rt),
    ):
        dispatcher.update.outer_middleware(middleware)
    # aiogram's own middlewares (user context, FSM storage reads) await before ours; the boundary takes the
    # member's place in the text queue synchronously, so it must be first. Pinned aiogram 3.34.0.
    chain = dispatcher.update.outer_middleware._middlewares
    chain.insert(0, chain.pop(chain.index(boundary)))
