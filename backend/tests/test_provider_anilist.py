"""AniList provider tests, replayed from fixtures (never the live network).

The fixtures in ``tests/fixtures/anilist`` are hand-written to AniList's documented GraphQL
schema; they were not recorded from the live API.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    MediaFormat,
    MediaType,
    RelationType,
    ReleaseStatus,
    TitleKind,
    UnitKind,
)
from lumtracker.providers import (
    MediaDetails,
    MetadataProvider,
    NotFound,
    ProviderConfigError,
    ProviderError,
    ProviderUnavailable,
    UnsupportedMediaType,
)
from lumtracker.providers.sources.anilist import AniListProvider, clean_description
from provider_contract import ProviderContract, Sample

FIXTURES = Path(__file__).parent / "fixtures" / "anilist"
Handler = Callable[[dict[str, Any], httpx.Request], httpx.Response]


def load(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def reply(data: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=data)


MEDIA_FIXTURES = {154587: "media_154587", 30002: "media_30002", 105398: "media_105398"}
UNIT_FIXTURES = {154587: "units_154587"}


def fixture_handler(body: dict[str, Any], request: httpx.Request) -> httpx.Response:
    """Route a GraphQL request to a fixture by query shape and variables."""
    query, variables = body["query"], body["variables"]
    if "airingSchedule" in query:
        name = UNIT_FIXTURES.get(variables["id"])
        return reply(load(name)) if name else reply(load("not_found"), 404)
    if "Page(" in query:
        if "zzzz" in variables["q"]:
            return reply(load("search_empty"))
        data = load("search_anime" if variables["type"] == "ANIME" else "search_manga")
        data["data"]["Page"]["media"] = data["data"]["Page"]["media"][: variables["limit"]]
        return reply(data)
    name = MEDIA_FIXTURES.get(variables["id"])
    return reply(load(name)) if name else reply(load("not_found"), 404)


def make(handler: Handler = fixture_handler, **options: Any) -> tuple[AniListProvider, list[Any]]:
    seen: list[Any] = []

    def transport_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append((request, body))
        return handler(body, request)

    provider = AniListProvider(options, transport=httpx.MockTransport(transport_handler))
    return provider, seen


def media_with(name: str = "media_154587", **patch: Any) -> Handler:
    """Serve a fixture's Media with fields overridden."""

    def handler(body: dict[str, Any], request: httpx.Request) -> httpx.Response:
        data = copy.deepcopy(load(name))
        data["data"]["Media"].update(patch)
        return reply(data)

    return handler


async def details(
    handler: Handler, media_type: MediaType = MediaType.ANIME, id_: str = "154587"
) -> MediaDetails:
    provider, _ = make(handler)
    return await provider.get(id_, media_type)


class TestAniListContract(ProviderContract):
    samples = [
        Sample(MediaType.ANIME, "frieren", known_id="154587", unknown_id="1"),
        Sample(MediaType.MANGA, "berserk", known_id="30002", unknown_id="1"),
    ]

    @pytest.fixture
    def provider(self) -> MetadataProvider:
        return make()[0]


class TestIdentity:
    def test_capabilities(self) -> None:
        caps = AniListProvider.capabilities
        assert AniListProvider.name == "anilist"
        assert AniListProvider.display_name == "AniList"
        assert caps.media_types == {MediaType.ANIME, MediaType.MANGA}
        assert caps.has_units and caps.has_schedule and not caps.requires_api_key
        assert "rate_limit_per_minute" in caps.options

    def test_registered(self) -> None:
        from lumtracker.providers import registered_provider_classes

        assert registered_provider_classes()["anilist"] is AniListProvider


