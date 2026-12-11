"""Core API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from lumtracker import __version__

router = APIRouter(prefix="/api")


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@router.get("/version")
async def version() -> dict[str, str]:
    """Return the running application version."""
    return {"version": __version__}


@router.get("/providers")
async def providers(request: Request) -> list[dict[str, Any]]:
    """List metadata providers with their capabilities and enabled state."""
    return request.app.state.providers.status()  # type: ignore[no-any-return]
