"""Tests for the tutorial connector (see docs/tutorial-adding-an-integration.md).

The connector lives in ``docs/examples/`` so the tutorial can quote it; this test loads it from
there and keeps it out of the production registry (it would otherwise show up in the UI).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from integration_contract import IntegrationContract
from lumtracker.integrations import registry
from lumtracker.integrations.base import MediaRef
from lumtracker.models import MediaType
from mediaserver_helpers import Env


def _load_example() -> Any:
    path = Path(__file__).resolve().parents[2] / "docs" / "examples" / "jellyfin_tutorial.py"
    before = dict(registry._CLASSES)
    spec = importlib.util.spec_from_file_location("jellyfin_tutorial_example", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # pydantic resolves annotations through sys.modules
    spec.loader.exec_module(module)
    registry._CLASSES.clear()
    registry._CLASSES.update(before)  # the example must not appear in the real connector list
    return module


_example = _load_example()
JellyfinTutorialConfig: Any = _example.JellyfinTutorialConfig
JellyfinTutorialIntegration: Any = _example.JellyfinTutorialIntegration

KEY = "tut-secret-key-123"
UID = "a" * 32
SERVER = "http://jf.test:8096"


class FakeJellyfin:
    """The smallest fake server that answers what the connector asks."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = [
            {
                "Id": "m1", "Name": "Dune", "Type": "Movie", "ProductionYear": 2021,
                "ProviderIds": {"Tmdb": "438631"},
                "UserData": {"Played": True, "LastPlayedDate": "2025-03-01T20:15:00Z"},
            },
            {
                "Id": "s1", "Name": "Severance", "Type": "Series", "ProductionYear": 2022,
                "ProviderIds": {"Tvdb": "371980"}, "UserData": {"Played": False},
            },
        ]  # fmt: skip
        self.episodes = [
            {"Id": "e1", "ParentIndexNumber": 1, "IndexNumber": 1,
             "UserData": {"Played": True, "LastPlayedDate": "2025-04-01T20:00:00Z"}},
            {"Id": "e2", "ParentIndexNumber": 1, "IndexNumber": 2, "UserData": {"Played": False}},
        ]  # fmt: skip
        self.pushed: list[tuple[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/System/Info/Public":
            return httpx.Response(200, json={"Version": "10.9.11"})
        if f'Token="{KEY}"' not in request.headers.get("authorization", ""):
            return httpx.Response(401)
        if path == f"/Users/{UID}":
            return httpx.Response(200, json={"Name": "alice"})
        if path == f"/Users/{UID}/Items":
            found = self.items
            wanted = request.url.params.get("AnyProviderIdEquals")
            if wanted:
                _, _, value = wanted.partition(".")
                found = [i for i in found if value in i["ProviderIds"].values()]
            return httpx.Response(200, json={"Items": found, "TotalRecordCount": len(found)})
        if path.startswith(f"/Users/{UID}/Items/"):
            wanted_id = path.rsplit("/", 1)[1]
            hit = next((i for i in self.items if i["Id"] == wanted_id), None)
            return httpx.Response(200, json=hit) if hit else httpx.Response(404)
        if path.startswith(f"/Users/{UID}/PlayedItems/"):
            self.pushed.append((request.method, path.rsplit("/", 1)[1]))
            return httpx.Response(200, json={})
        if path == "/Shows/s1/Episodes":
            return httpx.Response(200, json={"Items": self.episodes, "TotalRecordCount": 2})
        return httpx.Response(404)


def make(fake: FakeJellyfin, key: str = KEY) -> Any:
    config = JellyfinTutorialConfig(base_url=SERVER, api_key=key, user_id=UID)
    return JellyfinTutorialIntegration(config, transport=httpx.MockTransport(fake))


@pytest.fixture
def fake() -> FakeJellyfin:
    return FakeJellyfin()


class TestTutorialContract(IntegrationContract):
    @pytest.fixture
    def integration(self, fake: FakeJellyfin) -> Any:
        return make(fake)

    @pytest.fixture
    def broken_integration(self, fake: FakeJellyfin) -> Any:
        return make(fake, key="wrong-key-xyz")


async def test_connection_reports_version_and_user(fake: FakeJellyfin) -> None:
    status = await make(fake).test_connection()
    assert status.ok
    assert status.details == {"version": "10.9.11", "user": "alice"}


async def test_sync_in_imports_watched_episodes_and_movie(env: Env, fake: FakeJellyfin) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 3})
    _, movie = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    result = await make(fake).sync_in(env.ctx())
    assert result.failed == 0
    assert await env.watched(show) == {(1, 1.0)}
    assert await env.watched(movie) == {(0, 1.0)}


async def test_sync_out_pushes_what_was_watched_in_lumtracker(env: Env, fake: FakeJellyfin) -> None:
    _, show = await env.seed("Severance", ids={"tvdb": "371980"}, seasons={1: 3})
    await env.mark(show, [(1, 2.0)])
    result = await make(fake).sync_out(env.ctx())
    assert result.failed == 0
    assert ("POST", "e2") in fake.pushed


async def test_webhook_applies_one_movie(env: Env, fake: FakeJellyfin) -> None:
    _, movie = await env.seed("Dune", kind=MediaType.MOVIE, year=2021, ids={"tmdb": "438631"})
    result = await make(fake).handle_webhook(env.ctx(), {"ItemId": "m1"}, {})
    assert result.failed == 0
    assert await env.watched(movie) == {(0, 1.0)}


async def test_media_info_links_to_the_item(fake: FakeJellyfin) -> None:
    ref = MediaRef(1, "movie", "Dune", {"tmdb": "438631"})
    info = await make(fake).media_info(ref)
    assert info is not None
    assert info.links[0].url.endswith("details?id=m1")
    assert await make(fake).media_info(MediaRef(2, "movie", "Other", {"tmdb": "1"})) is None
