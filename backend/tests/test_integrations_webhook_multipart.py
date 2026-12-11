"""The webhook route also decodes ``multipart/form-data`` with a JSON ``payload`` field (Plex)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lumtracker.integrations.testing import ExampleIntegration, ExampleRemote
from test_integrations_api import BASE, make, wait_run


@pytest.fixture
def api(auth_client: TestClient) -> Iterator[TestClient]:
    ExampleIntegration.remote = ExampleRemote()
    auth_client.app.state.integrations.classes["example"] = ExampleIntegration  # type: ignore[attr-defined]
    yield auth_client


def post(c: TestClient, iid: int, secret: str, payload: Any, **kw: Any) -> Any:
    files = {"payload": (None, payload)} if isinstance(payload, str) else None
    return c.post(f"{BASE}/webhook/{iid}?token={secret}", files=files, **kw)


def test_multipart_payload_is_decoded_and_extra_parts_ignored(api: TestClient) -> None:
    created = make(api)
    iid, secret = created["id"], created["webhook_secret"]
    body = json.dumps({"id": "10", "status": "current", "progress": 2})
    r = api.post(
        f"{BASE}/webhook/{iid}?token={secret}",
        data={"payload": body},
        files={"thumb": ("poster.jpg", b"\xff\xd8\xff\x00binary", "image/jpeg")},
    )
    assert r.status_code == 202, r.text
    log = wait_run(api, iid)[0]
    assert log["trigger"] == "webhook" and log["updated"] == 1
    assert ExampleIntegration.remote.items["10"].progress == 2


@pytest.mark.parametrize(
    "payload",
    ["{not json", "[1, 2]", '"text"'],
)
def test_multipart_payload_must_be_a_json_object(api: TestClient, payload: str) -> None:
    created = make(api)
    r = post(api, created["id"], created["webhook_secret"], payload)
    assert r.status_code == 400


def test_multipart_without_payload_field_is_rejected(api: TestClient) -> None:
    created = make(api)
    r = api.post(
        f"{BASE}/webhook/{created['id']}?token={created['webhook_secret']}",
        files={"other": (None, "{}")},
    )
    assert r.status_code == 400 and "payload" in r.text


def test_multipart_malformed_body_is_a_400(api: TestClient) -> None:
    created = make(api)
    r = api.post(
        f"{BASE}/webhook/{created['id']}?token={created['webhook_secret']}",
        content=b"garbage",
        headers={"Content-Type": "multipart/form-data; boundary=zzz"},
    )
    assert r.status_code == 400


def test_multipart_authentication_and_limits_come_first(api: TestClient) -> None:
    created = make(api)
    iid = created["id"]
    # wrong secret: uniform 401 before any body is read
    assert post(api, iid, "wrong", json.dumps({"id": "1"})).status_code == 401
    # oversized body: 413 (default limit 256 KiB)
    big = json.dumps({"id": "1", "pad": "x" * 300_000})
    assert post(api, iid, created["webhook_secret"], big).status_code == 413
