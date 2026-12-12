"""Delivers ``NewUnitAvailable`` events to the configured notification channels.

Channels are configured in settings (``[[notifications.channels]]`` in config.toml). Each
channel has a type that decides the wire format, an event filter, an optional media-type
filter and title/message templates. A failing channel never affects the others or the
publisher; its last outcome is kept for the admin API.
"""

from __future__ import annotations

import contextlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from string import Template
from typing import Any

import httpx

from lumtracker.config import NotificationChannel, NotificationSettings
from lumtracker.models.enums import MediaType, UnitKind
from lumtracker.scheduler.events import EventBus, NewUnitAvailable

logger = logging.getLogger(__name__)

#: Event names usable in a channel's ``events`` filter, by the kind of unit that appeared.
EVENT_NAME_BY_KIND = {
    UnitKind.EPISODE: "new_episode",
    UnitKind.CHAPTER: "new_chapter",
    UnitKind.VOLUME: "new_volume",
    UnitKind.MOVIE: "new_movie",
}


class NotificationError(Exception):
    """A delivery failed (network error or non-2xx answer)."""


@dataclass(slots=True)
class ChannelStatus:
    """The last delivery outcome of one channel."""

    last_attempt_at: datetime | None = None
    last_success_at: datetime | None = None
    last_error: str | None = None
    sent: int = 0
    failed: int = 0


def format_numbers(numbers: tuple[float, ...]) -> str:
    """``(1, 2, 3)`` -> ``"1-3"``; non-contiguous -> ``"1, 4, 7"``; halves are kept."""

    def fmt(n: float) -> str:
        return str(int(n)) if float(n).is_integer() else str(n)

    if not numbers:
        return ""
    ordered = sorted(numbers)
    if len(ordered) > 2 and all(b - a == 1 for a, b in zip(ordered, ordered[1:], strict=False)):
        return f"{fmt(ordered[0])}-{fmt(ordered[-1])}"
    return ", ".join(fmt(n) for n in ordered)


def format_labels(numbers: tuple[float, ...], seasons: tuple[int, ...]) -> str:
    """Unit labels with their season: ``S2E1-3``, ``S1E8, S2E1-2``; plain numbers otherwise.

    Falls back to :func:`format_numbers` when no unit belongs to a season (anime, manga, films).
    """
    if not any(seasons) or len(seasons) != len(numbers):
        return format_numbers(numbers)
    by_season: dict[int, list[float]] = {}
    for season, number in zip(seasons, numbers, strict=True):
        by_season.setdefault(season, []).append(number)
    parts: list[str] = []
    for season, nums in sorted(by_season.items()):
        runs: list[list[float]] = []
        for n in sorted(nums):
            if runs and n - runs[-1][-1] == 1:
                runs[-1].append(n)
            else:
                runs.append([n])
        for run in runs:
            span = format_numbers((run[0],)) + (
                f"-{format_numbers((run[-1],))}" if len(run) > 1 else ""
            )
            parts.append(f"S{season}E{span}")
    return ", ".join(parts)


def template_values(event: NewUnitAvailable) -> dict[str, str]:
    """Variables available to title/message templates (``$title``, ``$numbers``, ...)."""
    count = len(event.numbers)
    kind = event.kind.value
    return {
        "title": event.title,
        "kind": kind,
        "kinds": kind if count == 1 else f"{kind}s",
        "count": str(count),
        "numbers": format_numbers(event.numbers),
        "labels": format_labels(event.numbers, event.season_numbers),
        "first": format_numbers(event.numbers[:1]),
        "last": format_numbers(event.numbers[-1:]),
        "media_type": event.media_type.value,
        "media_id": str(event.media_id),
    }


def render(template: str, event: NewUnitAvailable) -> str:
    """Substitute variables; unknown ``$names`` are left as written rather than failing."""
    return Template(template).safe_substitute(template_values(event))


def wants(channel: NotificationChannel, event: NewUnitAvailable) -> bool:
    """Whether ``channel`` is enabled and its filters accept ``event``."""
    if not channel.enabled or channel.rules_only:
        return False
    return accepts(channel, event)


def accepts(channel: NotificationChannel, event: NewUnitAvailable) -> bool:
    """Whether ``channel`` is enabled and its media/event filters accept ``event``."""
    if not channel.enabled:
        return False
    if channel.media_types and event.media_type.value not in channel.media_types:
        return False
    return EVENT_NAME_BY_KIND.get(event.kind, "new_unit") in channel.events


