"""Minimal RFC 5545 (iCalendar) writer for the release feed.

Only what the feed needs: one ``VCALENDAR`` of ``VEVENT``s. Everything is UTC or date-only
(floating all-day), so no ``VTIMEZONE`` component is required. Text values are escaped per
section 3.3.11 and content lines are folded at 75 octets (section 3.1) on UTF-8 character
boundaries.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

PRODID = "-//LumTracker//Release calendar//EN"
FOLD_LIMIT = 75
#: Length of a timed event when the unit has no known duration.
DEFAULT_DURATION = timedelta(minutes=30)


@dataclass(frozen=True, slots=True)
class Event:
    """One calendar event. ``start`` at exactly 00:00 UTC is treated as a date-only release."""

    uid: str
    start: datetime
    summary: str
    description: str
    stamp: datetime
    duration: timedelta | None = None
    url: str | None = None


def escape_text(value: str) -> str:
    """Escape a TEXT value: backslash, semicolon, comma and newlines."""
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold(line: str) -> str:
    """Fold one content line to at most 75 octets per physical line (CRLF + space)."""
    out: list[str] = []
    current = ""
    size = 0
    limit = FOLD_LIMIT
    for char in line:
        width = len(char.encode())
        if size + width > limit:
            out.append(current)
            current, size, limit = " ", 1, FOLD_LIMIT  # continuation lines start with a space
        current += char
        size += width
    out.append(current)
    return "\r\n".join(out)


def format_utc(value: datetime) -> str:
    """``YYYYMMDDTHHMMSSZ`` for an aware or naive (assumed UTC) datetime."""
    moment = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return moment.strftime("%Y%m%dT%H%M%SZ")


def format_date(value: date) -> str:
    return value.strftime("%Y%m%d")


def _is_all_day(start: datetime) -> bool:
    start = start.astimezone(UTC) if start.tzinfo else start
    return start.hour == start.minute == start.second == start.microsecond == 0


def _event_lines(event: Event) -> list[str]:
    start = event.start.astimezone(UTC) if event.start.tzinfo else event.start
    lines = ["BEGIN:VEVENT", f"UID:{event.uid}", f"DTSTAMP:{format_utc(event.stamp)}"]
    if _is_all_day(start):
        day = start.date()
        lines.append(f"DTSTART;VALUE=DATE:{format_date(day)}")
        lines.append(f"DTEND;VALUE=DATE:{format_date(day + timedelta(days=1))}")
    else:
        lines.append(f"DTSTART:{format_utc(start)}")
        lines.append(f"DTEND:{format_utc(start + (event.duration or DEFAULT_DURATION))}")
    lines.append(f"SUMMARY:{escape_text(event.summary)}")
    if event.description:
        lines.append(f"DESCRIPTION:{escape_text(event.description)}")
    if event.url:
        lines.append(f"URL:{event.url}")
    lines.append("TRANSP:TRANSPARENT")  # a release is a reminder, not a busy block
    lines.append("END:VEVENT")
    return lines


def render_calendar(events: list[Event], *, name: str, description: str = "") -> str:
    """Serialise ``events`` as a complete ``VCALENDAR`` document (CRLF line endings)."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape_text(name)}",
        f"NAME:{escape_text(name)}",
    ]
    if description:
        lines.append(f"X-WR-CALDESC:{escape_text(description)}")
    for event in events:
        lines.extend(_event_lines(event))
    lines.append("END:VCALENDAR")
    return "".join(fold(line) + "\r\n" for line in lines)