class TestSearch:
    async def test_maps_results(self) -> None:
        provider, _ = make()
        results = await provider.search("frieren", MediaType.ANIME)
        first = results[0]
        assert first.external_id == "154587"
        assert first.title == "Sousou no Frieren"  # romaji preferred
        assert first.format is MediaFormat.TV
        assert first.year == 2023
        assert first.cover_url and first.cover_url.startswith("https://")
        assert first.url == "https://anilist.co/anime/154587"
        # romaji missing -> english; both missing -> native; null year/cover tolerated
        assert results[1].title == "Frieren: Beyond Journey's End Season 2"
        assert results[2].title == "葬送のフリーレン 特別編"
        assert results[2].year is None and results[2].cover_url is None
        assert results[2].format is MediaFormat.SPECIAL

    async def test_manhwa_in_search(self) -> None:
        provider, _ = make()
        results = await provider.search("solo", MediaType.MANGA)
        assert [r.format for r in results] == [MediaFormat.MANGA, MediaFormat.MANHWA]

    async def test_request_body(self) -> None:
        provider, seen = make()
        await provider.search("berserk", MediaType.MANGA, limit=5)
        request, body = seen[0]
        assert request.method == "POST"
        assert str(request.url).rstrip("/") == "https://graphql.anilist.co"
        assert body["variables"] == {"q": "berserk", "type": "MANGA", "limit": 5}
        assert "Page(perPage: $limit)" in body["query"]
        assert "sort: SEARCH_MATCH" in body["query"]

    async def test_limit_is_enforced_even_if_api_returns_more(self) -> None:
        provider, _ = make(lambda body, req: reply(load("search_anime")))
        assert len(await provider.search("x", MediaType.ANIME, limit=2)) == 2

    async def test_non_positive_limit_makes_no_request(self) -> None:
        provider, seen = make()
        assert await provider.search("x", MediaType.ANIME, limit=0) == []
        assert seen == []

    async def test_untitled_hits_are_skipped(self) -> None:
        data = {"data": {"Page": {"media": [{"id": 1, "title": {}}]}}}
        provider, _ = make(lambda body, req: reply(data))
        assert await provider.search("x", MediaType.ANIME) == []

    async def test_malformed_item_is_a_provider_error(self) -> None:
        data = {"data": {"Page": {"media": [{"title": {"romaji": "x"}}]}}}  # no id
        provider, _ = make(lambda body, req: reply(data))
        with pytest.raises(ProviderError):
            await provider.search("x", MediaType.ANIME)

    async def test_responses_are_cached(self) -> None:
        provider, seen = make()
        await provider.search("frieren", MediaType.ANIME)
        await provider.search("frieren", MediaType.ANIME)
        assert len(seen) == 1


