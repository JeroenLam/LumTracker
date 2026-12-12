"""Tests for settings loading."""

from pathlib import Path

import pytest

from lumtracker.config import Settings, get_settings


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LUMTRACKER_DATA_DIR")
    monkeypatch.delenv("LUMTRACKER_STATIC_DIR")
    s = Settings()
    assert s.data_dir == Path("/data")
    assert s.static_dir == Path("/app/static")
    assert (s.log_level, s.log_json, s.host, s.port) == ("INFO", False, "0.0.0.0", 8000)


def test_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUMTRACKER_PORT", "9001")
    monkeypatch.setenv("LUMTRACKER_LOG_JSON", "true")
    monkeypatch.setenv("LUMTRACKER_LOG_LEVEL", "DEBUG")
    s = get_settings()
    assert s.port == 9001
    assert s.log_json is True
    assert s.log_level == "DEBUG"


def test_missing_data_dir_is_fine(tmp_path: Path) -> None:
    assert not Settings(data_dir=tmp_path / "absent").data_dir.exists()


def test_config_toml_applies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUMTRACKER_DATA_DIR", str(tmp_path))
    (tmp_path / "config.toml").write_text('port = 7000\nlog_level = "WARNING"\nbogus = 1\n')
    s = Settings()
    assert s.port == 7000
    assert s.log_level == "WARNING"


def test_env_beats_config_toml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUMTRACKER_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LUMTRACKER_PORT", "9100")
    (tmp_path / "config.toml").write_text("port = 7000\nlog_json = true\n")
    s = Settings()
    assert s.port == 9100
    assert s.log_json is True


def test_data_dir_from_init_locates_toml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LUMTRACKER_DATA_DIR")
    (tmp_path / "config.toml").write_text("port = 7001\n")
    assert Settings(data_dir=tmp_path).port == 7001


def test_blank_setup_token_means_no_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LUMTRACKER_AUTH__SETUP_TOKEN", "")
    assert Settings(data_dir=tmp_path).auth.setup_token is None
    monkeypatch.setenv("LUMTRACKER_AUTH__SETUP_TOKEN", "s3cret")
    token = Settings(data_dir=tmp_path).auth.setup_token
    assert token is not None
    assert token.get_secret_value() == "s3cret"
