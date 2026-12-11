"""Diagnostic logging of the provider HTTP client and the connectivity self-test."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx
import pytest

from lumtracker.providers import client as client_module
from lumtracker.providers import diagnose
from lumtracker.providers.client import ProviderHttpClient
from lumtracker.providers.errors import ProviderUnavailable

SECRET = "sup3r-secret-key"


def make(handler: Any, **kw: Any) -> ProviderHttpClient:
    async def no_sleep(_: float) -> None:
        return None

    return ProviderHttpClient(
        "jikan",
        base_url="https://api.test",
        transport=httpx.MockTransport(handler),
        sleep=no_sleep,
        **kw,
    )


@pytest.fixture(autouse=True)
def _fresh_dns_log() -> None:
    client_module._DNS_LOGGED.clear()


async def test_timeout_log_names_the_phase_the_attempt_and_hides_the_query(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("", request=request)  # str() is empty, like the real thing

    caplog.set_level(logging.DEBUG, logger="lumtracker.providers.client")
    c = make(handler, retries=1, backoff=0, default_params={"api_key": SECRET})
    with pytest.raises(ProviderUnavailable):
        await c.get_json("/anime", params={"q": "spy x"})
    text = caplog.text
    assert "ConnectTimeout on GET /anime" in text
    assert "attempt 1/2" in text and "attempt 2/2" in text
    assert "DNS, firewall or IPv6" in text
    assert SECRET not in text and "spy x" not in text  # path only, never the query string


async def test_read_timeout_is_distinguished_from_connect_timeout(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("", request=request)

    c = make(handler, retries=0)
    with pytest.raises(ProviderUnavailable):
        await c.get_json("/x")
    assert "ReadTimeout" in caplog.text and "server sent no answer" in caplog.text


async def test_unhealthy_response_logs_status_headers_and_body(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            504,
            headers={"server": "cloudflare", "cf-ray": "abc-AMS", "retry-after": "5"},
            text=f"upstream down {SECRET}",
        )

    c = make(handler, retries=0, secrets=[SECRET])
    with pytest.raises(ProviderUnavailable):
        await c.get_json("/x")
    assert "-> 504" in caplog.text and "cloudflare" in caplog.text and "abc-AMS" in caplog.text
    assert "upstream down" in caplog.text
    assert SECRET not in caplog.text


async def test_fast_success_is_quiet_and_slow_success_is_reported(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = make(lambda r: httpx.Response(200, json={}), retries=0)
    caplog.set_level(logging.INFO, logger="lumtracker.providers.client")
    await c.get_json("/fast")
    assert "/fast" not in caplog.text
    monkeypatch.setattr(client_module, "SLOW_RESPONSE_SECONDS", -1.0)
    await c.get_json("/slow")
    assert "GET /slow -> 200" in caplog.text


async def test_dns_report_is_logged_once_per_host(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("", request=request)

    c = make(handler, retries=1, backoff=0)
    with pytest.raises(ProviderUnavailable):
        await c.get_json("/x")
    await asyncio.sleep(0.2)  # the lookup runs in a background task
    reports = [
        r for r in caplog.records if "resolves" in r.getMessage() or "DNS lookup" in r.getMessage()
    ]
    assert len(reports) == 1  # two failed attempts, one report


async def test_startup_line_states_the_effective_limits(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="lumtracker.providers.client")
    make(lambda r: httpx.Response(200, json={}), timeout=20, retries=2, deadline=28)
    assert "timeout 20s, retries 2, deadline 28s" in caplog.text


# -- python -m lumtracker.providers.diagnose ------------------------------------------------------


async def serve(handler: Any) -> tuple[asyncio.AbstractServer, int]:
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def test_diagnose_reports_dns_tcp_and_https(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def ok(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nserver: fake\r\ncontent-length: 2\r\n\r\n{}")
        await writer.drain()
        writer.close()

    server, port = await serve(ok)
    monkeypatch.setitem(diagnose.PROBES, "jikan", f"http://127.0.0.1:{port}/v4/anime")
    try:
        assert await diagnose.diagnose(["jikan"]) == 0
    finally:
        server.close()  # no wait_closed(): since 3.12 it waits for every open connection
    out = capsys.readouterr().out
    assert "DNS   ok" in out and "connected in" in out
    assert "HTTP 200" in out and "'server': 'fake'" in out
    assert "Reading the result" in out


async def test_diagnose_reports_a_server_that_never_answers(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def silent(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await asyncio.sleep(5)
        finally:
            writer.close()

    server, port = await serve(silent)
    monkeypatch.setitem(diagnose.PROBES, "jikan", f"http://127.0.0.1:{port}/")
    monkeypatch.setattr(diagnose, "HTTP_TIMEOUT", 0.3)
    try:
        await diagnose.diagnose(["jikan"])
    finally:
        server.close()
    assert "ReadTimeout after" in capsys.readouterr().out


async def test_diagnose_reports_a_refused_connection_and_bad_dns(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(diagnose.PROBES, "jikan", "http://127.0.0.1:9/")  # nothing listens here
    await diagnose.diagnose(["jikan"])
    out = capsys.readouterr().out
    assert "FAILED" in out and "ConnectError" in out
    monkeypatch.setitem(diagnose.PROBES, "jikan", "http://nonexistent.invalid/")
    await diagnose.diagnose(["jikan"])
    assert "DNS   FAILED" in capsys.readouterr().out


async def test_diagnose_rejects_unknown_provider(capsys: pytest.CaptureFixture[str]) -> None:
    assert await diagnose.diagnose(["nope"]) == 2
    assert "unknown provider" in capsys.readouterr().out
