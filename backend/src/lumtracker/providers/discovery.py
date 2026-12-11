"""Vocabulary of the optional *discovery* capability of a metadata provider.

Discovery answers "what should I look at next?" instead of "find this title": seasonal charts,
trending/popular lists and recommendations similar to one work. A provider opts in through
:attr:`~lumtracker.providers.base.ProviderCapabilities.discovery` and
:attr:`~lumtracker.providers.base.ProviderCapabilities.has_recommendations`; see
``docs/discovery.md``.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum


class DiscoveryKind(StrEnum):
    """A list a provider can produce without a search query."""

    #: Works airing/releasing in one season (anime only in practice). Honours ``season``/``year``.
    SEASONAL = "seasonal"
    #: What people are engaging with right now.
    TRENDING = "trending"
    #: All-time (or currently) most popular works.
    POPULAR = "popular"


class Season(StrEnum):
    """Meteorological season used by anime charts."""

    WINTER = "winter"
    SPRING = "spring"
    SUMMER = "summer"
    FALL = "fall"


def season_of(day: date) -> Season:
    """The anime season a calendar day falls in (winter = Jan-Mar, spring = Apr-Jun, ...)."""
    return (Season.WINTER, Season.SPRING, Season.SUMMER, Season.FALL)[(day.month - 1) // 3]
