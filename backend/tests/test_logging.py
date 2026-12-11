"""Tests for logging configuration."""

import json
import logging

import pytest

from lumtracker.logging import configure_logging, request_id_var


def test_json_output(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", json_output=True)
    token = request_id_var.set("rid-1")
    try:
        logging.getLogger("t").info("hello %s", "w", extra={"foo": "bar"})
    finally:
        request_id_var.reset(token)
    rec = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert rec["message"] == "hello w"
    assert rec["level"] == "INFO"
    assert rec["request_id"] == "rid-1"
    assert rec["foo"] == "bar"
    assert "timestamp" in rec


def test_json_exception(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", json_output=True)
    try:
        raise ValueError("bad")
    except ValueError:
        logging.getLogger("t").exception("failed")
    rec = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert "ValueError: bad" in rec["exception"]


def test_plain_output_and_level(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("warning", json_output=False)
    log = logging.getLogger("t")
    log.info("hidden")
    log.warning("shown")
    err = capsys.readouterr().err
    assert "hidden" not in err
    assert "WARNING [-] t: shown" in err


def test_reconfigure_does_not_duplicate_handlers() -> None:
    configure_logging("INFO")
    configure_logging("INFO")
    assert len(logging.getLogger().handlers) == 1


def test_http_client_url_logging_is_silenced() -> None:
    """httpx logs full request URLs at INFO, which can leak webhook tokens and API keys."""
    configure_logging("DEBUG")
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
    assert logging.getLogger("httpcore").getEffectiveLevel() >= logging.WARNING
