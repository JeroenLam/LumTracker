"""ASGI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from starlette.middleware.gzip import GZipMiddleware

from lumtracker import __version__
from lumtracker.aggregation.images import ImageCache
from lumtracker.aggregation.service import AggregationService
from lumtracker.api import router
from lumtracker.auth.deps import authenticate
from lumtracker.auth.router import router as auth_router
from lumtracker.auth.router import users_router
from lumtracker.auth.throttle import LoginThrottle
from lumtracker.automation import AutomationService
from lumtracker.automation.router import router as automation_router
from lumtracker.calendar.router import router as calendar_router
from lumtracker.config import Settings, get_settings
from lumtracker.db import (
    create_engine,
    create_session_factory,
    database_url,
    run_migrations,
)
from lumtracker.discovery.router import router as discovery_router
from lumtracker.errors import register_exception_handlers
from lumtracker.franchise.router import router as franchise_router
from lumtracker.games.router import router as games_router
from lumtracker.groups.router import router as groups_router
from lumtracker.home.router import router as home_router
from lumtracker.integrations import build_integrations
from lumtracker.integrations.crypto import load_secret_box
from lumtracker.integrations.router import media_router as integrations_media_router
from lumtracker.integrations.router import router as integrations_router
from lumtracker.integrations.router import webhook_router as integrations_webhook_router
from lumtracker.library.router import router as library_router
from lumtracker.logging import configure_logging
from lumtracker.media_api.router import router as media_router
from lumtracker.middleware import RequestIdMiddleware
from lumtracker.modules.router import router as modules_router
from lumtracker.notifications import NotificationService
from lumtracker.notifications.router import router as notifications_router
from lumtracker.portability.bgg_router import router as bgg_import_router
from lumtracker.portability.jobs import ImportJobManager
from lumtracker.portability.router import router as portability_router
from lumtracker.preferences.router import router as preferences_router
from lumtracker.providers import ProviderRegistry, load_builtin_providers
from lumtracker.refresh.jobs import RefreshJobManager
from lumtracker.refresh.router import router as refresh_router
from lumtracker.scheduler import EventBus, SchedulerService
from lumtracker.scheduler.router import router as scheduler_router
from lumtracker.search.router import router as search_router
from lumtracker.sources.router import router as sources_router
from lumtracker.static import mount_static
from lumtracker.stats.router import router as stats_router
from lumtracker.watch.router import router as watch_router
from lumtracker.wrapped.router import router as wrapped_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Prepare the data dir, migrate the database, and expose a session factory."""
    settings: Settings = app.state.settings
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    url = database_url(settings)
    await run_migrations(url)
    engine = create_engine(url)
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    load_builtin_providers()
    app.state.providers = ProviderRegistry(settings.providers)
    images = ImageCache(settings.data_dir / "images") if settings.aggregation.cache_images else None
    app.state.images = images
    app.state.aggregation = AggregationService(
        app.state.providers, settings.aggregation, images=images
    )
    app.state.events = EventBus()
    app.state.scheduler = SchedulerService(
        app.state.session_factory, app.state.aggregation, app.state.events, settings.scheduler
    )
    app.state.secret_box = load_secret_box(settings)
    app.state.integrations = build_integrations(
        settings,
        app.state.session_factory,
        app.state.events,
        app.state.aggregation,
        app.state.scheduler,
        app.state.secret_box,
    )
    app.state.notifications = NotificationService(settings.notifications)
    app.state.notifications.attach(app.state.events)
    app.state.automation = AutomationService(
        app.state.session_factory, app.state.integrations, app.state.notifications
    )
    app.state.automation.attach(app.state.events)
    app.state.imports = ImportJobManager()
    app.state.refresh_jobs = RefreshJobManager()
    logger.info("Database ready (%s)", engine.url.render_as_string())
    await app.state.integrations.start()
    await app.state.scheduler.start()
    try:
        yield
    finally:
        await app.state.imports.shutdown()
        await app.state.refresh_jobs.shutdown()
        await app.state.scheduler.stop()
        await app.state.integrations.stop()
        app.state.automation.detach()
        await app.state.automation.drain()
        app.state.notifications.detach()
        await app.state.providers.aclose()
        if images is not None:
            await images.aclose()
        await engine.dispose()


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
        lifespan=lifespan,
        dependencies=[Depends(authenticate)],  # secure by default; see auth.deps.public
    )
    app.state.settings = settings
    app.state.login_throttle = LoginThrottle(
        settings.auth.login_max_failures, settings.auth.login_window_minutes * 60
    )
    # Compress JSON/text over ~1 KB (a library page is 100+ KB of JSON). Level 5 is a good
    # size/CPU trade for small hardware. Starlette leaves already-compressed types (images)
    # and event streams alone and adds ``Vary: Accept-Encoding``.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
    app.add_middleware(RequestIdMiddleware)
    register_exception_handlers(app)
    app.include_router(router)
    app.include_router(auth_router)
    app.include_router(users_router)
    # Before the library router: ``/api/library/franchises`` must win over ``/{entry_id}``.
    app.include_router(franchise_router)
    app.include_router(refresh_router)  # before the library: /library/refresh vs /{entry_id}
    app.include_router(library_router)
    app.include_router(groups_router)
    app.include_router(games_router)
    app.include_router(bgg_import_router)
    app.include_router(calendar_router)
    app.include_router(home_router)
    app.include_router(stats_router)
    app.include_router(wrapped_router)
    app.include_router(search_router)
    app.include_router(sources_router)
    app.include_router(preferences_router)
    app.include_router(modules_router)
    app.include_router(discovery_router)
    app.include_router(media_router)
    app.include_router(watch_router)
    app.include_router(scheduler_router)
    app.include_router(notifications_router)
    app.include_router(automation_router)
    app.include_router(portability_router)
    app.include_router(integrations_router)
    app.include_router(integrations_media_router)
    app.include_router(integrations_webhook_router)
    if mount_static(app, settings.static_dir):
        logger.info("Serving frontend from %s", settings.static_dir)
    return app


app = create_app()
