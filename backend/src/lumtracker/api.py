"""Core API routes."""

from __future__ import annotations

from fastapi import APIRouter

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
