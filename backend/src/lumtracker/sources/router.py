"""``/api/sources``: list, switch and test metadata sources for the signed-in user."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.models import MediaType, User
from lumtracker.sources import service
from lumtracker.sources.service import ProbeThrottle

router = APIRouter(prefix="/api/sources", tags=["sources"])


class UserSourceOut(BaseModel):
    """One metadata provider as seen by the signed-in user."""

    name: str
    display_name: str
    media_types: list[MediaType]
    has_units: bool
    has_schedule: bool
    has_recommendations: bool
    #: Discovery lists the provider offers (``seasonal``, ``trending``, ...).
    discovery: list[str]
    #: The server configuration allows this provider (enabled and correctly configured).
    globally_enabled: bool
    #: Why it is globally off (missing API key, switched off in config); null when on.
    disabled_reason: str | None
    #: This user's own choice (default true).
    user_enabled: bool
    #: ``globally_enabled and user_enabled``: whether search and discovery ask it.
    effective_enabled: bool


class SourcePreferenceIn(BaseModel):
    """Body of ``PUT /api/sources/{provider}``."""

    enabled: bool


class SourceTestOut(BaseModel):
    """Outcome of a connection test."""

    ok: bool
    latency_ms: int
    error: str | None
    #: ``null`` for a source that serves no media type (its own probe ran).
    media_type: MediaType | None


def _info(request: Request, name: str) -> dict[str, object]:
    for entry in request.app.state.providers.status():
        if entry["name"] == name:
            return entry  # type: ignore[no-any-return]
    raise HTTPException(404, f"Unknown source {name!r}")


def _out(entry: dict[str, object], user_enabled: bool) -> UserSourceOut:
    globally = bool(entry["enabled"])
    reason = None
    if not globally:
        reason = str(entry["error"] or "Turned off in the server configuration")
    return UserSourceOut(
        name=str(entry["name"]),
        display_name=str(entry["display_name"]),
        media_types=[MediaType(t) for t in entry["media_types"]],  # type: ignore[attr-defined]
        has_units=bool(entry["has_units"]),
        has_schedule=bool(entry["has_schedule"]),
        has_recommendations=bool(entry["has_recommendations"]),
        discovery=list(entry["discovery"]),  # type: ignore[call-overload]
        globally_enabled=globally,
        disabled_reason=reason,
        user_enabled=user_enabled,
        effective_enabled=globally and user_enabled,
    )


@router.get("", response_model=list[UserSourceOut])
async def list_sources(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
) -> list[UserSourceOut]:
    """Every registered provider with the caller's on/off choice (default on)."""
    off = await service.disabled_providers(session, user.id)
    return [_out(e, e["name"] not in off) for e in request.app.state.providers.status()]


@router.put("/{provider}", response_model=UserSourceOut)
async def set_source(
    provider: str,
    body: SourcePreferenceIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
) -> UserSourceOut:
    """Turn a source on or off for the caller only.

    404 for an unknown provider; 409 for one the server has switched off (or that is
    missing its API key): the global setting always wins, so there is nothing to toggle.
    """
    entry = _info(request, provider)
    if not entry["enabled"]:
        raise HTTPException(409, _out(entry, True).disabled_reason)
    await service.set_preference(session, user.id, provider, body.enabled)
    return _out(entry, body.enabled)


@router.post("/{provider}/test", response_model=SourceTestOut)
async def test_source(
    provider: str,
    request: Request,
    user: Annotated[User, Depends(current_user)],
    media_type: Annotated[
        MediaType | None, Query(description="Media type to probe (default: first served)")
    ] = None,
) -> SourceTestOut:
    """Run one tiny live search (limit 1) within the provider timeout.

    Works whatever the caller's own on/off choice is, so a source can be checked before it
    is switched back on. Rate limited to one test per provider every few seconds per user
    (429 with ``Retry-After``). Errors never contain credentials.
    """
    entry = _info(request, provider)
    if not entry["enabled"]:
        raise HTTPException(409, _out(entry, True).disabled_reason)
    instance = request.app.state.providers.get(provider)
    probe: MediaType | None = None
    if instance.capabilities.media_types:
        probe_type = service.probe_media_type(instance, media_type)
        if probe_type is None:
            raise HTTPException(422, f"{instance.display_name} does not serve {media_type}")
        probe = probe_type
    state = request.app.state
    if getattr(state, "source_probe_throttle", None) is None:
        state.source_probe_throttle = ProbeThrottle()
    wait = state.source_probe_throttle.acquire(user.id, provider)
    if wait is not None:
        raise HTTPException(
            429,
            "Tested too recently; try again in a few seconds",
            headers={"Retry-After": str(max(1, round(wait)))},
        )
    outcome = await service.run_probe(instance, probe, state.settings.aggregation.provider_timeout)
    return SourceTestOut(
        ok=outcome.ok,
        latency_ms=outcome.latency_ms,
        error=outcome.error,
        media_type=outcome.media_type,
    )
