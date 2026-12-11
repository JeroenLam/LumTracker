"""Request-ID middleware (pure ASGI so context survives into handlers)."""

from __future__ import annotations

import logging
import time
import uuid

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from lumtracker.errors import error_response
from lumtracker.logging import request_id_var

REQUEST_ID_HEADER = "X-Request-ID"
logger = logging.getLogger("lumtracker.access")


class RequestIdMiddleware:
    """Assign/propagate ``X-Request-ID`` and log each request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Handle one ASGI call."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = Headers(scope=scope).get(REQUEST_ID_HEADER) or uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            try:
                await self.app(scope, receive, send_wrapper)
            except Exception:
                # Handled here (not in ServerErrorMiddleware) so the request ID is still set.
                logger.exception("Unhandled exception")
                status = 500
                response = error_response(
                    500, "internal_server_error", "Internal server error", request_id
                )
                await response(scope, receive, send_wrapper)
        finally:
            logger.info(
                "%s %s -> %d",
                scope["method"],
                scope["path"],
                status,
                extra={"duration_ms": round((time.perf_counter() - started) * 1000, 2)},
            )
            request_id_var.reset(token)