def build_request(
    channel: NotificationChannel, event: NewUnitAvailable, title: str, message: str
) -> dict[str, Any]:
    """Keyword arguments for ``httpx.AsyncClient.post`` in the channel type's format."""
    url = channel.url.get_secret_value()
    if channel.type == "discord":
        return {"url": url, "json": {"content": f"**{title}**\n{message}"[:2000]}}
    if channel.type == "ntfy":
        headers = {"Title": title.encode("ascii", "replace").decode()}
        if channel.token is not None:
            headers["Authorization"] = f"Bearer {channel.token.get_secret_value()}"
        return {"url": url, "content": message.encode(), "headers": headers}
    payload = {
        "event": EVENT_NAME_BY_KIND.get(event.kind, "new_unit"),
        "title": title,
        "message": message,
        "media": {"id": event.media_id, "type": event.media_type.value, "title": event.title},
        "unit_kind": event.kind.value,
        "unit_numbers": list(event.numbers),
        "unit_seasons": list(event.season_numbers),
        "detected_at": event.detected_at.isoformat(),
    }
    return {"url": url, "json": payload}


class NotificationService:
    """Subscribes to the event bus and fans events out to the channels."""

    def __init__(
        self,
        settings: NotificationSettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._status = {c.name: ChannelStatus() for c in settings.channels}
        self._unsubscribe: Any = None

    @property
    def channels(self) -> list[NotificationChannel]:
        return list(self._settings.channels)

    def status(self, name: str) -> ChannelStatus:
        return self._status[name]

    def get(self, name: str) -> NotificationChannel | None:
        return next((c for c in self._settings.channels if c.name == name), None)

    def attach(self, bus: EventBus) -> None:
        """Start receiving events."""
        self._unsubscribe = bus.subscribe(NewUnitAvailable, self.handle)

    def detach(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    async def handle(self, event: NewUnitAvailable) -> None:
        """Send ``event`` to every channel that wants it (failures are recorded, not raised)."""
        for channel in self._settings.channels:
            if wants(channel, event):
                with contextlib.suppress(NotificationError):  # already logged and recorded
                    await self.send(channel, event)

    async def notify_rules(self, event: NewUnitAvailable) -> list[str]:
        """Send ``event`` to the ``rules_only`` channels that accept it (automation ``notify``).

        Returns the names of the channels that received it; failures are recorded, not raised.
        """
        delivered: list[str] = []
        for channel in self._settings.channels:
            if channel.rules_only and accepts(channel, event):
                try:
                    await self.send(channel, event)
                except NotificationError:  # already logged and recorded
                    continue
                delivered.append(channel.name)
        return delivered

    def has_rule_channels(self) -> bool:
        """Whether any enabled channel is reserved for automation rules."""
        return any(c.rules_only and c.enabled for c in self._settings.channels)

    async def send(self, channel: NotificationChannel, event: NewUnitAvailable) -> None:
        """Deliver one event to one channel; raises :class:`NotificationError` on failure."""
        status = self._status[channel.name]
        status.last_attempt_at = datetime.now(UTC)
        title = render(channel.title_template, event)
        message = render(channel.message_template, event)
        try:
            async with httpx.AsyncClient(
                timeout=self._settings.timeout_seconds, transport=self._transport
            ) as client:
                response = await client.post(**build_request(channel, event, title, message))
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            error = f"HTTP {exc.response.status_code}"
        except httpx.HTTPError as exc:
            error = type(exc).__name__
        else:
            status.last_success_at = status.last_attempt_at
            status.last_error = None
            status.sent += 1
            return
        # Never log the URL: it often embeds a secret (webhook tokens).
        logger.warning("notification channel %r failed: %s", channel.name, error)
        status.last_error = error
        status.failed += 1
        raise NotificationError(error)

    async def send_test(self, channel: NotificationChannel) -> None:
        """Send a clearly-labelled sample notification, ignoring the channel's filters."""
        media_type = MediaType(channel.media_types[0]) if channel.media_types else MediaType.ANIME
        sample = NewUnitAvailable(
            media_id=0,
            media_type=media_type,
            title="LumTracker test",
            kind=UnitKind.EPISODE,
            unit_ids=(0,),
            numbers=(1.0,),
            detected_at=datetime.now(UTC),
        )
        await self.send(channel, sample)
