"""Automation rules API: ownership, defaults (off), validation, history."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import PASSWORD
from lumtracker.models import AutomationRun, Media, MediaType, MediaUnit, UnitKind


@pytest.fixture
def tracked(auth_client: TestClient) -> int:
    """A media item in the signed-in user's library."""
    factory: Any = auth_client.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> int:
        async with factory() as s:
            media = Media(media_type=MediaType.SERIES, title="Severance")
            media.units = [MediaUnit(kind=UnitKind.EPISODE, number=1.0)]
            s.add(media)
            await s.commit()
            return media.id

    media_id = int(auth_client.portal.call(run))  # type: ignore[union-attr]
    r = auth_client.post("/api/library", json={"media_id": media_id})
    assert r.status_code == 201, r.text
    return media_id


def test_requires_login(client: TestClient) -> None:
    assert client.get("/api/automation/rules").status_code == 401


def test_rules_are_created_disabled_and_listed(auth_client: TestClient) -> None:
    assert auth_client.get("/api/automation/rules").json() == []
    r = auth_client.post("/api/automation/rules", json={"search": True, "notify": True})
    assert r.status_code == 201
    rule = r.json()
    assert rule["enabled"] is False  # off by default
    assert rule["name"] == "Items I am watching" and rule["media_id"] is None
    assert rule["search"] and rule["notify"]
    assert rule["runs_ok"] == 0 and rule["last_run_at"] is None
    assert [x["id"] for x in auth_client.get("/api/automation/rules").json()] == [rule["id"]]


def test_per_item_rule_needs_a_library_entry(auth_client: TestClient, tracked: int) -> None:
    r = auth_client.post("/api/automation/rules", json={"media_id": tracked, "search": True})
    assert r.status_code == 201
    assert r.json()["media_title"] == "Severance" and r.json()["name"] == "Severance"
    assert auth_client.post("/api/automation/rules", json={"media_id": 999}).status_code == 404


def test_update_enable_and_delete(auth_client: TestClient) -> None:
    rid = auth_client.post("/api/automation/rules", json={"search": True}).json()["id"]
    r = auth_client.patch(f"/api/automation/rules/{rid}", json={"enabled": True, "name": "Mine"})
    assert r.status_code == 200 and r.json()["enabled"] is True and r.json()["name"] == "Mine"
    r = auth_client.patch(f"/api/automation/rules/{rid}", json={"notify": True, "search": False})
    assert r.json()["notify"] is True and r.json()["search"] is False
    assert auth_client.delete(f"/api/automation/rules/{rid}").status_code == 204
    assert auth_client.get("/api/automation/rules").json() == []
    assert auth_client.patch("/api/automation/rules/9", json={}).status_code == 404
    assert auth_client.delete(f"/api/automation/rules/{rid}").status_code == 404


def test_rules_are_private_to_their_owner(auth_client: TestClient) -> None:
    rid = auth_client.post("/api/automation/rules", json={}).json()["id"]
    r = auth_client.post(
        "/api/users", json={"username": "bob", "password": PASSWORD, "is_admin": False}
    )
    assert r.status_code == 201, r.text
    with TestClient(auth_client.app) as bob:
        login = bob.post("/api/auth/login", json={"username": "bob", "password": PASSWORD})
        assert login.status_code == 200, login.text
        assert bob.get("/api/automation/rules").json() == []
        assert bob.patch(f"/api/automation/rules/{rid}", json={"enabled": True}).status_code == 404
        assert bob.delete(f"/api/automation/rules/{rid}").status_code == 404


def test_history_counts_and_last_error(auth_client: TestClient, tracked: int) -> None:
    rid = auth_client.post("/api/automation/rules", json={"search": True}).json()["id"]
    factory: Any = auth_client.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> None:
        async with factory() as s:
            unit = (await s.execute(MediaUnit.__table__.select())).first()
            assert unit is not None
            s.add_all(
                [
                    AutomationRun(
                        rule_id=rid,
                        unit_id=unit.id,
                        action="search",
                        status="failed",
                        detail="Sonarr: down",
                    ),
                    AutomationRun(rule_id=rid, unit_id=unit.id, action="notify", status="ok"),
                ]
            )
            await s.commit()

    auth_client.portal.call(run)  # type: ignore[union-attr]
    rule = auth_client.get("/api/automation/rules").json()[0]
    assert rule["runs_ok"] == 1 and rule["runs_failed"] == 1
    assert rule["last_error"] == "Sonarr: down" and rule["last_run_at"] is not None


def test_app_wires_the_service_to_the_bus(auth_client: TestClient) -> None:
    from lumtracker.automation import AutomationService

    assert isinstance(auth_client.app.state.automation, AutomationService)  # type: ignore[attr-defined]
