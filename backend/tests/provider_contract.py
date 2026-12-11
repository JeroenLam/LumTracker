"""Reusable contract tests every :class:`MetadataProvider` must pass.

Usage in a provider's test module::

    class TestAniListContract(ProviderContract):
        samples = [Sample(MediaType.ANIME, "frieren", known_id="154587", unknown_id="0")]

        @pytest.fixture
        def provider(self) -> MetadataProvider:
            return AniListProvider(transport=fixture_transport())

Tests must never hit the live network: back the provider with recorded fixtures
(``httpx.MockTransport``).
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from lumtracker.models.enums import MediaType
from lumtracker.providers import (
    MediaDetails,
    MetadataProvider,
    NotFound,
    SearchResult,
    UnitInfo,
    UnsupportedMediaType,
)


@dataclass(frozen=True)
class Sample:
    """A known-good query/id pair for one media type, plus an id that does not exist."""

    media_type: MediaType
    query: str
    known_id: str
    unknown_id: str


class ProviderContract:
    """Subclass, set ``samples`` and override the ``provider`` fixture."""

    samples: list[Sample] = []

    @pytest.fixture
    def provider(self) -> MetadataProvider:  # pragma: no cover - overridden
        raise NotImplementedError

    # -- identity & capabilities ----------------------------------------------------

    def test_declares_identity(self, provider: MetadataProvider) -> None:
        assert provider.name == provider.name.lower()
        assert provider.name.replace("_", "").isalnum()
        assert provider.display_name
        assert provider.capabilities.media_types

    def test_samples_cover_every_supported_media_type(self, provider: MetadataProvider) -> None:
        assert {s.media_type for s in self.samples} == set(provider.capabilities.media_types)

    # -- search ---------------------------------------------------------------------

    async def test_search_returns_well_formed_results(self, provider: MetadataProvider) -> None:
        for s in self.samples:
            results = await provider.search(s.query, s.media_type)
            assert results, f"no results for {s.query!r}"
            for r in results:
                assert isinstance(r, SearchResult)
                assert r.provider == provider.name
                assert r.media_type == s.media_type
                assert isinstance(r.external_id, str) and r.external_id
                assert r.title.strip()

    async def test_search_respects_limit(self, provider: MetadataProvider) -> None:
        for s in self.samples:
            assert len(await provider.search(s.query, s.media_type, limit=1)) <= 1

    async def test_search_without_matches_is_empty_not_an_error(
        self, provider: MetadataProvider
    ) -> None:
        for s in self.samples:
            assert await provider.search("zzzz-no-such-title-zzzz", s.media_type) == []

    # -- details --------------------------------------------------------------------

    async def test_get_returns_matching_details(self, provider: MetadataProvider) -> None:
        for s in self.samples:
            details = await provider.get(s.known_id, s.media_type)
            assert isinstance(details, MediaDetails)
            assert details.provider == provider.name
            assert details.external_id == s.known_id
            assert details.media_type == s.media_type
            assert details.title.strip()
            assert provider.name not in details.cross_references, "cross refs are *other* sources"

    async def test_get_unknown_id_raises_not_found(self, provider: MetadataProvider) -> None:
        for s in self.samples:
            with pytest.raises(NotFound):
                await provider.get(s.unknown_id, s.media_type)

    # -- units ----------------------------------------------------------------------

    async def test_units_match_declared_capability(self, provider: MetadataProvider) -> None:
        for s in self.samples:
            units = await provider.get_units(s.known_id, s.media_type)
            assert all(isinstance(u, UnitInfo) for u in units)
            if not provider.capabilities.has_units:
                assert units == []
            else:
                numbers = [(u.kind, u.season_number, u.number) for u in units]
                assert len(numbers) == len(set(numbers)), "duplicate units"

    # -- media-type handling --------------------------------------------------------

    async def test_unsupported_media_type_is_rejected(self, provider: MetadataProvider) -> None:
        unsupported = [t for t in MediaType if not provider.supports(t)]
        if not unsupported:
            pytest.skip("provider supports every media type")
        with pytest.raises(UnsupportedMediaType):
            await provider.search("anything", unsupported[0])
        with pytest.raises(UnsupportedMediaType):
            await provider.get("1", unsupported[0])

    # -- lifecycle ------------------------------------------------------------------

    async def test_aclose_is_idempotent(self, provider: MetadataProvider) -> None:
        await provider.aclose()
        await provider.aclose()
