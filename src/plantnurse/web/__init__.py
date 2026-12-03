"""The Mini App backend: authentication, headers, rate limits, base endpoints and /app/ serving."""

from __future__ import annotations

import logging

from fastapi import Depends

from plantnurse.container import Container
from plantnurse.web.api import discover_routers
from plantnurse.web.app_routes import router as app_router
from plantnurse.web.assets import retain_assets
from plantnurse.web.deps import WebState, current_actor
from plantnurse.web.dev_bypass import check_startup
from plantnurse.web.errors import install_errors
from plantnurse.web.headers import HeadersMiddleware
from plantnurse.web.rate_limit import RateLimiter

logger = logging.getLogger(__name__)


def register(container: Container) -> None:
    """Install routers, middleware and static serving on container.web. Starts nothing."""
    settings = container.settings
    check_startup(settings)
    app = container.web
    app.state.web = WebState(container=container, limiter=RateLimiter())
    install_errors(app)
    app.add_middleware(HeadersMiddleware)
    if (settings.webapp_dist_dir / "index.html").is_file():
        retain_assets(settings)
    else:
        logger.warning("Mini App not built: /app/ answers 404")
    for router in discover_routers():
        # Authentication is structural: no /api/ route can be added without it. FastAPI resolves the
        # dependency once per request, even when a route also declares it, so limits count once.
        app.include_router(router, dependencies=[Depends(current_actor)])
    app.include_router(app_router)
