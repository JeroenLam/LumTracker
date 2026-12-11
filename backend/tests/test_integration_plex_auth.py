"""Plex PIN login helpers against a fake plex.tv."""

from __future__ import annotations

import httpx
import pytest

from lumtracker.integrations.errors import IntegrationError
from lumtracker.integrations.plexauth import (
    build_auth_url,
    check_pin,
    create_pin,
    wait_for_token,
)

CID = "install-1234"


class FakeTv:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.token_after = 2
        self.polls = 0
        self.status = 200
        self.body: object = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.url.host == "plex.tv"
        assert request.headers["x-plex-client-identifier"] == CID
        assert request.headers["accept"] == "application/json"
        if self.status != 200:
            return httpx.Response(self.status)
        if self.body is not None:
            return httpx.Response(200, json=self.body)
        if request.method == "POST":
            assert request.url.path == "/api/v2/pins" and request.url.params["strong"] == "true"
            return httpx.Response(
                200,
                json={
                    "id": 77,
                    "code": "ABCD",
                    "authToken": None,
                    "expiresAt": "2026-12-11T13:00:00Z",
                },
            )
        assert request.url.path == "/api/v2/pins/77" and request.url.params["code"] == "ABCD"
        self.polls += 1
        return httpx.Response(
            200,
            json={"id": 77, "authToken": "tok-secret" if self.polls >= self.token_after else None},
        )


async def test_pin_flow() -> None:
    tv = FakeTv()
    transport = httpx.MockTransport(tv)
    pin = await create_pin(CID, transport=transport)
    assert (pin.id, pin.code) == (77, "ABCD") and pin.expires_at is not None
    assert pin.auth_url.startswith("https://app.plex.tv/auth#?clientID=install-1234&code=ABCD")
    assert "product%5D=LumTracker" in pin.auth_url
    assert await check_pin(pin, CID, transport=transport) is None
    sleeps: list[float] = []

    async def fake_sleep(s: float) -> None:
        sleeps.append(s)

    token = await wait_for_token(pin, CID, interval=1.5, transport=transport, sleep=fake_sleep)
    assert token == "tok-secret" and sleeps == []  # second poll already succeeds
    assert "tok-secret" not in repr(pin)


async def test_wait_times_out() -> None:
    tv = FakeTv()
    tv.token_after = 10**9
    pin = await create_pin(CID, transport=httpx.MockTransport(tv))
    slept: list[float] = []

    async def fake_sleep(s: float) -> None:
        slept.append(s)

    with pytest.raises(IntegrationError, match="not approved in time"):
        await wait_for_token(
            pin, CID, interval=2, timeout=6, transport=httpx.MockTransport(tv), sleep=fake_sleep
        )
    assert slept == [2, 2, 2]


async def test_errors() -> None:
    tv = FakeTv()
    t = httpx.MockTransport(tv)
    pin = await create_pin(CID, transport=t)
    tv.status = 404
    with pytest.raises(IntegrationError, match="expired"):
        await check_pin(pin, CID, transport=t)
    tv.status = 500
    with pytest.raises(IntegrationError, match="HTTP 500"):
        await create_pin(CID, transport=t)
    tv.status = 200
    for body, match in [({"id": "x"}, "did not return a PIN"), (["x"], "unexpected")]:
        tv.body = body
        with pytest.raises(IntegrationError, match=match):
            await create_pin(CID, transport=t)
    with pytest.raises(ValueError):
        await create_pin("  ", transport=t)


async def test_network_and_bad_json() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("x")

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("x")

    with pytest.raises(IntegrationError, match="cannot reach plex.tv"):
        await create_pin(CID, transport=httpx.MockTransport(refuse))
    with pytest.raises(IntegrationError, match="in time"):
        await create_pin(CID, transport=httpx.MockTransport(slow))
    with pytest.raises(IntegrationError, match="not JSON"):
        await create_pin(
            CID, transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"<x>"))
        )


def test_auth_url_quotes() -> None:
    url = build_auth_url("a b&c", "x/y", "My App")
    assert "clientID=a%20b%26c" in url and "code=x%2Fy" in url and "My%20App" in url


async def test_bad_expiry_is_none() -> None:
    t = httpx.MockTransport(
        lambda r: httpx.Response(200, json={"id": 1, "code": "Z", "expiresAt": "junk"})
    )
    assert (await create_pin(CID, transport=t)).expires_at is None
