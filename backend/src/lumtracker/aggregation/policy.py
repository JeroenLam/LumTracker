"""Staleness policy: how long fetched data stays fresh.

Data about something that is still airing/publishing changes often, data about a finished
work almost never. The TTL therefore depends on the item's release status, and metadata and
episode/chapter lists have separate clocks (new chapters appear far more often than a synopsis
changes). Covers and banners are cached forever; they are only re-downloaded when their URL
changes.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from lumtracker.config import AggregationSettings
from lumtracker.models.enums import ReleaseStatus

DEFAULT_METADATA_TTL_HOURS: dict[ReleaseStatus, float] = {
    ReleaseStatus.RELEASING: 6,
    ReleaseStatus.NOT_YET_RELEASED: 24,
    ReleaseStatus.HIATUS: 72,
    ReleaseStatus.FINISHED: 24 * 30,
    ReleaseStatus.CANCELLED: 24 * 30,
}
DEFAULT_UNITS_TTL_HOURS: dict[ReleaseStatus, float] = {
    ReleaseStatus.RELEASING: 1,
    ReleaseStatus.NOT_YET_RELEASED: 12,
    ReleaseStatus.HIATUS: 24,
    ReleaseStatus.FINISHED: 24 * 30,
    ReleaseStatus.CANCELLED: 24 * 30,
}


class RefreshKind(StrEnum):
    """The two independent freshness clocks."""

    METADATA = "metadata"
    UNITS = "units"


def _ttls(
    defaults: Mapping[ReleaseStatus, float], overrides: Mapping[str, float]
) -> dict[ReleaseStatus, timedelta]:
    hours = dict(defaults)
    for key, value in overrides.items():
        try:
            hours[ReleaseStatus(key)] = value
        except ValueError:
            raise ValueError(
                f"unknown release status {key!r} in TTL settings; "
                f"expected one of {[s.value for s in ReleaseStatus]}"
            ) from None
    return {status: timedelta(hours=h) for status, h in hours.items()}


@dataclass(frozen=True)
class RefreshPolicy:
    """Decides whether stored data is stale."""

    metadata_ttl: Mapping[ReleaseStatus, timedelta] = field(
        default_factory=lambda: _ttls(DEFAULT_METADATA_TTL_HOURS, {})
    )
    units_ttl: Mapping[ReleaseStatus, timedelta] = field(
        default_factory=lambda: _ttls(DEFAULT_UNITS_TTL_HOURS, {})
    )

    @classmethod
    def from_settings(cls, settings: AggregationSettings) -> RefreshPolicy:
        """Build from ``[aggregation]`` settings (unknown status names raise ``ValueError``)."""
        return cls(
            metadata_ttl=_ttls(DEFAULT_METADATA_TTL_HOURS, settings.metadata_ttl_hours),
            units_ttl=_ttls(DEFAULT_UNITS_TTL_HOURS, settings.units_ttl_hours),
        )

    def ttl(self, kind: RefreshKind, status: ReleaseStatus | None) -> timedelta:
        """TTL for ``kind``; an unknown status is treated like ``RELEASING`` (the safest)."""
        table = self.metadata_ttl if kind is RefreshKind.METADATA else self.units_ttl
        return table.get(status or ReleaseStatus.RELEASING, table[ReleaseStatus.RELEASING])

    def is_stale(
        self,
        kind: RefreshKind,
        status: ReleaseStatus | None,
        refreshed_at: datetime | None,
        now: datetime | None = None,
    ) -> bool:
        """Whether data last refreshed at ``refreshed_at`` should be fetched again."""
        if refreshed_at is None:
            return True
        now = now or datetime.now(UTC)
        return now - refreshed_at >= self.ttl(kind, status)