class TestDetails:
    async def test_anime(self) -> None:
        provider, seen = make()
        d = await provider.get("154587", MediaType.ANIME)
        assert d.title == "Sousou no Frieren"
        assert d.format is MediaFormat.TV
        assert d.release_status is ReleaseStatus.FINISHED
        assert d.start_date == date(2023, 9, 29) and d.end_date == date(2024, 3, 22)
        assert (d.season, d.season_year) == ("fall", 2023)
        assert d.unit_count == 28 and d.volume_count is None
        assert d.unit_duration_minutes == 24
        assert d.country_of_origin == "JP" and d.is_adult is False
        assert d.average_score == 91
        assert d.genres == ("Adventure", "Drama", "Fantasy")
        assert d.url == "https://anilist.co/anime/154587"
        assert seen[0][1]["variables"] == {"id": 154587, "type": "ANIME"}
        assert "Media(id: $id, type: $type)" in seen[0][1]["query"]

    async def test_titles(self) -> None:
        d = await details(fixture_handler)
        by_kind = {(t.kind, t.title): t.language for t in d.titles}
        assert by_kind[(TitleKind.ROMAJI, "Sousou no Frieren")] == "ja-Latn"
        assert by_kind[(TitleKind.ENGLISH, "Frieren: Beyond Journey's End")] == "en"
        assert by_kind[(TitleKind.NATIVE, "葬送のフリーレン")] == "ja"
        assert (TitleKind.SYNONYM, "Frieren") in by_kind

    async def test_manga(self) -> None:
        d = await details(fixture_handler, MediaType.MANGA, "30002")
        assert d.format is MediaFormat.MANGA
        assert d.release_status is ReleaseStatus.HIATUS
        assert d.unit_count == 375 and d.volume_count == 42
        assert d.unit_duration_minutes is None
        assert d.is_adult is True
        assert d.start_date == date(1989, 8, 25)
        assert d.end_date is None
        assert d.season is None

    async def test_numeric_id_is_sent_as_int_and_ids_are_strings(self) -> None:
        d = await details(fixture_handler)
        assert d.external_id == "154587"

    async def test_non_numeric_id_is_not_found(self) -> None:
        provider, seen = make()
        with pytest.raises(NotFound):
            await provider.get("abc", MediaType.ANIME)
        assert seen == []

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("FINISHED", ReleaseStatus.FINISHED),
            ("RELEASING", ReleaseStatus.RELEASING),
            ("NOT_YET_RELEASED", ReleaseStatus.NOT_YET_RELEASED),
            ("CANCELLED", ReleaseStatus.CANCELLED),
            ("HIATUS", ReleaseStatus.HIATUS),
            ("SOMETHING_NEW", None),
            (None, None),
        ],
    )
    async def test_status_mapping(self, raw: str | None, expected: ReleaseStatus | None) -> None:
        assert (await details(media_with(status=raw))).release_status is expected

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("TV", MediaFormat.TV),
            ("TV_SHORT", MediaFormat.TV_SHORT),
            ("MOVIE", MediaFormat.MOVIE),
            ("SPECIAL", MediaFormat.SPECIAL),
            ("OVA", MediaFormat.OVA),
            ("ONA", MediaFormat.ONA),
            ("MUSIC", MediaFormat.MUSIC),
            ("FUTURE_FORMAT", MediaFormat.OTHER),
            (None, None),
        ],
    )
    async def test_anime_format_mapping(
        self, raw: str | None, expected: MediaFormat | None
    ) -> None:
        assert (await details(media_with(format=raw))).format is expected

    @pytest.mark.parametrize(
        ("raw", "country", "expected"),
        [
            ("MANGA", "JP", MediaFormat.MANGA),
            ("MANGA", "KR", MediaFormat.MANHWA),
            ("MANGA", "CN", MediaFormat.MANHUA),
            ("MANGA", "TW", MediaFormat.MANGA),
            ("NOVEL", "KR", MediaFormat.NOVEL),
            ("ONE_SHOT", "CN", MediaFormat.ONE_SHOT),
        ],
    )
    async def test_manga_format_mapping(
        self, raw: str, country: str, expected: MediaFormat
    ) -> None:
        handler = media_with("media_30002", format=raw, countryOfOrigin=country)
        d = await details(handler, MediaType.MANGA, "30002")
        assert d.format is expected
        assert d.country_of_origin == country

    async def test_manhwa_fixture(self) -> None:
        d = await details(fixture_handler, MediaType.MANGA, "105398")
        assert d.format is MediaFormat.MANHWA
        assert d.titles[2].language == "ko"
        assert d.description is None
        assert d.average_score is None
        assert [i.kind for i in d.images] == [ImageKind.COVER]  # falls back to "large"

    async def test_partial_dates_do_not_crash(self) -> None:
        d = await details(fixture_handler, MediaType.MANGA, "105398")
        assert d.start_date is None  # year+month only
        assert d.end_date is None  # year only
        handler = media_with(
            startDate={"year": None, "month": 5, "day": None},
            endDate={"year": 2024, "month": 2, "day": 31},  # impossible date
        )
        d = await details(handler)
        assert d.start_date is None and d.end_date is None
        assert (await details(media_with(startDate=None, endDate=None))).start_date is None

    async def test_season_is_lowercase(self) -> None:
        d = await details(media_with(season="SPRING", seasonYear=2024))
        assert (d.season, d.season_year) == ("spring", 2024)

    async def test_description_is_cleaned(self) -> None:
        d = await details(fixture_handler)
        assert d.description == (
            "The demon king has been defeated, and the victorious hero party returns home.\n\n"
            'Frieren, an elf mage, "outlives" her friends.\n\n(Source: Crunchyroll)'
        )

    async def test_tags_drop_spoilers(self) -> None:
        d = await details(fixture_handler)
        assert [t.name for t in d.tags] == ["Elf", "Heroic Fantasy"]
        assert d.tags[0].category == "Cast-Main Cast" and d.tags[0].rank == 92
        manga = await details(fixture_handler, MediaType.MANGA, "30002")
        assert [(t.name, t.is_adult) for t in manga.tags] == [("Gore", False), ("Rape", True)]

    async def test_images(self) -> None:
        d = await details(fixture_handler)
        assert [(i.kind, i.url.rsplit("/", 1)[-1]) for i in d.images] == [
            (ImageKind.COVER, "bx154587-n1fmjRv4JQUd.jpg"),
            (ImageKind.BANNER, "154587-ivXNJ23SM1xB.jpg"),
        ]
        assert "/cover/large/" in d.images[0].url  # extraLarge

    async def test_credits_anime(self) -> None:
        d = await details(fixture_handler)
        credits = {(c.name, c.kind, c.role, c.is_main) for c in d.credits}
        assert ("MADHOUSE", CreatorKind.COMPANY, CreditRole.STUDIO, True) in credits
        assert ("Aniplex", CreatorKind.COMPANY, CreditRole.PRODUCER, False) in credits
        assert ("Kanehito Yamada", CreatorKind.PERSON, CreditRole.AUTHOR, False) in credits
        # roles that are neither story nor art (Director, Illustration) are ignored
        assert len(credits) == 3

    async def test_credits_manga_story_and_art(self) -> None:
        d = await details(fixture_handler, MediaType.MANGA, "30002")
        credits = [(c.name, c.role) for c in d.credits]
        assert credits == [
            ("Kentaro Miura", CreditRole.AUTHOR),
            ("Kentaro Miura", CreditRole.ARTIST),
        ]  # "Story & Art" yields both, the duplicate "Story" row is deduplicated

    async def test_credits_with_missing_names_are_skipped(self) -> None:
        studios = {"edges": [{"isMain": True, "node": {"name": None}}]}
        staff = {"edges": [{"role": "Story", "node": {"name": {"full": None}}}]}
        assert (await details(media_with(studios=studios, staff=staff))).credits == ()

    async def test_relations_anime(self) -> None:
        d = await details(fixture_handler)
        rels = {r.external_id: r for r in d.relations}
        assert rels["118586"].relation_type is RelationType.ADAPTATION
        assert rels["118586"].media_type is MediaType.MANGA
        assert rels["118586"].title == "Sousou no Frieren"
        assert rels["170068"].relation_type is RelationType.SEQUEL
        assert rels["170068"].media_type is MediaType.ANIME
        assert rels["999002"].relation_type is RelationType.OTHER  # COMPILATION

    async def test_relations_manga(self) -> None:
        d = await details(fixture_handler, MediaType.MANGA, "30002")
        rels = {r.external_id: r.relation_type for r in d.relations}
        assert rels == {"33": RelationType.SOURCE, "1": RelationType.PARENT_STORY}

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("PREQUEL", RelationType.PREQUEL),
            ("SIDE_STORY", RelationType.SIDE_STORY),
            ("SPIN_OFF", RelationType.SPIN_OFF),
            ("ALTERNATIVE", RelationType.ALTERNATIVE),
            ("SUMMARY", RelationType.SUMMARY),
            ("CHARACTER", RelationType.CHARACTER),
            ("CONTAINS", RelationType.OTHER),
            ("OTHER", RelationType.OTHER),
        ],
    )
    async def test_relation_type_mapping(self, raw: str, expected: RelationType) -> None:
        edge = {"relationType": raw, "node": {"id": 7, "type": "ANIME", "title": {"native": "x"}}}
        d = await details(media_with(relations={"edges": [edge]}))
        assert d.relations[0].relation_type is expected

    async def test_relations_without_node_id_are_skipped(self) -> None:
        edges = [{"relationType": "SEQUEL", "node": {"id": None}}, {"relationType": "SEQUEL"}]
        assert (await details(media_with(relations={"edges": edges}))).relations == ()

    async def test_cross_references(self) -> None:
        d = await details(fixture_handler)
        assert d.cross_references == {"mal": "52991", "anidb": "17617"}
        manga = await details(fixture_handler, MediaType.MANGA, "30002")
        assert manga.cross_references == {
            "mal": "2",
            "mangadex": "801513ba-a712-498c-8f57-cae55b38cc92",
        }

    async def test_cross_references_absent(self) -> None:
        d = await details(media_with(idMal=None, externalLinks=None))
        assert d.cross_references == {}

    async def test_ann_link_is_recognised(self) -> None:
        links = [
            {
                "site": "ANN",
                "url": "https://www.animenewsnetwork.com/encyclopedia/anime.php?id=26599",
            }
        ]
        d = await details(media_with(idMal=None, externalLinks=links))
        assert d.cross_references == {"ann": "26599"}

    async def test_missing_title_is_a_provider_error(self) -> None:
        provider, _ = make(media_with(title={"romaji": None, "english": None, "native": None}))
        with pytest.raises(ProviderError):
            await provider.get("154587", MediaType.ANIME)


