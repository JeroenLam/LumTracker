"""Shared fixtures."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lumtracker.config import Settings
from lumtracker.main import create_app


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Isolate tests from ambient LUMTRACKER_* variables."""
    import os

    for key in list(os.environ):
        if key.startswith("LUMTRACKER_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("LUMTRACKER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LUMTRACKER_STATIC_DIR", str(tmp_path / "nostatic"))
    monkeypatch.setenv("LUMTRACKER_SCHEDULER__ENABLED", "false")  # tests drive jobs explicitly


@pytest.fixture(autouse=True)
def _cheap_password_hashing() -> Iterator[None]:
    """Argon2 with minimal cost keeps auth tests fast (production uses the defaults)."""
    from argon2 import PasswordHasher

    from lumtracker.auth import passwords

    passwords.set_hasher(PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))
    yield
    passwords.set_hasher(PasswordHasher())


# Fixtures shared by the Jellyfin/Plex connector tests (registered here, the supported place,
# so pytest rewrites its asserts and does not warn).
pytest_plugins = ["mediaserver_helpers"]

PASSWORD = "correct horse battery staple"


@pytest.fixture
def client() -> Iterator[TestClient]:
    """Client for an app with default (test-isolated) settings."""
    with TestClient(create_app(Settings())) as c:
        yield c


@pytest.fixture
def auth_client() -> Iterator[TestClient]:
    """A client already signed in as the first (admin) user, via the real setup endpoint."""
    with TestClient(create_app(Settings())) as c:
        r = c.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert r.status_code == 201, r.text
        yield c
