"""Plex PIN login helpers: obtain an authentication token without typing credentials.

The flow (see ``docs/integrations/plex.md``):

1. :func:`create_pin` asks plex.tv for a PIN and returns it with the URL to open in a browser.
2. The user opens :attr:`PlexPin.auth_url`, signs in and approves "LumTracker".
3. :func:`check_pin` (or :func:`wait_for_token`) polls until plex.tv reports the token.

This is a library, not a UI: nothing calls it from the web interface yet. The client
identifier is any stable random string identifying this installation (generate it once and
keep it, e.g. ``uuid.uuid4().hex``). The returned token is a credential: store it only in the
connector's secret field, never log it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import quote

import httpx

from lumtracker.integrations.errors import IntegrationError

PLEX_TV = "https://plex.tv"
PRODUCT = "LumTracker"


@dataclass(frozen=True, slots=True)
class PlexPin:
    """A PIN created at plex.tv. ``code`` is single-use and short-lived; it is not a token."""

    id: int
    code: str
    auth_url: str
    expires_at: datetime | None = None
    token: str | None = field(default=None, repr=False)


def _headers(client_identifier: str, product: str) -> dict[str, str]:
    if not client_identifier.strip():
        raise ValueError("client_identifier must not be empty")
    return {
        "Accept": "application/json",
        "X-Plex-Client-Identifier": client_identifier,
        "X-Plex-Product": product,
    }


def build_auth_url(client_identifier: str, code: str, product: str = PRODUCT) -> str:
    """The page where the user approves the PIN."""
    return (
        "https://app.plex.tv/auth#?"
        f"clientID={quote(client_identifier, safe='')}"
        f"&code={quote(code, safe='')}"
        f"&context%5Bdevice%5D%5Bproduct%5D={quote(product, safe='')}"
    )


async def _send(
    method: str,
    path: str,
    headers: dict[str, str],
    params: dict[str, str] | None,
    transport: httpx.AsyncBaseTransport | None,
    timeout: float,  # noqa: ASYNC109 - passed to httpx
) -> dict[str, object]:
    try:
        async with httpx.AsyncClient(
            base_url=PLEX_TV, timeout=timeout, follow_redirects=False, transport=transport
        ) as http:
            response = await http.request(method, path, headers=headers, params=params)
    except httpx.TimeoutException:
        raise IntegrationError("plex.tv did not answer in time") from None
    except httpx.HTTPError as exc:
        raise IntegrationError(f"cannot reach plex.tv ({type(exc).__name__})") from None
    if response.status_code == 404:
        raise IntegrationError("the Plex PIN expired or does not exist")
    if response.status_code >= 400:
        raise IntegrationError(f"plex.tv answered HTTP {response.status_code}")
    try:
        data = response.json()
    except ValueError:
        raise IntegrationError("plex.tv sent a response that is not JSON") from None
    if not isinstance(data, dict):
        raise IntegrationError("plex.tv sent an unexpected response")
    return data


def _expiry(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


async def create_pin(
    client_identifier: str,
    *,
    product: str = PRODUCT,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float = 15.0,  # noqa: ASYNC109 - passed to httpx
) -> PlexPin:
    """Create a "strong" PIN at plex.tv (``POST /api/v2/pins``)."""
    data = await _send(
        "POST",
        "/api/v2/pins",
        _headers(client_identifier, product),
        {"strong": "true"},
        transport,
        timeout,
    )
    pin_id, code = data.get("id"), data.get("code")
    if not isinstance(pin_id, int) or not isinstance(code, str) or not code:
        raise IntegrationError("plex.tv did not return a PIN")
    return PlexPin(
        pin_id,
        code,
        build_auth_url(client_identifier, code, product),
        _expiry(data.get("expiresAt")),
    )


async def check_pin(
    pin: PlexPin,
    client_identifier: str,
    *,
    product: str = PRODUCT,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float = 15.0,  # noqa: ASYNC109 - passed to httpx
) -> str | None:
    """The token once the user approved the PIN, otherwise ``None`` (``GET /api/v2/pins/{id}``)."""
    data = await _send(
        "GET",
        f"/api/v2/pins/{int(pin.id)}",
        _headers(client_identifier, product),
        {"code": pin.code},
        transport,
        timeout,
    )
    token = data.get("authToken")
    return token if isinstance(token, str) and token else None


async def wait_for_token(
    pin: PlexPin,
    client_identifier: str,
    *,
    interval: float = 2.0,
    timeout: float = 300.0,  # noqa: ASYNC109 - total polling time
    product: str = PRODUCT,
    transport: httpx.AsyncBaseTransport | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> str:
    """Poll :func:`check_pin` every ``interval`` seconds until approved or ``timeout`` passes."""
    waited = 0.0
    while True:
        token = await check_pin(pin, client_identifier, product=product, transport=transport)
        if token:
            return token
        if waited >= timeout:
            raise IntegrationError("the Plex login was not approved in time")
        await sleep(interval)
        waited += interval
