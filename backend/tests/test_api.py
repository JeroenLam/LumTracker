"""Tests for core endpoints, error envelope and request IDs."""

import logging

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel

import lumtracker
from lumtracker.auth.deps import public
from lumtracker.config import Settings
from lumtracker.main import app as module_app
from lumtracker.main import create_app


def test_module_level_app_exists() -> None:
    assert isinstance(module_app, FastAPI)


def test_health(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_version(client: TestClient) -> None:
    assert client.get("/api/version").json() == {"version": lumtracker.__version__}


def test_docs_available(client: TestClient) -> None:
    assert client.get("/api/docs").status_code == 200
    assert client.get("/api/openapi.json").json()["info"]["title"] == "LumTracker"


def test_request_id_generated_and_honored(client: TestClient) -> None:
    generated = client.get("/api/health").headers["X-Request-ID"]
    assert len(generated) >= 16
    r = client.get("/api/health", headers={"X-Request-ID": "abc-123"})
    assert r.headers["X-Request-ID"] == "abc-123"


def test_request_id_logged(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="lumtracker.access"):
        client.get("/api/health", headers={"X-Request-ID": "log-me"})
    assert any(
        getattr(rec, "request_id", None) == "log-me" and "/api/health" in rec.getMessage()
        for rec in caplog.records
    )


def test_404_envelope(client: TestClient) -> None:
    r = client.get("/api/nope", headers={"X-Request-ID": "r404"})
    assert r.status_code == 404
    assert r.json() == {
        "error": {"code": "not_found", "message": "Not Found", "request_id": "r404"}
    }


def test_422_envelope() -> None:
    class Body(BaseModel):
        n: int

    app = create_app(Settings())

    @app.post("/api/echo")
    @public
    async def echo(body: Body) -> Body:
        return body

    c = TestClient(app)
    r = c.post("/api/echo", json={"n": "x"}, headers={"X-Request-ID": "r422"})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    assert err["request_id"] == "r422"
    assert err["details"][0]["loc"] == ["body", "n"]


def test_http_exception_headers_and_custom_status() -> None:
    app = create_app(Settings())

    @app.get("/api/teapot")
    @public
    async def teapot() -> None:
        raise HTTPException(418, "short and stout", headers={"X-Tea": "hot"})

    r = TestClient(app).get("/api/teapot")
    assert r.status_code == 418
    assert r.headers["X-Tea"] == "hot"
    assert r.json()["error"]["code"] == "im_a_teapot"


def test_unknown_status_code_maps_to_generic() -> None:
    app = create_app(Settings())

    @app.get("/api/weird")
    @public
    async def weird() -> None:
        raise HTTPException(499, "weird")

    assert TestClient(app).get("/api/weird").json()["error"]["code"] == "error"


def test_500_envelope(caplog: pytest.LogCaptureFixture) -> None:
    app = create_app(Settings())

    @app.get("/api/boom")
    @public
    async def boom() -> None:
        raise RuntimeError("secret detail")

    c = TestClient(app, raise_server_exceptions=False)
    r = c.get("/api/boom", headers={"X-Request-ID": "r500"})
    assert r.status_code == 500
    assert r.json() == {
        "error": {
            "code": "internal_server_error",
            "message": "Internal server error",
            "request_id": "r500",
        }
    }
    assert r.headers["X-Request-ID"] == "r500"
    assert "secret detail" not in r.text
