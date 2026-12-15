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
    (root / "sw.js").write_text("self.skipWaiting()")
    (root / "manifest.webmanifest").write_text('{"name": "LumTracker"}')
    (root / "icon-192.png").write_bytes(b"\x89PNG")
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


def test_service_worker_headers(static_client: TestClient) -> None:
    r = static_client.get("/sw.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/javascript")
    assert r.headers["cache-control"] == "no-cache"
    assert r.headers["service-worker-allowed"] == "/"


def test_manifest_media_type(static_client: TestClient) -> None:
    r = static_client.get("/manifest.webmanifest")
    assert r.headers["content-type"].startswith("application/manifest+json")
    assert r.json()["name"] == "LumTracker"
    assert r.headers["cache-control"] == "no-cache"


def test_hashed_assets_are_immutable_and_shell_is_revalidated(static_client: TestClient) -> None:
    assert "immutable" in static_client.get("/assets/app.js").headers["cache-control"]
    assert static_client.get("/").headers["cache-control"] == "no-cache"
    assert static_client.get("/library/anime/1").headers["cache-control"] == "no-cache"
    icon = static_client.get("/icon-192.png")
    assert icon.headers["content-type"] == "image/png"
    assert icon.headers["cache-control"] == "no-cache"


def test_sw_and_manifest_never_shadow_the_api(static_client: TestClient) -> None:
    r = static_client.get("/api/sw.js")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")


def test_static_dir_given_unresolved(tmp_path: Path) -> None:
    root = tmp_path / "static"
    root.mkdir()
    (root / "index.html").write_text("<html>spa</html>")
    (root / "sw.js").write_text("x")
    c = TestClient(create_app(Settings(static_dir=root / ".." / "static")))
    assert c.get("/").status_code == 200
    assert c.get("/sw.js").headers["service-worker-allowed"] == "/"


def test_exact_cache_headers_and_gzip_for_big_assets(tmp_path: Path) -> None:
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<html>" + "x" * 3000 + "</html>")
    (root / "sw.js").write_text("//" + "y" * 3000)
    (root / "assets" / "app-abc123.js").write_text("console.log(1);" * 500)
    (root / "assets" / "logo.png").write_bytes(b"\x89PNG" + b"0" * 3000)
    c = TestClient(create_app(Settings(static_dir=root)))
    gz = {"Accept-Encoding": "gzip"}

    asset = c.get("/assets/app-abc123.js", headers=gz)
    assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert asset.headers["content-encoding"] == "gzip"
    assert "accept-encoding" in asset.headers["vary"].lower()
    assert asset.text == "console.log(1);" * 500
    for path in ("/", "/sw.js", "/library/anime/1"):
        r = c.get(path, headers=gz)
        assert r.headers["cache-control"] == "no-cache"
        assert r.headers["content-encoding"] == "gzip"
    # Already-compressed formats are left alone.
    png = c.get("/assets/logo.png", headers=gz)
    assert "content-encoding" not in png.headers
