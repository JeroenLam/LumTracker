"""Tests for the ``python -m lumtracker`` entry point."""

from unittest.mock import patch

import pytest

from lumtracker.__main__ import main


def test_main_runs_uvicorn_with_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUMTRACKER_PORT", "8123")
    monkeypatch.setenv("LUMTRACKER_HOST", "127.0.0.1")
    with patch("lumtracker.__main__.uvicorn.run") as run:
        main()
    run.assert_called_once_with(
        "lumtracker.main:app", host="127.0.0.1", port=8123, log_config=None, access_log=False
    )
