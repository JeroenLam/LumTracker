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


@pytest.fixture
def client() -> Iterator[TestClient]:
    """Client for an app with default (test-isolated) settings."""
    with TestClient(create_app(Settings())) as c:
        yield c
