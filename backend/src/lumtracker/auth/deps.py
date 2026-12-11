"""FastAPI dependencies: authentication, the ``@public`` marker, and admin checks.

Every route requires authentication **unless** its endpoint is decorated with
:func:`public`. Forgetting the decorator therefore fails closed (401), never open.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Callable
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request

from lumtracker.auth import service
from lumtracker.config import AuthSettings
from lumtracker.models import User

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_PUBLIC_ATTR = "__lumtracker_public__"


def public[F: Callable[..., Any]](endpoint: F) -> F:
    """Mark an endpoint as reachable without authentication."""
    setattr(endpoint, _PUBLIC_ATTR, True)
    return endpoint


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401, detail="Authentication required", headers={"WWW-Authenticate": "Bearer"}
    )


def _is_trusted_proxy(host: str | None, settings: AuthSettings) -> bool:
    if not host:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    for entry in settings.proxy_trusted_networks:
        try:
            if address in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue  # a bad entry never grants trust
    return False


def _is_cross_site(request: Request) -> bool:
    """CSRF guard for cookie-authenticated unsafe requests (defence in depth on SameSite)."""
    if request.headers.get("sec-fetch-site") == "cross-site":
        return True
    origin = request.headers.get("origin")
    if origin is None:
        return False  # non-browser client, or a same-origin request without the header
    host = request.headers.get("host", "")
    return urlsplit(origin).netloc != host


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return request.headers.get("x-api-key") or None


async def resolve_user(request: Request) -> User | None:
    """Work out who is calling (cached per request); ``None`` if nobody valid.

    Order: API key, then (local mode) session cookie, then (proxy mode) proxy header.
    Presenting an invalid API key does *not* fall back to other methods.
    """
    cached = getattr(request.state, "user_resolved", False)
    if cached:
        return getattr(request.state, "user", None)
    user = await _resolve(request)
    request.state.user = user
    request.state.user_resolved = True
    return user


async def _resolve(request: Request) -> User | None:
    settings: AuthSettings = request.app.state.settings.auth
    factory = request.app.state.session_factory
    token = _bearer_token(request)
    async with factory() as session:
        if token is not None:
            user = await service.user_for_api_key(session, token)
            await session.commit()
            request.state.auth_method = "api_key"
            return user
        if settings.mode == "local":
            cookie = request.cookies.get(settings.cookie_name)
            if not cookie:
                return None
            user = await service.user_for_session(session, cookie)
            await session.commit()
            if user is None:
                return None
            if request.method not in SAFE_METHODS and _is_cross_site(request):
                raise HTTPException(status_code=403, detail="Cross-site request blocked")
            request.state.auth_method = "session"
            request.state.session_token = cookie
            return user
        # proxy mode
        client = request.client.host if request.client else None
        name = request.headers.get(settings.proxy_header)
        if not name or not _is_trusted_proxy(client, settings):
            return None
        user = await service.get_or_create_proxy_user(session, settings, name)
        await session.commit()
        request.state.auth_method = "proxy"
        return user


async def authenticate(request: Request) -> None:
    """App-wide dependency enforcing authentication on every non-public route."""
    route = request.scope.get("route")
    endpoint = getattr(route, "endpoint", None)
    if endpoint is not None and getattr(endpoint, _PUBLIC_ATTR, False):
        return
    if await resolve_user(request) is None:
        raise _unauthorized()


async def current_user(request: Request) -> User:
    """The authenticated user (use on protected endpoints)."""
    user = await resolve_user(request)
    if user is None:
        raise _unauthorized()
    return user


async def optional_user(request: Request) -> User | None:
    """The user if authenticated, else ``None`` (for public endpoints that adapt)."""
    return await resolve_user(request)


async def require_admin(user: Annotated[User, Depends(current_user)]) -> User:
    """Restrict an endpoint to administrators."""
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user
