"""Tests for static frontend serving."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lumtracker.config import Settings
from lumtracker.main import create_app


@pytest.fixture
def static_client(tmp_path: Path) -> TestClient:
    root = tmp_path / "static"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<html>spa</html>")
    (root / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("nope")
    return TestClient(create_app(Settings(static_dir=root)))


def test_index_at_root(static_client: TestClient) -> None:
    r = static_client.get("/")
    assert r.status_code == 200
    assert "spa" in r.text


def test_asset_served(static_client: TestClient) -> None:
    r = static_client.get("/assets/app.js")
    assert r.status_code == 200
    assert "console.log" in r.text


def test_spa_fallback(static_client: TestClient) -> None:
    r = static_client.get("/library/anime/42")
    assert r.status_code == 200
    assert "spa" in r.text


def test_api_unknown_is_json_404(static_client: TestClient) -> None:
    for path in ("/api/nope", "/api"):
        r = static_client.get(path)
        assert r.status_code == 404
        assert r.headers["content-type"].startswith("application/json")
        assert r.json()["error"]["code"] == "not_found"


def test_api_still_works(static_client: TestClient) -> None:
    assert static_client.get("/api/health").json() == {"status": "ok"}


def test_path_traversal_falls_back_to_index(static_client: TestClient) -> None:
    r = static_client.get("/%2e%2e/secret.txt")
    assert "nope" not in r.text


def test_no_static_dir_means_no_root(client: TestClient) -> None:
    assert client.get("/").status_code == 404


def test_dir_without_index_not_served(tmp_path: Path) -> None:
    (tmp_path / "x.txt").write_text("x")
    c = TestClient(create_app(Settings(static_dir=tmp_path)))
    assert c.get("/x.txt").status_code == 404
