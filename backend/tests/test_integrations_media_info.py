"""Per-media integration info: connector capability, engine fan-out and the HTTP endpoint."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient
from pydantic import Field

from lumtracker.integrations import Capabilities, Integration
from lumtracker.integrations import engine as engine_module
from lumtracker.integrations.base import ConnectionStatus, MediaInfo, MediaRef
from lumtracker.integrations.errors import NotSupported
from lumtracker.integrations.registry import check_integration_class
from lumtracker.integrations.schema import IntegrationConfig
from lumtracker.integrations.testing import (
    ExampleIntegration,
    ExampleRemote,
    RemoteItem,
)
from lumtracker.models import ExternalId, LibraryStatus, Media, MediaType

KEY = "k-correct-123"
BASE = "/api/integrations"


@pytest.fixture
def api(auth_client: TestClient) -> Iterator[TestClient]:
    ExampleIntegration.remote = ExampleRemote()
    auth_client.app.state.integrations.classes["example"] = ExampleIntegration  # type: ignore[attr-defined]
    yield auth_client


def make_instance(c: TestClient, name: str = "Main", enabled: bool = True) -> dict[str, Any]:
    r = c.post(
        f"{BASE}/instances",
        json={
            "integration_id": "example",
            "name": name,
            "config": {"base_url": "http://srv", "api_key": KEY},
            "direction": "in",
            "conflict_policy": "newest_wins",
            "enabled": enabled,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


def seed_media(c: TestClient, ext: str | None = "e1") -> int:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> int:
        async with factory() as s:
            media = Media(media_type=MediaType.ANIME, title="Frieren")
            media.titles = []
            media.external_ids = (
                [ExternalId(provider="example", media_type=MediaType.ANIME, external_id=ext)]
                if ext
                else []
            )
            s.add(media)
            await s.commit()
            return media.id

    return int(c.portal.call(run))  # type: ignore[union-attr]


def put_remote(ext: str = "e1") -> None:
    ExampleIntegration.remote.items[ext] = RemoteItem(LibraryStatus.CURRENT, 1, None, None)


# -- the connector contract --------------------------------------------------------------------


class _Cfg(IntegrationConfig):
    url: str = Field(default="http://x")


def _connector(**caps: bool) -> type[Integration[_Cfg]]:
    class C(Integration[_Cfg]):
        id: ClassVar[str] = "c"
        name: ClassVar[str] = "C"
        description: ClassVar[str] = "d"
        config_model: ClassVar[type[IntegrationConfig]] = _Cfg
        capabilities: ClassVar[Capabilities] = Capabilities(**caps)

        async def test_connection(self) -> ConnectionStatus:
            return ConnectionStatus(True, "ok")

    return C


def test_flag_without_method_is_rejected() -> None:
    with pytest.raises(ValueError, match="media_info"):
        check_integration_class(_connector(supports_media_info=True))


def test_method_without_flag_is_rejected() -> None:
    cls = _connector(supports_in=True)

    async def media_info(self: Any, media: MediaRef) -> MediaInfo | None:
        return None

    async def sync_in(self: Any, ctx: Any) -> Any:
        return None

    cls.media_info = media_info  # type: ignore[method-assign]
    cls.sync_in = sync_in  # type: ignore[method-assign]
    with pytest.raises(ValueError, match="media_info"):
        check_integration_class(cls)


def test_media_info_alone_is_a_valid_capability() -> None:
    cls = _connector(supports_media_info=True)

    async def media_info(self: Any, media: MediaRef) -> MediaInfo | None:
        return None

    cls.media_info = media_info  # type: ignore[method-assign]
    check_integration_class(cls)


async def test_default_media_info_raises_not_supported() -> None:
    connector = _connector(supports_in=True)(_Cfg())
    with pytest.raises(NotSupported):
        await connector.media_info(MediaRef(1, "anime", "t", {}))


# -- the endpoint ------------------------------------------------------------------------------


def test_requires_authentication(client: TestClient) -> None:
    assert client.get("/api/media/1/integrations").status_code == 401


def test_unknown_media_is_404(api: TestClient) -> None:
    assert api.get("/api/media/999/integrations").status_code == 404


def test_no_instances_means_empty_list(api: TestClient) -> None:
    assert api.get(f"/api/media/{seed_media(api)}/integrations").json() == []


def test_returns_links_units_and_status(api: TestClient) -> None:
    inst = make_instance(api)
    put_remote()
    r = api.get(f"/api/media/{seed_media(api)}/integrations")
    assert r.status_code == 200
    (item,) = r.json()
    assert item["instance_id"] == inst["id"] and item["integration_id"] == "example"
    assert item["status"] == "available" and item["error"] is None
    assert item["links"] == [{"label": "Open in Example", "url": "http://srv/items/e1"}]
    assert item["units"] == [
        {"season_number": 0, "number": 1.0, "state": "available", "detail": None}
    ]
    assert KEY not in r.text


def test_media_the_remote_does_not_know_is_omitted(api: TestClient) -> None:
    make_instance(api)
    assert api.get(f"/api/media/{seed_media(api, 'nope')}/integrations").json() == []
    assert api.get(f"/api/media/{seed_media(api, None)}/integrations").json() == []


def test_disabled_instances_are_skipped(api: TestClient) -> None:
    make_instance(api, enabled=False)
    put_remote()
    assert api.get(f"/api/media/{seed_media(api)}/integrations").json() == []


def test_failing_instance_is_reported_not_raised_and_redacted(api: TestClient) -> None:
    make_instance(api, "Broken")
    make_instance(api, "Fine")
    put_remote()
    ExampleIntegration.remote.media_info_fails = True
    r = api.get(f"/api/media/{seed_media(api)}/integrations")
    assert r.status_code == 200
    assert {i["instance_name"] for i in r.json()} == {"Broken", "Fine"}
    assert all(i["error"] and i["status"] is None and i["links"] == [] for i in r.json())
    assert KEY not in r.text and "***" in r.text


def test_hanging_instance_times_out(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_module, "MEDIA_INFO_TIMEOUT_SECONDS", 0.05)
    make_instance(api)
    put_remote()
    ExampleIntegration.remote.media_info_hangs = True
    (item,) = api.get(f"/api/media/{seed_media(api)}/integrations").json()
    assert item["error"] == "timed out" and item["status"] is None


def test_instance_of_an_uninstalled_connector_is_ignored(api: TestClient) -> None:
    make_instance(api)
    put_remote()
    del api.app.state.integrations.classes["example"]  # type: ignore[attr-defined]
    assert api.get(f"/api/media/{seed_media(api)}/integrations").json() == []