class TestDescriptionCleaning:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (None, None),
            ("", None),
            ("<br><br>", None),
            ("a<br>b", "a\nb"),
            ("a<BR/>b<br />c", "a\nb\nc"),
            ("<b>bold</b> &amp; <i>italic</i>", "bold & italic"),
            ("a<br><br><br><br>b", "a\n\nb"),
            ("  padded \r\n ", "padded"),
        ],
    )
    def test_clean(self, raw: str | None, expected: str | None) -> None:
        assert clean_description(raw) == expected


class TestUnits:
    async def test_schedule_and_filler_episodes(self) -> None:
        provider, seen = make()
        units = await provider.get_units("154587", MediaType.ANIME)
        assert [u.number for u in units] == [float(n) for n in range(1, 29)]
        assert all(u.kind is UnitKind.EPISODE and u.season_number == 0 for u in units)
        assert all(u.duration_minutes == 24 for u in units)
        assert units[0].released_at == datetime(2023, 9, 29, 15, 30, tzinfo=UTC)
        assert units[0].released_at is not None and units[0].released_at.tzinfo is not None
        assert units[1].released_at == datetime(2023, 10, 6, 15, 30, tzinfo=UTC)
        assert [u.released_at is not None for u in units[:4]] == [True, True, True, False]
        assert all(u.released_at is None for u in units[3:])
        assert seen[0][1]["variables"] == {"id": 154587, "type": "ANIME", "page": 1}

    async def test_unknown_episode_count_uses_schedule_only(self) -> None:
        data = load("units_154587")
        data["data"]["Media"]["episodes"] = None
        provider, _ = make(lambda body, req: reply(data))
        units = await provider.get_units("154587", MediaType.ANIME)
        assert [u.number for u in units] == [1.0, 2.0, 3.0]

    async def test_schedule_beyond_episode_count_is_kept(self) -> None:
        data = load("units_154587")
        data["data"]["Media"]["episodes"] = 2
        provider, _ = make(lambda body, req: reply(data))
        assert len(await provider.get_units("154587", MediaType.ANIME)) == 3

    async def test_paginated_schedule(self) -> None:
        def handler(body: dict[str, Any], request: httpx.Request) -> httpx.Response:
            page = body["variables"]["page"]
            nodes = [{"episode": page, "airingAt": 1696001400 + page}]
            return reply(
                {
                    "data": {
                        "Media": {
                            "episodes": None,
                            "duration": None,
                            "airingSchedule": {
                                "pageInfo": {"hasNextPage": page < 3},
                                "nodes": nodes + nodes,  # duplicates collapse
                            },
                        }
                    }
                }
            )

        provider, seen = make(handler)
        units = await provider.get_units("1", MediaType.ANIME)
        assert [u.number for u in units] == [1.0, 2.0, 3.0]
        assert len(seen) == 3

    async def test_no_schedule_no_count(self) -> None:
        data = {"data": {"Media": {"episodes": None, "duration": None, "airingSchedule": None}}}
        provider, _ = make(lambda body, req: reply(data))
        assert await provider.get_units("1", MediaType.ANIME) == []

    async def test_manga_has_no_units_and_makes_no_request(self) -> None:
        provider, seen = make()
        assert await provider.get_units("30002", MediaType.MANGA) == []
        assert seen == []

    async def test_unsupported_type(self) -> None:
        provider, _ = make()
        with pytest.raises(UnsupportedMediaType):
            await provider.get_units("1", MediaType.MOVIE)

    async def test_unknown_anime_is_not_found(self) -> None:
        provider, _ = make()
        with pytest.raises(NotFound):
            await provider.get_units("1", MediaType.ANIME)

    async def test_malformed_schedule(self) -> None:
        data = {"data": {"Media": {"episodes": 1, "airingSchedule": {"nodes": [{"episode": 1}]}}}}
        provider, _ = make(lambda body, req: reply(data))
        with pytest.raises(ProviderError):
            await provider.get_units("1", MediaType.ANIME)


