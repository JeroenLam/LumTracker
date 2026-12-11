"""Sonarr connector: contract, connection test, import, add/monitor, media info.

Remote answers are hand-written fixtures (``tests/fixtures/sonarr``), served through
``httpx.MockTransport``; the sandbox has no Sonarr to record from.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from arr_fakes import (
    API_KEY,
    FakeServarr,
    add_media,
    entries,
    fixture,
    make_aggregation,
)
from integration_contract import IntegrationContract, make_context, make_session_factory
from lumtracker.integrations import (
    ConflictPolicy,
    Integration,
    IntegrationError,
    SyncContext,
    SyncDirection,
)
from lumtracker.integrations.base import MediaRef
from lumtracker.integrations.connectors.sonarr import SonarrConfig, SonarrIntegration
from lumtracker.models import LibraryStatus, MediaType


def make(api: FakeServarr, **config: Any) -> SonarrIntegration:
    settings: dict[str, Any] = {
        "base_url": "http://sonarr.lan:8989",
        "api_key": API_KEY,
        "root_folder_path": "/tv",
        "quality_profile_id": 4,
        **config,
    }

    async def instant(_: float) -> None:
        return None

    return SonarrIntegration(
        SonarrConfig(**settings), transport=httpx.MockTransport(api), sleep=instant
    )


@pytest.fixture
def api() -> FakeServarr:
    return FakeServarr("sonarr", "/api/v3/series")


@pytest.fixture
async def ctx(tmp_path: Path) -> AsyncIterator[SyncContext]:
    engine, factory, user_id = await make_session_factory(tmp_path / "sonarr.db")
    context = make_context(factory, user_id)
    context.aggregation = make_aggregation()
    yield context
    await engine.dispose()


class TestSonarrContract(IntegrationContract):
    @pytest.fixture
    def api(self) -> FakeServarr:
        return FakeServarr("sonarr", "/api/v3/series")

    @pytest.fixture
    def integration(self, api: FakeServarr) -> Integration[Any]:
        return make(api)

    @pytest.fixture
    def broken_integration(self, api: FakeServarr) -> Integration[Any]:
        return make(api, api_key="wrong-key-0123456789")

    @pytest.fixture
    async def ctx(self, tmp_path: Path) -> AsyncIterator[SyncContext]:
        engine, factory, user_id = await make_session_factory(tmp_path / "contract.db")
        context = make_context(factory, user_id)
        context.aggregation = make_aggregation()
        yield context
        await engine.dispose()


# -- connection ------------------------------------------------------------------------


async def test_connection_shows_version_and_choices(api: FakeServarr) -> None:
    api.docs["/api/v3/languageprofile"] = fixture("sonarr", "languageprofile.json")
    status = await make(api, language_profile_id=1).test_connection()
    assert status.ok and "4.0.9.2244" in status.message
    d = status.details
    assert d["version"] == "4.0.9.2244"
    assert d["root_folders"] == "/tv/, /anime"
    assert d["quality_profiles"] == "1 = Any, 4 = HD-1080p"
    assert d["tags"] == "3 = lumtracker, 5 = kids"
    assert d["language_profiles"] == "1 = English"
    assert API_KEY not in repr(status)


async def test_connection_without_language_profiles_endpoint(api: FakeServarr) -> None:
    status = await make(api).test_connection()  # v4: /languageprofile is a 404
    assert status.ok and "language_profiles" not in status.details


async def test_connection_reports_unknown_choices(api: FakeServarr) -> None:
    status = await make(
        api, quality_profile_id=77, root_folder_path="/nowhere", tags="9"
    ).test_connection()
    assert not status.ok
    assert "quality profile 77" in status.message and "root folder" in status.message
    assert "tag 9" in status.message
    assert status.details["quality_profiles"]  # the choices are still shown


@pytest.mark.parametrize(
    ("status_code", "text"),
    [(401, "rejected the API key"), (500, "server error"), (404, "HTTP 404")],
)
async def test_connection_errors(api: FakeServarr, status_code: int, text: str) -> None:
    api.status_for["/api/v3/system/status"] = status_code
    status = await make(api).test_connection()
    assert not status.ok and text in status.message and API_KEY not in status.message


async def test_connection_wrong_key_does_not_leak(api: FakeServarr) -> None:
    status = await make(api, api_key="not-the-key-123456").test_connection()
    assert not status.ok and "not-the-key-123456" not in status.message


async def test_connection_timeout(api: FakeServarr) -> None:
    api.raise_for["/api/v3/system/status"] = httpx.ConnectTimeout("t")
    status = await make(api).test_connection()
    assert not status.ok and "timeout" in status.message


async def test_connection_wrong_app_and_garbage(api: FakeServarr) -> None:
    api.docs["/api/v3/system/status"]["appName"] = "Radarr"
    status = await make(api).test_connection()
    assert not status.ok and "Radarr" in status.message
    api.docs["/api/v3/system/status"] = ["nope"]
    assert not (await make(api).test_connection()).ok


# -- import ----------------------------------------------------------------------------


async def test_import_matches_creates_and_reports_unmatched(
    api: FakeServarr, ctx: SyncContext
) -> None:
    await add_media(ctx.session_factory, MediaType.SERIES, "Breaking Bad", {"tvdb": "81189"})
    result = await make(api).sync_in(ctx)
    # Severance came through TMDB, Breaking Bad was already known by its TVDB id (unmonitored
    # in Sonarr -> paused); the anime and the item with no TMDB id are reported.
    assert (result.created, result.updated, result.skipped, result.failed) == (2, 0, 0, 2)
    assert await entries(ctx) == {
        "Severance": LibraryStatus.PLANNING,
        "Breaking Bad": LibraryStatus.PAUSED,
    }
    by_item = {e.item: e.message for e in result.errors}
    assert "AniList/MAL" in by_item["Sousou no Frieren"]
    assert (
        "unmatched" in by_item["Obscure Local Show"]
        and "tvdb:100200" in by_item["Obscure Local Show"]
    )
    assert API_KEY not in str(by_item)

    # a second run is a no-op for matched items
    again = await make(api).sync_in(ctx)
    assert (again.created, again.skipped, again.failed) == (0, 2, 2)


async def test_import_anime_by_unique_title_and_ambiguity(
    api: FakeServarr, ctx: SyncContext
) -> None:
    await add_media(
        ctx.session_factory, MediaType.ANIME, "Frieren: Beyond Journey's End", {"anilist": "154587"}
    )
    api.docs["/api/v3/series"] = [s for s in api.docs["/api/v3/series"] if s["id"] == 13]
    result = await make(api).sync_in(ctx)
    assert result.created == 1 and result.failed == 0
    assert (await entries(ctx)) == {"Frieren: Beyond Journey's End": LibraryStatus.PLANNING}

    # a second local anime with the same title makes the match ambiguous: never guess
    await add_media(
        ctx.session_factory, MediaType.ANIME, "Frieren: Beyond Journey's End", {"mal": "52991"}
    )
    api.docs["/api/v3/series"][0]["id"] = 13
    ctx2 = make_context(ctx.session_factory, ctx.user_id + 1000)  # a user with no entries yet
    ctx2.aggregation = ctx.aggregation
    result = await make(api).sync_in(ctx2)
    assert result.created == 0 and result.failed == 1


async def test_import_anime_already_tracked_as_series(api: FakeServarr, ctx: SyncContext) -> None:
    await add_media(
        ctx.session_factory,
        MediaType.SERIES,
        "Sousou no Frieren",
        {"tvdb": "424536"},
        user_id=ctx.user_id,
    )
    api.docs["/api/v3/series"] = [s for s in api.docs["/api/v3/series"] if s["id"] == 13]
    result = await make(api).sync_in(ctx)
    assert (result.created, result.skipped, result.failed) == (0, 1, 0)


async def test_import_conflicts_follow_the_policy(api: FakeServarr, ctx: SyncContext) -> None:
    api.docs["/api/v3/series"] = [s for s in api.docs["/api/v3/series"] if s["id"] == 12]
    await add_media(
        ctx.session_factory,
        MediaType.SERIES,
        "Breaking Bad",
        {"tvdb": "81189"},
        user_id=ctx.user_id,
        status=LibraryStatus.CURRENT,
    )
    # lumtracker_wins (default): kept, but the conflict is counted
    result = await make(api).sync_in(ctx)
    assert (result.updated, result.skipped, result.conflicts) == (0, 1, 1)
    assert (await entries(ctx))["Breaking Bad"] is LibraryStatus.CURRENT
    # newest_wins: Sonarr has no change time, so LumTracker wins as well
    ctx.conflict_policy = ConflictPolicy.NEWEST_WINS
    assert (await make(api).sync_in(ctx)).updated == 0
    # remote_wins: the unmonitored series pauses the entry
    ctx.conflict_policy = ConflictPolicy.REMOTE_WINS
    result = await make(api).sync_in(ctx)
    assert (result.updated, result.conflicts) == (1, 1)
    assert (await entries(ctx))["Breaking Bad"] is LibraryStatus.PAUSED
    # a paused entry expresses no wish: nothing to decide
    result = await make(api).sync_in(ctx)
    assert (result.updated, result.conflicts, result.skipped) == (0, 0, 1)


async def test_import_one_bad_item_does_not_stop_the_run(
    api: FakeServarr, ctx: SyncContext
) -> None:
    await add_media(ctx.session_factory, MediaType.SERIES, "Breaking Bad", {"tvdb": "81189"})
    api.docs["/api/v3/series"].insert(0, {"id": 1, "title": "Weird", "tmdbId": 424242, "tvdbId": 1})
    result = await make(api).sync_in(ctx)  # tv/424242 is a 404 at TMDB
    assert result.failed == 3 and result.created == 2
    assert any(e.item == "Weird" for e in result.errors)


async def test_import_needs_aggregation_and_a_reachable_server(
    api: FakeServarr, ctx: SyncContext
) -> None:
    ctx.aggregation = None
    with pytest.raises(IntegrationError, match="aggregation"):
        await make(api).sync_in(ctx)
    ctx.aggregation = make_aggregation()
    api.status_for["/api/v3/series"] = 401
    with pytest.raises(IntegrationError, match="rejected the API key") as info:
        await make(api).sync_in(ctx)
    assert API_KEY not in str(info.value)


# -- add / monitor ---------------------------------------------------------------------


async def seed_tracked(ctx: SyncContext, status: LibraryStatus = LibraryStatus.PLANNING) -> None:
    await add_media(
        ctx.session_factory,
        MediaType.SERIES,
        "Breaking Bad",
        {"tvdb": "81189", "tmdb": "1396"},
        user_id=ctx.user_id,
        status=status,
    )


async def test_add_flow_is_idempotent(api: FakeServarr, ctx: SyncContext) -> None:
    api.docs["/api/v3/series"] = []
    api.docs_q[("/api/v3/series/lookup", "term=tvdb:81189")] = fixture(
        "sonarr", "lookup_tvdb_81189.json"
    )
    await seed_tracked(ctx)
    result = await make(
        api, tags="3", monitor="firstSeason", series_type="daily", language_profile_id=1
    ).sync_out(ctx)
    assert (result.created, result.failed) == (1, 0)
    body = api.posted[0]
    assert body["tvdbId"] == 81189 and "id" not in body
    assert body["rootFolderPath"] == "/tv" and body["qualityProfileId"] == 4
    assert body["tags"] == [3] and body["seriesType"] == "daily" and body["monitored"] is True
    assert body["languageProfileId"] == 1
    assert body["addOptions"] == {
        "monitor": "firstSeason",
        "searchForMissingEpisodes": True,
        "searchForCutoffUnmetEpisodes": False,
    }
    assert API_KEY not in str(body)
    # second run: it exists now
    again = await make(api).sync_out(ctx)
    assert (again.created, again.skipped) == (0, 1) and len(api.posted) == 1


async def test_anime_entries_are_added_as_anime_without_search(
    api: FakeServarr, ctx: SyncContext
) -> None:
    api.docs["/api/v3/series"] = []
    api.docs_q[("/api/v3/series/lookup", "term=tvdb:81189")] = fixture(
        "sonarr", "lookup_tvdb_81189.json"
    )
    await add_media(
        ctx.session_factory,
        MediaType.ANIME,
        "Whatever",
        {"tvdb": "81189"},
        user_id=ctx.user_id,
        status=LibraryStatus.CURRENT,
    )
    await make(api, search_on_add=False).sync_out(ctx)
    assert api.posted[0]["seriesType"] == "anime"
    assert api.posted[0]["addOptions"]["searchForMissingEpisodes"] is False
    assert "languageProfileId" not in api.posted[0]


async def test_export_skips_what_cannot_be_sent(
    api: FakeServarr, ctx: SyncContext, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    api.docs["/api/v3/series"] = []
    api.docs_q[("/api/v3/series/lookup", "term=tvdb:81189")] = fixture(
        "sonarr", "lookup_tvdb_81189.json"
    )
    api.docs_q[("/api/v3/series/lookup", "term=tvdb:555")] = []
    await seed_tracked(ctx)
    await add_media(
        ctx.session_factory,
        MediaType.ANIME,
        "Anime Without TVDB",
        {"anilist": "1"},
        user_id=ctx.user_id,
    )
    await add_media(
        ctx.session_factory,
        MediaType.SERIES,
        "Unknown To Sonarr",
        {"tvdb": "555"},
        user_id=ctx.user_id,
    )
    await add_media(
        ctx.session_factory,
        MediaType.SERIES,
        "Done",
        {"tvdb": "777"},
        user_id=ctx.user_id,
        status=LibraryStatus.COMPLETED,
    )
    await add_media(
        ctx.session_factory, MediaType.MOVIE, "A Movie", {"tmdb": "603"}, user_id=ctx.user_id
    )
    result = await make(api).sync_out(ctx)
    assert (result.created, result.skipped, result.failed) == (1, 1, 1)
    assert "does not know TVDB id 555" in result.errors[0].message
    assert ctx.state["skipped_without_id"] == ["Anime Without TVDB"]
    assert "Anime Without TVDB" in caplog.text and API_KEY not in caplog.text
    assert len(api.posted) == 1  # nothing for the completed series or the movie


async def test_export_requires_root_folder_and_profile(api: FakeServarr, ctx: SyncContext) -> None:
    with pytest.raises(IntegrationError, match="root folder and quality profile"):
        await make(api, root_folder_path=None, quality_profile_id=None).sync_out(ctx)
    with pytest.raises(IntegrationError, match="quality profile"):
        await make(api, quality_profile_id=None).sync_out(ctx)


async def test_export_monitors_unmonitored_series_according_to_policy(
    api: FakeServarr, ctx: SyncContext
) -> None:
    await seed_tracked(ctx, LibraryStatus.CURRENT)  # Breaking Bad is unmonitored in Sonarr
    for policy, expected_puts in (
        (ConflictPolicy.REMOTE_WINS, 0),
        (ConflictPolicy.LUMTRACKER_WINS, 1),
    ):
        api.put.clear()
        ctx.conflict_policy = policy
        result = await make(api).sync_out(ctx)
        assert result.conflicts == 1 and result.updated == expected_puts
        assert len(api.put) == expected_puts
    path, body = api.put[0]
    assert (
        path == "/api/v3/series/12"
        and body["monitored"] is True
        and body["title"] == "Breaking Bad"
    )
    # newest_wins also goes to LumTracker: Sonarr cannot say when it changed
    ctx.conflict_policy = ConflictPolicy.NEWEST_WINS
    assert (await make(api).sync_out(ctx)).updated == 1


async def test_export_leaves_monitored_and_unwanted_series_alone(
    api: FakeServarr, ctx: SyncContext
) -> None:
    await add_media(
        ctx.session_factory, MediaType.SERIES, "Severance", {"tvdb": "371980"}, user_id=ctx.user_id
    )  # monitored
    await add_media(
        ctx.session_factory,
        MediaType.SERIES,
        "Breaking Bad",
        {"tvdb": "81189"},
        user_id=ctx.user_id,
        status=LibraryStatus.DROPPED,
    )
    result = await make(api).sync_out(ctx)
    assert (result.skipped, result.updated, result.conflicts, result.created) == (1, 0, 0, 0)
    assert not api.put and not api.posted


async def test_export_errors_are_per_item(api: FakeServarr, ctx: SyncContext) -> None:
    api.docs_q[("/api/v3/series/lookup", "term=tvdb:81189")] = fixture(
        "sonarr", "lookup_tvdb_81189.json"
    )
    api.docs["/api/v3/series"] = []
    api.status_for["/api/v3/series"] = 400  # POST rejected
    await seed_tracked(ctx)
    with pytest.raises(IntegrationError):  # the initial listing fails: whole run
        await make(api).sync_out(ctx)
    api.status_for.clear()
    api.docs_q[("/api/v3/series/lookup", "term=tvdb:81189")] = [{"tvdbId": 5}]  # wrong item back
    result = await make(api).sync_out(ctx)
    assert result.failed == 1 and "does not know TVDB id 81189" in result.errors[0].message


# -- media info ------------------------------------------------------------------------


def ref(media_type: str = "series", title: str = "Severance", **ids: str) -> MediaRef:
    return MediaRef(1, media_type, title, ids)


async def test_media_info_partial_with_downloading_episode(api: FakeServarr) -> None:
    api.docs_q[("/api/v3/episode", "seriesId=11")] = fixture("sonarr", "episodes_11.json")
    info = await make(api).media_info(ref(tvdb="371980", tmdb="95396"))
    assert info is not None
    assert info.status == "downloading"
    assert info.summary == "6 of 9 episodes downloaded, 1 downloading"
    assert [(link.label, link.url) for link in info.links] == [
        ("Open in Sonarr", "http://sonarr.lan:8989/series/severance")
    ]
    states = {(u.season_number, u.number): u.state for u in info.units}
    assert states == {
        (1, 1.0): "available",
        (1, 2.0): "available",
        (1, 3.0): "downloading",
        (1, 4.0): "missing",
        (1, 5.0): "unmonitored",
    }  # specials (season 0) are left out


async def test_media_info_status_values(api: FakeServarr) -> None:
    api.docs["/api/v3/queue"] = {"totalRecords": 0, "records": []}
    sonarr = make(api)
    series = api.docs["/api/v3/series"]
    series[0]["statistics"].update(episodeFileCount=9, episodeCount=9)
    assert (await sonarr.media_info(ref(tvdb="371980"))).status == "available"  # type: ignore[union-attr]
    series[0]["statistics"].update(episodeFileCount=4)
    assert (await sonarr.media_info(ref(tvdb="371980"))).status == "partial"  # type: ignore[union-attr]
    series[0]["statistics"].update(episodeFileCount=0)
    assert (await sonarr.media_info(ref(tvdb="371980"))).status == "missing"  # type: ignore[union-attr]
    # nothing aired yet but monitored
    info = await sonarr.media_info(ref("anime", tmdb="209867"))
    assert info is not None and info.status == "monitored"
    # unmonitored, fully downloaded: still available, and says so
    info = await sonarr.media_info(ref(tvdb="81189"))
    assert (
        info is not None and info.status == "available" and "not monitored" in (info.summary or "")
    )


async def test_media_info_queue_failure_only_loses_the_downloading_detail(api: FakeServarr) -> None:
    api.status_for["/api/v3/queue"] = 500
    api.status_for["/api/v3/episode"] = 500
    info = await make(api).media_info(ref(tvdb="371980"))
    assert info is not None and info.status == "partial" and info.units == []


async def test_media_info_lookup_rules(api: FakeServarr) -> None:
    sonarr = make(api)
    assert await sonarr.media_info(ref("movie", tmdb="603")) is None  # not ours
    assert await sonarr.media_info(ref(tvdb="424242")) is None  # not in Sonarr
    assert await sonarr.media_info(ref(imdb="tt11280740")) is None  # series: ids only
    assert not [p for p in api.paths() if p != "/api/v3/series"]
    # an old Sonarr that ignores ?tvdbId= and returns everything must not give a wrong match
    api.ignore_filters = True
    assert await sonarr.media_info(ref(tvdb="424242")) is None
    info = await sonarr.media_info(ref(tvdb="371980"))
    assert info is not None and "6 of 9" in (info.summary or "")


async def test_media_info_anime_falls_back_to_a_unique_title(api: FakeServarr) -> None:
    sonarr = make(api)
    info = await sonarr.media_info(ref("anime", "Frieren: Beyond Journey's End", anilist="154587"))
    assert info is not None and info.links[0].url.endswith("/series/sousou-no-frieren")
    assert await sonarr.media_info(ref("anime", "Some Other Anime", anilist="1")) is None
    api.docs["/api/v3/series"].append({**api.docs["/api/v3/series"][2], "id": 99})
    assert (
        await sonarr.media_info(ref("anime", "Sousou no Frieren", mal="52991")) is None
    )  # ambiguous


async def test_media_info_without_slug_has_no_link_and_errors_propagate(api: FakeServarr) -> None:
    del api.docs["/api/v3/series"][0]["titleSlug"]
    info = await make(api).media_info(ref(tvdb="371980"))
    assert info is not None and info.links == []
    api.status_for["/api/v3/series"] = 401
    with pytest.raises(IntegrationError, match="rejected the API key"):
        await make(api).media_info(ref(tvdb="371980"))


def test_direction_enum_is_importable() -> None:
    assert SyncDirection.BOTH


async def test_import_anime_matches_an_alternative_title(
    api: FakeServarr, ctx: SyncContext
) -> None:
    from lumtracker.models import MediaTitle
    from lumtracker.models.enums import TitleKind

    media_id = await add_media(
        ctx.session_factory, MediaType.ANIME, "Frieren", {"anilist": "154587"}
    )
    async with ctx.session_factory() as session:
        session.add(
            MediaTitle(media_id=media_id, kind=TitleKind.ENGLISH, title="Sousou no Frieren")
        )
        await session.commit()
    api.docs["/api/v3/series"] = [s for s in api.docs["/api/v3/series"] if s["id"] == 13]
    result = await make(api).sync_in(ctx)
    assert (result.created, result.failed) == (1, 0)
    assert await entries(ctx) == {"Frieren": LibraryStatus.PLANNING}
