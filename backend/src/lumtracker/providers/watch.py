"""Provider-neutral streaming availability ("where to watch")."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class WatchProvider(BaseModel):
    """One service a work is available on."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: int
    name: str = Field(min_length=1)
    logo_url: str | None = None


class WatchAvailability(BaseModel):
    """Where a work can be watched in one region, grouped by how."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    region: str
    #: Page with every option in the region (TMDB's JustWatch-powered watch page).
    link: str | None = None
    flatrate: tuple[WatchProvider, ...] = ()
    rent: tuple[WatchProvider, ...] = ()
    buy: tuple[WatchProvider, ...] = ()
    free: tuple[WatchProvider, ...] = ()
    ads: tuple[WatchProvider, ...] = ()
    #: Credit the data source requires to be shown next to the data.
    attribution: str | None = None

    @property
    def is_empty(self) -> bool:
        return not (self.flatrate or self.rent or self.buy or self.free or self.ads)
