"""ASGI application factory."""

from __future__ import annotations

import logging

from fastapi import FastAPI

from lumtracker import __version__
from lumtracker.api import router
from lumtracker.config import Settings, get_settings
from lumtracker.errors import register_exception_handlers
from lumtracker.logging import configure_logging
from lumtracker.middleware import RequestIdMiddleware
from lumtracker.static import mount_static

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI application."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)
    app = FastAPI(
        title="LumTracker",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.add_middleware(RequestIdMiddleware)
    register_exception_handlers(app)
    app.include_router(router)
    if mount_static(app, settings.static_dir):
        logger.info("Serving frontend from %s", settings.static_dir)
    return app


app = create_app()