class TestErrors:
    async def test_http_404_is_not_found(self) -> None:
        provider, _ = make()
        with pytest.raises(NotFound):
            await provider.get("1", MediaType.ANIME)

    async def test_200_with_null_media_is_not_found(self) -> None:
        provider, _ = make(lambda body, req: reply(load("media_null")))
        with pytest.raises(NotFound):
            await provider.get("1", MediaType.ANIME)

    async def test_200_with_errors_and_no_data_is_provider_error(self) -> None:
        provider, _ = make(lambda body, req: reply(load("errors_only")))
        with pytest.raises(ProviderError, match="Validation error") as info:
            await provider.get("1", MediaType.ANIME)
        assert not isinstance(info.value, NotFound)
        with pytest.raises(ProviderError):
            await provider.search("x", MediaType.ANIME)

    async def test_200_with_404_error_status_is_not_found(self) -> None:
        provider, _ = make(
            lambda body, req: reply({"errors": [{"message": "Not Found.", "status": 404}]})
        )
        with pytest.raises(NotFound):
            await provider.get("1", MediaType.ANIME)

    async def test_errors_with_data_still_return_the_data(self) -> None:
        data = load("media_154587")
        data["errors"] = [{"message": "partial failure", "status": 500}]
        provider, _ = make(lambda body, req: reply(data))
        assert (await provider.get("154587", MediaType.ANIME)).title == "Sousou no Frieren"

    @pytest.mark.parametrize("body", [[], "text", {}, {"data": None}, {"data": []}])
    async def test_garbage_bodies(self, body: Any) -> None:
        provider, _ = make(lambda b, r: reply(body))
        with pytest.raises(ProviderError):
            await provider.get("1", MediaType.ANIME)

    async def test_invalid_json_is_provider_error(self) -> None:
        provider, _ = make(lambda b, r: httpx.Response(200, content=b"<html>"))
        with pytest.raises(ProviderError):
            await provider.search("x", MediaType.ANIME)

    async def test_malformed_media_is_provider_error(self) -> None:
        provider, _ = make(media_with(tags=[{"rank": 1}]))  # tag without a name
        with pytest.raises(ProviderError):
            await provider.get("154587", MediaType.ANIME)

    async def test_server_error_becomes_provider_unavailable(self) -> None:
        provider, seen = make(lambda b, r: httpx.Response(503))

        async def no_sleep(_: float) -> None:
            return None

        provider._http._sleep = no_sleep
        with pytest.raises(ProviderUnavailable):
            await provider.search("x", MediaType.ANIME)
        assert len(seen) == 4  # initial attempt + 3 retries

    async def test_network_failure_never_leaks_httpx(self) -> None:
        def boom(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("down")

        provider = AniListProvider(transport=httpx.MockTransport(boom))

        async def no_sleep(_: float) -> None:
            return None

        provider._http._sleep = no_sleep
        with pytest.raises(ProviderUnavailable):
            await provider.get("1", MediaType.ANIME)

    async def test_unsupported_media_type_makes_no_request(self) -> None:
        provider, seen = make()
        with pytest.raises(UnsupportedMediaType):
            await provider.get("1", MediaType.SERIES)
        assert seen == []


class TestRateLimitOption:
    def test_default_is_90_per_minute(self) -> None:
        provider, _ = make()
        assert provider.rate_limit_per_minute == 90
        limiter = provider._http._rate_limiter
        assert limiter is not None and (limiter.max_calls, limiter.period) == (90, 60)

    def test_override(self) -> None:
        provider, _ = make(rate_limit_per_minute=30)
        limiter = provider._http._rate_limiter
        assert limiter is not None and limiter.max_calls == 30

    def test_string_value_from_env_is_accepted(self) -> None:
        assert make(rate_limit_per_minute="45")[0].rate_limit_per_minute == 45

    @pytest.mark.parametrize("bad", [0, -5, "many", None, [1]])
    def test_invalid_values_raise_config_error(self, bad: Any) -> None:
        with pytest.raises(ProviderConfigError):
            make(rate_limit_per_minute=bad)
