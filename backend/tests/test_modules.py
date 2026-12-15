"""Module registry, ``GET /api/modules`` and the hidden-modules preference."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from lumtracker.models import MediaType
from lumtracker.modules import MODULES, ModuleId, media_types_of, module_of, parse_module


def test_every_media_type_belongs_to_exactly_one_module() -> None:
    for media_type in MediaType:
        owners = [m.id for m in MODULES if media_type.value in m.media_types]
        assert len(owners) == 1, (media_type, owners)
        assert module_of(media_type) == owners[0]


def test_module_assignment_and_helpers() -> None:
    assert module_of("anime") == module_of("movie") == module_of("series") == ModuleId.WATCH
    assert module_of(MediaType.MANGA) == ModuleId.READ
    assert module_of(MediaType.BOOK) == ModuleId.READ
    assert media_types_of("watch") == ("anime", "movie", "series")
    assert media_types_of(ModuleId.GAMES) == ()
    assert [m.id.value for m in MODULES] == ["watch", "read", "games"]


def test_unknown_media_type_has_no_module() -> None:
    with pytest.raises(ValueError, match="no module"):
        module_of("podcast")


def test_parse_module() -> None:
    assert parse_module("read") is ModuleId.READ
    with pytest.raises(HTTPException) as exc:
        parse_module("music")
    assert exc.value.status_code == 422


def test_modules_endpoint_requires_auth(client: TestClient) -> None:
    assert client.get("/api/modules").status_code == 401


def test_modules_endpoint_lists_registry_all_enabled(auth_client: TestClient) -> None:
    assert auth_client.get("/api/modules").json() == [
        {
            "id": "watch",
            "label": "Watch",
            "media_types": ["anime", "movie", "series"],
            "enabled": True,
        },
        {"id": "read", "label": "Read", "media_types": ["manga", "book"], "enabled": True},
        {"id": "games", "label": "Games", "media_types": [], "enabled": True},
    ]


def test_hiding_modules_via_preferences(auth_client: TestClient) -> None:
    r = auth_client.patch("/api/me/preferences", json={"hidden_modules": ["games", "read"]})
    assert r.json()["hidden_modules"] == ["read", "games"]  # registry order
    enabled = {m["id"]: m["enabled"] for m in auth_client.get("/api/modules").json()}
    assert enabled == {"watch": True, "read": False, "games": False}
    # Omitted keeps, an empty list shows everything again.
    assert auth_client.patch("/api/me/preferences", json={}).json()["hidden_modules"] == [
        "read",
        "games",
    ]
    assert (
        auth_client.patch("/api/me/preferences", json={"hidden_modules": []}).json()[
            "hidden_modules"
        ]
        == []
    )


def test_unknown_hidden_module_is_rejected(auth_client: TestClient) -> None:
    r = auth_client.patch("/api/me/preferences", json={"hidden_modules": ["music"]})
    assert r.status_code == 422
    assert auth_client.get("/api/me/preferences").json()["hidden_modules"] == []
