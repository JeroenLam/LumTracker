"""Radarr connector: contract, connection test, import, add/monitor, media info.

Remote answers are hand-written fixtures (``tests/fixtures/radarr``), served through
``httpx.MockTransport``; the sandbox has no Radarr to record from.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from arr_fakes import API_KEY, FakeServarr, add_media, entries, fixture, make_aggregation
from integration_contract import IntegrationContract, make_context, make_session_factory
from lumtracker.integrations import ConflictPolicy, Integration, IntegrationError, SyncContext
from lumtracker.integrations.base import MediaRef
from lumtracker.integrations.connectors.radarr import RadarrConfig, RadarrIntegration
from lumtracker.models import LibraryStatus, MediaType


def make(api: FakeServarr, **config: Any) -> RadarrIntegration:
    settings: dict[str, Any] = {
        "base_url": "http://radarr.lan:7878",
        "api_key": API_KEY,
        "root_folder_path": "/movies",
        "quality_profile_id": 6,
        **config,
    }

    async def instant(_: float) -> None:
        return None

    return RadarrIntegration(
        RadarrConfig(**settings), transport=httpx.MockTransport(api), sleep=instant
    )


@pytest.fixture
def api() -> FakeServarr:
    return FakeServarr("radarr", "/api/v3/movie")


@pytest.fixture
async def ctx(tmp_path: Path) -> AsyncIterator[SyncContext]:
    engine, factory, user_id = await make_session_factory(tmp_path / "radarr.db")
    context = make_context(factory, user_id)
    context.aggregation = make_aggregation()
    yield context
    await engine.dispose()


class TestRadarrContract(IntegrationContract):
    @pytest.fixture
    def integration(self) -> Integration[Any]:
        return make(FakeServarr("radarr", "/api/v3/movie"))

    @pytest.fixture
    def broken_integration(self) -> Integration[Any]:
        return make(FakeServarr("radarr", "/api/v3/movie"), api_key="wrong-key-0123456789")

    @pytest.fixture
    async def ctx(self, tmp_path: Path) -> AsyncIterator[SyncContext]:
        engine, factory, user_id = await make_session_factory(tmp_path / "contract.db")
        context = make_context(factory, user_id)
        context.aggregation = make_aggregation()
        yield context
        await engine.dispose()


async def test_connection_shows_version_and_choices(api: FakeServarr) -> None:
    status = await make(api, tags="2").test_connection()
    assert status.ok and "5.11.0.9244" in status.message
    assert status.details["root_folders"] == "/movies"
    assert status.details["quality_profiles"] == "1 = Any, 6 = HD - 720p/1080p"
    assert status.details["tags"] == "2 = lumtracker"
    assert "language_profiles" not in status.details
    assert "/api/v3/languageprofile" not in api.paths()


async def test_connection_problems(api: FakeServarr) -> None:
    bad = await make(api, quality_profile_id=3).test_connection()
    assert not bad.ok and "quality profile 3" in bad.message
    api.docs["/api/v3/system/status"]["appName"] = "Sonarr"
    assert "Sonarr" in (await make(api).test_connection()).message
    api.status_for["/api/v3/system/status"] = 401
    denied = await make(api).test_connection()
    assert not denied.ok and API_KEY not in denied.message


async def test_import_matches_creates_and_reports(api: FakeServarr, ctx: SyncContext) -> None:
    await add_media(
        ctx.session_factory, MediaType.MOVIE, "Local Only Film", {"tmdb": "555555", "imdb": "tt5"}
    )
    await add_media(ctx.session_factory, MediaType.MOVIE, "Imdb Film", {"imdb": "tt7777777"})
    result = await make(api).sync_in(ctx)
    # The Matrix and the sparse film come from TMDB fixtures; two are known locally (by TMDB id
    # and by IMDb id; the latter is unmonitored -> paused); "Downloading Film" has no
    # local item and no TMDB fixture.
    assert (result.created, result.failed) == (4, 1)
    assert result.errors[0].item == "Downloading Film"
    stored = await entries(ctx)
    assert stored["The Matrix"] is LibraryStatus.PLANNING
    assert stored["Imdb Film"] is LibraryStatus.PAUSED
    assert stored["Local Only Film"] is LibraryStatus.PLANNING
    again = await make(api).sync_in(ctx)
    assert (again.created, again.skipped, again.failed) == (0, 4, 1)


async def test_import_unmatched_without_tmdb_item(api: FakeServarr, ctx: SyncContext) -> None:
    api.docs["/api/v3/movie"] = [{"id": 30, "title": "No Ids", "monitored": True}]
    result = await make(api).sync_in(ctx)
    assert result.failed == 1 and "unmatched" in result.errors[0].message


async def test_import_conflict_policy(api: FakeServarr, ctx: SyncContext) -> None:
    api.docs["/api/v3/movie"] = [m for m in api.docs["/api/v3/movie"] if m["id"] == 23]
    await add_media(
        ctx.session_factory,
        MediaType.MOVIE,
        "Not Wanted Film",
        {"tmdb": "777777"},
        user_id=ctx.user_id,
        status=LibraryStatus.PLANNING,
    )
    assert (await make(api).sync_in(ctx)).conflicts == 1
    assert (await entries(ctx))["Not Wanted Film"] is LibraryStatus.PLANNING
    ctx.conflict_policy = ConflictPolicy.REMOTE_WINS
    assert (await make(api).sync_in(ctx)).updated == 1
    assert (await entries(ctx))["Not Wanted Film"] is LibraryStatus.PAUSED


async def test_import_fails_whole_run_on_bad_key_and_without_aggregation(
    api: FakeServarr, ctx: SyncContext
) -> None:
    with pytest.raises(IntegrationError, match="rejected the API key") as info:
        await make(api, api_key="some-other-key-12345").sync_in(ctx)
    assert "some-other-key-12345" not in str(info.value)
    ctx.aggregation = None
    with pytest.raises(IntegrationError, match="aggregation"):
        await make(api).sync_in(ctx)


async def test_add_flow_is_idempotent(api: FakeServarr, ctx: SyncContext) -> None:
    api.docs["/api/v3/movie"] = []
    api.docs_q[("/api/v3/movie/lookup", "term=tmdb:603")] = fixture(
        "radarr", "lookup_tmdb_603.json"
    )
    await add_media(
        ctx.session_factory, MediaType.MOVIE, "The Matrix", {"tmdb": "603"}, user_id=ctx.user_id
    )
    await add_media(
        ctx.session_factory, MediaType.MOVIE, "No Tmdb", {"imdb": "tt1"}, user_id=ctx.user_id
    )
    await add_media(
        ctx.session_factory, MediaType.SERIES, "A Series", {"tvdb": "1"}, user_id=ctx.user_id
    )
    result = await make(api, tags="2", minimum_availability="inCinemas").sync_out(ctx)
    assert (result.created, result.skipped, result.failed) == (1, 1, 0)
    body = api.posted[0]
    assert body["tmdbId"] == 603 and "id" not in body and body["monitored"] is True
    assert body["rootFolderPath"] == "/movies" and body["qualityProfileId"] == 6
    assert body["tags"] == [2] and body["minimumAvailability"] == "inCinemas"
    assert body["addOptions"] == {"monitor": "movieOnly", "searchForMovie": True}
    assert (await make(api).sync_out(ctx)).created == 0 and len(api.posted) == 1


async def test_add_without_search_and_unknown_movie(api: FakeServarr, ctx: SyncContext) -> None:
    api.docs["/api/v3/movie"] = []
    api.docs_q[("/api/v3/movie/lookup", "term=tmdb:603")] = fixture(
        "radarr", "lookup_tmdb_603.json"
    )
    await add_media(
        ctx.session_factory,
        MediaType.MOVIE,
        "The Matrix",
        {"tmdb": "603"},
        user_id=ctx.user_id,
        status=LibraryStatus.CURRENT,
    )
    await add_media(
        ctx.session_factory, MediaType.MOVIE, "Unknown", {"tmdb": "1"}, user_id=ctx.user_id
    )
    api.docs_q[("/api/v3/movie/lookup", "term=tmdb:1")] = []
    result = await make(api, search_on_add=False).sync_out(ctx)
    assert (result.created, result.failed) == (1, 1)
    assert api.posted[0]["addOptions"]["searchForMovie"] is False
    assert "does not know TMDB id 1" in result.errors[0].message


async def test_export_monitors_according_to_policy(api: FakeServarr, ctx: SyncContext) -> None:
    await add_media(
        ctx.session_factory,
        MediaType.MOVIE,
        "Not Wanted Film",
        {"tmdb": "777777"},
        user_id=ctx.user_id,
    )
    ctx.conflict_policy = ConflictPolicy.REMOTE_WINS
    result = await make(api).sync_out(ctx)
    assert (result.conflicts, result.updated, len(api.put)) == (1, 0, 0)
    ctx.conflict_policy = ConflictPolicy.LUMTRACKER_WINS
    result = await make(api).sync_out(ctx)
    assert (result.conflicts, result.updated) == (1, 1)
    assert api.put[0][0] == "/api/v3/movie/23" and api.put[0][1]["monitored"] is True


async def test_export_requires_settings(api: FakeServarr, ctx: SyncContext) -> None:
    with pytest.raises(IntegrationError, match="root folder"):
        await make(api, root_folder_path=None).sync_out(ctx)


def ref(media_type: str = "movie", **ids: str) -> MediaRef:
    return MediaRef(1, media_type, "A Film", ids)


async def test_media_info_states(api: FakeServarr) -> None:
    radarr = make(api)
    cases = {
        "603": ("available", "Downloaded (Bluray-1080p)", "available"),
        "999001": ("monitored", "Monitored, waiting for release", "missing"),
        "777777": ("missing", "Not downloaded (not monitored)", "unmonitored"),
        "555555": ("missing", "Not downloaded", "missing"),
        "444444": ("downloading", "Downloading", "downloading"),
    }
    for tmdb, (status, summary, unit) in cases.items():
        info = await radarr.media_info(ref(tmdb=tmdb))
        assert info is not None, tmdb
        assert (info.status, info.summary) == (status, summary), tmdb
        assert [(u.season_number, u.number, u.state) for u in info.units] == [(0, 1.0, unit)]
    info = await radarr.media_info(ref(tmdb="603"))
    assert info is not None
    assert [(link.label, link.url) for link in info.links] == [
        ("Open in Radarr", "http://radarr.lan:7878/movie/603")
    ]


async def test_media_info_lookup_rules(api: FakeServarr) -> None:
    radarr = make(api)
    assert await radarr.media_info(ref("series", tvdb="1")) is None
    assert await radarr.media_info(ref(tmdb="424242")) is None
    api.requests.clear()
    assert await radarr.media_info(ref()) is None  # no usable id: no request at all
    assert not api.requests
    by_imdb = await radarr.media_info(ref(imdb="tt0133093"))
    assert by_imdb is not None and by_imdb.status == "available"
    assert await radarr.media_info(ref(imdb="tt0")) is None
    api.ignore_filters = True  # an instance that ignores ?tmdbId= must not mislead us
    assert await radarr.media_info(ref(tmdb="424242")) is None


async def test_media_info_file_without_quality_and_queue_errors(api: FakeServarr) -> None:
    del api.docs["/api/v3/movie"][0]["movieFile"]
    api.status_for["/api/v3/queue"] = 503
    info = await make(api).media_info(ref(tmdb="603"))
    assert info is not None and info.summary == "Downloaded"
    api.docs["/api/v3/movie"][0]["movieFile"] = {"quality": "weird"}
    again = await make(api).media_info(ref(tmdb="603"))
    assert again is not None and again.summary == "Downloaded"
