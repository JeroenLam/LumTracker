"""Admin API for inspecting notification channels and sending a test message."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from lumtracker.auth.deps import require_admin
from lumtracker.config import NotificationChannel, NotificationEvent
from lumtracker.models import User
from lumtracker.notifications.service import NotificationError, NotificationService

router = APIRouter(prefix="/api/notifications", tags=["notifications"])
AdminUser = Annotated[User, Depends(require_admin)]


class ChannelOut(BaseModel):
    """A channel as shown to admins: the secret URL is reduced to its host."""

    name: str
    type: str
    enabled: bool
    rules_only: bool
    host: str
    events: list[NotificationEvent]
    media_types: list[str]
    title_template: str
    message_template: str
    last_attempt_at: datetime | None
    last_success_at: datetime | None
    last_error: str | None
    sent: int
    failed: int


class TestResult(BaseModel):
    """Outcome of a test send."""

    __test__ = False  # not a pytest class

    ok: bool


def _service(request: Request) -> NotificationService:
    service: NotificationService = request.app.state.notifications
    return service


def _out(service: NotificationService, channel: NotificationChannel) -> ChannelOut:
    status = service.status(channel.name)
    return ChannelOut(
        name=channel.name,
        type=channel.type,
        enabled=channel.enabled,
        rules_only=channel.rules_only,
        host=urlsplit(channel.url.get_secret_value()).hostname or "",
        events=channel.events,
        media_types=channel.media_types,
        title_template=channel.title_template,
        message_template=channel.message_template,
        last_attempt_at=status.last_attempt_at,
        last_success_at=status.last_success_at,
        last_error=status.last_error,
        sent=status.sent,
        failed=status.failed,
    )


@router.get("/channels", response_model=list[ChannelOut])
async def list_channels(request: Request, _: AdminUser) -> list[ChannelOut]:
    """Configured channels and their last delivery outcome."""
    service = _service(request)
    return [_out(service, c) for c in service.channels]


@router.post("/channels/{name}/test", response_model=TestResult)
async def test_channel(name: str, request: Request, _: AdminUser) -> TestResult:
    """Send a sample notification through one channel (works even if it is disabled)."""
    service = _service(request)
    channel = service.get(name)
    if channel is None:
        raise HTTPException(status_code=404, detail="Unknown notification channel")
    try:
        await service.send_test(channel)
    except NotificationError as exc:
        raise HTTPException(status_code=502, detail=f"Delivery failed: {exc}") from exc
    return TestResult(ok=True)
