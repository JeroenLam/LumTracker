"""Integration API: authorisation, secrets handling, lifecycle, webhook, migration."""

from __future__ import annotations

import hmac
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import PASSWORD
from lumtracker.config import Settings
from lumtracker.db import run_migrations_sync
from lumtracker.integrations import service
from lumtracker.integrations.testing import ExampleIntegration, ExampleRemote
from lumtracker.main import create_app

KEY = "k-correct-123"
BASE = "/api/integrations"


@pytest.fixture
def api(auth_client: TestClient) -> Iterator[TestClient]:
    ExampleIntegration.remote = ExampleRemote()
    auth_client.app.state.integrations.classes["example"] = ExampleIntegration  # type: ignore[attr-defined]
    yield auth_client


def body(**over: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "integration_id": "example",
        "name": "My example",
        "config": {"base_url": "http://x", "api_key": KEY},
        "direction": "both",
        "conflict_policy": "newest_wins",
        "interval_minutes": 30,
    }
    out.update(over)
    return out


def make(c: TestClient, **over: Any) -> dict[str, Any]:
    r = c.post(f"{BASE}/instances", json=body(**over))
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


def wait_run(c: TestClient, iid: int, count: int = 1) -> list[dict[str, Any]]:
    for _ in range(300):
        logs = c.get(f"{BASE}/instances/{iid}/logs").json()
        if len(logs) >= count and all(log["status"] != "running" for log in logs):
            return logs  # type: ignore[no-any-return]
        time.sleep(0.02)
    raise AssertionError("run did not finish")


# -- authorisation -------------------------------------------------------------------------

ADMIN_ROUTES = [
    ("GET", BASE),
    ("GET", f"{BASE}/instances"),
    ("POST", f"{BASE}/instances"),
    ("GET", f"{BASE}/instances/1"),
    ("PATCH", f"{BASE}/instances/1"),
    ("DELETE", f"{BASE}/instances/1"),
    ("POST", f"{BASE}/instances/1/test"),
    ("POST", f"{BASE}/instances/1/run"),
    ("GET", f"{BASE}/instances/1/logs"),
    ("POST", f"{BASE}/instances/1/webhook-secret"),
    ("DELETE", f"{BASE}/instances/1/webhook-secret"),
]


def test_anonymous_requests_are_rejected(client: TestClient) -> None:
    for method, path in ADMIN_ROUTES:
        assert client.request(method, path, json={}).status_code == 401, (method, path)


def test_non_admins_get_403(api: TestClient) -> None:
    iid = make(api)["id"]
    r = api.post("/api/users", json={"username": "bob", "password": PASSWORD, "is_admin": False})
    assert r.status_code == 201
    api.post("/api/auth/logout")
    assert (
        api.post("/api/auth/login", json={"username": "bob", "password": PASSWORD}).status_code
        == 200
    )
    for method, path in ADMIN_ROUTES:
        r = api.request(method, path.replace("/1", f"/{iid}"), json={})
        assert r.status_code == 403, (method, path)


# -- connectors ----------------------------------------------------------------------------


def test_connector_list_describes_forms(api: TestClient) -> None:
    (c,) = [x for x in api.get(BASE).json() if x["id"] == "example"]
    assert c["capabilities"] == {
        "supports_in": True,
        "supports_out": True,
        "supports_webhook": True,
    }
    fields = {f["name"]: f for f in c["fields"]}
    assert fields["api_key"]["secret"] and fields["api_key"]["required"]
    assert not fields["base_url"]["secret"]


def test_production_connector_list_has_no_example(auth_client: TestClient) -> None:
    assert "example" not in [x["id"] for x in auth_client.get(BASE).json()]


# -- instances and secrets -----------------------------------------------------------------


def test_create_never_returns_or_stores_plaintext_secrets(api: TestClient, tmp_path: Path) -> None:
    created = make(api, config={"base_url": "http://x", "api_key": KEY, "token": "tok-secret-789"})
    assert KEY not in str(created) and "tok-secret-789" not in str(created)
    assert created["secrets_set"] == {"api_key": True, "token": True}
    assert created["config"]["base_url"] == "http://x" and "api_key" not in created["config"]
    assert (
        created["webhook_secret"] and created["webhook_path"] == f"{BASE}/webhook/{created['id']}"
    )
    for r in (
        api.get(f"{BASE}/instances/{created['id']}"),
        api.get(f"{BASE}/instances"),
        api.get(f"{BASE}/instances/{created['id']}/logs"),
    ):
        assert KEY not in r.text and "tok-secret-789" not in r.text
        assert created["webhook_secret"] not in r.text
    assert api.get(f"{BASE}/instances/{created['id']}").json()["webhook_secret"] is None
    # nothing sensitive in the database file, WAL included
    raw = b"".join(p.read_bytes() for p in (tmp_path / "data").glob("lumtracker.db*"))
    assert KEY.encode() not in raw and b"tok-secret-789" not in raw
    assert created["webhook_secret"].encode() not in raw
    with closing(sqlite3.connect(tmp_path / "data" / "lumtracker.db")) as db:
        (stored,) = db.execute("select config from integration_instance").fetchone()
    assert '"enc:v1:' in stored and KEY not in stored


def test_validation_errors_do_not_echo_secrets(api: TestClient) -> None:
    r = api.post(
        f"{BASE}/instances",
        json=body(config={"base_url": "http://x", "api_key": KEY, "batch_size": "NaN-leak"}),
    )
    assert r.status_code == 422 and "batch_size" in r.text
    assert KEY not in r.text and "NaN-leak" not in r.text
    for bad in (
        body(integration_id="nope"),
        body(config={}),
        body(interval_minutes=1),
        body(name=""),
        body(direction="sideways"),
    ):
        assert api.post(f"{BASE}/instances", json=bad).status_code in (404, 422)


def test_direction_must_be_supported(api: TestClient) -> None:
    class InOnly(ExampleIntegration):
        id = "inonly"
        from lumtracker.integrations import Capabilities

        capabilities = Capabilities(supports_in=True, supports_out=True)

    class Narrow(ExampleIntegration):
        id = "narrow"

    from lumtracker.integrations.base import Capabilities

    Narrow.capabilities = Capabilities(supports_in=True)
    api.app.state.integrations.classes["narrow"] = Narrow  # type: ignore[attr-defined]
    r = api.post(f"{BASE}/instances", json=body(integration_id="narrow", direction="out"))
    assert r.status_code == 422 and "cannot export" in r.text
    assert (
        api.post(
            f"{BASE}/instances", json=body(integration_id="narrow", direction="in")
        ).status_code
        == 201
    )
    hooks = make(api)
    assert "webhook_secret" in hooks
    # no webhook secret for connectors without webhook support
    created = api.post(
        f"{BASE}/instances", json=body(integration_id="narrow", direction="in")
    ).json()
    assert created["webhook_secret"] is None and created["webhook_enabled"] is False
    assert api.post(f"{BASE}/instances/{created['id']}/webhook-secret").status_code == 422


def test_patch_keeps_blank_secrets_and_updates_fields(api: TestClient) -> None:
    iid = make(api)["id"]
    r = api.patch(
        f"{BASE}/instances/{iid}",
        json={"name": "Renamed", "enabled": False, "config": {"api_key": "", "library": "lib2"}},
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["name"], out["enabled"], out["config"]["library"]) == ("Renamed", False, "lib2")
    assert out["secrets_set"]["api_key"] is True and KEY not in r.text
    api.patch(f"{BASE}/instances/{iid}", json={"enabled": True})
    assert api.post(f"{BASE}/instances/{iid}/test").json()["ok"] is True  # old key still works
    api.patch(f"{BASE}/instances/{iid}", json={"config": {"api_key": "wrong-key-000"}})
    res = api.post(f"{BASE}/instances/{iid}/test").json()
    assert res["ok"] is False and "wrong-key-000" not in str(res)
    # null clears an optional secret, and nulls for required columns mean "unchanged"
    r = api.patch(f"{BASE}/instances/{iid}", json={"config": {"token": None}, "name": None})
    assert r.status_code == 200 and r.json()["name"] == "Renamed"
    assert api.patch(f"{BASE}/instances/{iid}", json={"config": {"bogus": 1}}).status_code == 422
    assert api.patch(f"{BASE}/instances/{iid}", json={"interval_minutes": 2}).status_code == 422
    assert api.patch(f"{BASE}/instances/999", json={}).status_code == 404


def test_patch_with_unreadable_credentials_is_409(api: TestClient) -> None:
    iid = make(api)["id"]
    api.app.state.secret_box = type(api.app.state.secret_box)("z" * 32)  # type: ignore[attr-defined]
    assert (
        api.patch(f"{BASE}/instances/{iid}", json={"config": {"library": "x"}}).status_code == 409
    )
    assert (
        api.patch(
            f"{BASE}/instances/{iid}", json={"config": {"api_key": "fresh-key-1"}}
        ).status_code
        == 200
    )
    assert api.get(f"{BASE}/instances/{iid}").json()["secrets_set"]["api_key"] is True


def test_patch_for_uninstalled_connector(api: TestClient) -> None:
    iid = make(api)["id"]
    del api.app.state.integrations.classes["example"]  # type: ignore[attr-defined]
    assert api.patch(f"{BASE}/instances/{iid}", json={"name": "x"}).status_code == 409
    out = api.get(f"{BASE}/instances/{iid}").json()
    assert out["integration_name"] is None and out["config"] == {}


def test_delete_and_404s(api: TestClient) -> None:
    iid = make(api)["id"]
    assert api.delete(f"{BASE}/instances/{iid}").status_code == 204
    for method, path in (
        ("GET", ""),
        ("DELETE", ""),
        ("POST", "/run"),
        ("POST", "/test"),
        ("GET", "/logs"),
        ("POST", "/webhook-secret"),
        ("DELETE", "/webhook-secret"),
    ):
        assert api.request(method, f"{BASE}/instances/{iid}{path}").status_code == 404, path


# -- running -------------------------------------------------------------------------------


def test_manual_run_creates_log_and_updates_instance(api: TestClient) -> None:
    iid = make(api)["id"]
    r = api.post(f"{BASE}/instances/{iid}/run")
    assert r.status_code == 202 and r.json()["id"] == iid
    (log,) = wait_run(api, iid)
    assert log["status"] == "success" and log["trigger"] == "manual" and log["direction"] == "both"
    inst = api.get(f"{BASE}/instances/{iid}").json()
    assert inst["last_status"] == "success" and inst["run_count"] == 1 and inst["running"] is False


def test_failed_run_surfaces_redacted_error(api: TestClient) -> None:
    ExampleIntegration.remote.down = ExampleIntegration.remote.leak_key_in_errors = True
    iid = make(api)["id"]
    api.post(f"{BASE}/instances/{iid}/run")
    (log,) = wait_run(api, iid)
    assert log["status"] == "failed" and "unreachable" in log["error"] and KEY not in log["error"]
    assert KEY not in api.get(f"{BASE}/instances/{iid}").text


def test_run_rejects_disabled_and_busy(api: TestClient) -> None:
    iid = make(api, enabled=False)["id"]
    assert api.post(f"{BASE}/instances/{iid}/run").status_code == 409
    api.patch(f"{BASE}/instances/{iid}", json={"enabled": True})
    engine = api.app.state.integrations  # type: ignore[attr-defined]
    engine._claimed.add(iid)
    assert api.post(f"{BASE}/instances/{iid}/run").status_code == 409
    assert api.delete(f"{BASE}/instances/{iid}").status_code == 409
    engine._claimed.discard(iid)


def test_test_endpoint_reports_status(api: TestClient) -> None:
    iid = make(api)["id"]
    assert api.post(f"{BASE}/instances/{iid}/test").json() == {
        "ok": True,
        "message": "Connected",
        "details": {"items": "0"},
    }
    ExampleIntegration.remote.down = True
    assert api.post(f"{BASE}/instances/{iid}/test").json()["ok"] is False


def test_scheduler_job_runs_due_instances(api: TestClient) -> None:
    iid = make(api, interval_minutes=5)["id"]
    jobs = {j["name"]: j for j in api.get("/api/scheduler/jobs").json()}
    assert jobs["run_integrations"]["interval_seconds"] == 60
    assert api.post("/api/scheduler/jobs/run_integrations/run").status_code == 202
    (log,) = wait_run(api, iid)
    assert log["trigger"] == "schedule"


def test_logs_limit_validation(api: TestClient) -> None:
    iid = make(api)["id"]
    assert api.get(f"{BASE}/instances/{iid}/logs?limit=0").status_code == 422


# -- webhook -------------------------------------------------------------------------------


def hook(c: TestClient, iid: int, secret: str | None = None, **kw: Any) -> Any:
    headers = {"X-Webhook-Secret": secret} if secret is not None else {}
    headers.update(kw.pop("headers", {}))
    return c.post(f"{BASE}/webhook/{iid}", headers=headers, **kw)


def test_webhook_accepts_header_and_query_token(api: TestClient) -> None:
    created = make(api)
    iid, secret = created["id"], created["webhook_secret"]
    r = hook(api, iid, secret, json={"id": "9", "status": "current", "progress": 4})
    assert r.status_code == 202 and r.json() == {"status": "accepted"}
    (log,) = wait_run(api, iid)
    assert log["trigger"] == "webhook" and log["direction"] == "webhook" and log["updated"] == 1
    assert "9" in ExampleIntegration.remote.items
    api.cookies.clear()  # no session: the webhook is public
    r = api.post(f"{BASE}/webhook/{iid}?token={secret}", json={"id": "10"})
    assert r.status_code == 202
    r = api.post(f"{BASE}/webhook/{iid}", content=b"", headers={"X-Webhook-Secret": secret})
    assert r.status_code == 202
    assert api.get(f"{BASE}/instances").status_code == 401
    api.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
    wait_run(api, iid, 3)


def test_webhook_credentials_never_reach_the_connector(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = make(api)
    seen: list[dict[str, str]] = []

    async def capture(self: Any, ctx: Any, payload: Any, headers: Any) -> Any:
        from lumtracker.integrations import SyncResult

        seen.append(dict(headers))
        return SyncResult()

    monkeypatch.setattr(ExampleIntegration, "handle_webhook", capture)
    hook(
        api,
        created["id"],
        created["webhook_secret"],
        json={},
        headers={"X-Webhook-Secret": created["webhook_secret"], "X-Other": "1"},
    )
    wait_run(api, created["id"])
    assert seen and "x-webhook-secret" not in seen[0] and "cookie" not in seen[0]
    assert seen[0]["x-other"] == "1"


def test_webhook_failures_are_uniform(api: TestClient) -> None:
    created = make(api)
    iid, secret = created["id"], created["webhook_secret"]
    off = make(api, enabled=False)
    narrow = make(api)
    api.delete(f"{BASE}/instances/{narrow['id']}/webhook-secret")
    responses = [
        hook(api, iid, "wrong-secret"),
        hook(api, iid),
        hook(api, iid, ""),
        hook(api, 9999, secret),  # unknown instance
        hook(api, off["id"], off["webhook_secret"]),  # disabled instance, right secret
        hook(api, narrow["id"], narrow["webhook_secret"]),  # webhook turned off
        hook(api, narrow["id"], ""),  # never an empty secret on a disabled hook
        hook(api, iid, secret + "x"),
        hook(api, iid, secret.upper()),
    ]
    assert {r.status_code for r in responses} == {401}
    assert len({r.text.split('"request_id"')[0] for r in responses}) == 1  # identical bodies
    assert api.get(f"{BASE}/instances/{iid}/logs").json() == []  # nothing ran


def test_webhook_compare_is_constant_time(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    created = make(api)
    calls: list[tuple[str, str]] = []
    real = hmac.compare_digest

    def spy(a: Any, b: Any) -> bool:
        calls.append((a, b))
        return bool(real(a, b))

    monkeypatch.setattr(hmac, "compare_digest", spy)
    hook(api, created["id"], "nope")
    hook(api, 9999, "nope")  # unknown instance still performs a comparison
    assert len(calls) == 2
    assert calls[0][1] == service.hash_webhook_secret(created["webhook_secret"])


def test_webhook_secret_rotation_and_disable(api: TestClient) -> None:
    created = make(api)
    iid, old = created["id"], created["webhook_secret"]
    rotated = api.post(f"{BASE}/instances/{iid}/webhook-secret").json()
    new = rotated["webhook_secret"]
    assert new and new != old
    assert hook(api, iid, old).status_code == 401
    assert hook(api, iid, new, json={}).status_code == 202
    wait_run(api, iid)
    off = api.delete(f"{BASE}/instances/{iid}/webhook-secret").json()
    assert off["webhook_enabled"] is False and off["webhook_path"] is None
    assert hook(api, iid, new).status_code == 401


def test_webhook_body_checks(api: TestClient) -> None:
    created = make(api)
    iid, secret = created["id"], created["webhook_secret"]
    assert hook(api, iid, secret, content=b"{not json").status_code == 400
    assert hook(api, iid, secret, content=b"[1,2]").status_code == 400
    limit = api.app.state.settings.integrations.webhook_max_bytes  # type: ignore[attr-defined]
    big = b'{"x": "' + b"a" * limit + b'"}'
    assert hook(api, iid, secret, content=big).status_code == 413
    chunked = hook(api, iid, secret, content=iter([b'{"x":"', b"a" * limit, b'"}']))
    assert chunked.status_code == 413
    # oversize bodies from unauthenticated callers are never read: auth is checked first
    assert hook(api, iid, "wrong", content=big).status_code == 401


def test_webhook_rate_limit_and_queue_limit(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = make(api)
    iid, secret = created["id"], created["webhook_secret"]
    limiter = api.app.state.integrations.webhook_limiter  # type: ignore[attr-defined]
    limiter.max_failures = 3
    codes = [hook(api, iid, "bad").status_code for _ in range(5)]
    assert codes == [401, 401, 401, 429, 429]
    assert hook(api, iid, secret).status_code == 429  # even the right secret is throttled
    assert hook(api, iid, secret).headers["retry-after"]
    limiter.max_failures = 10_000
    limiter.reset(next(iter(limiter._failures)))
    from lumtracker.integrations.errors import WebhookQueueFull

    def full(*a: Any, **k: Any) -> None:
        raise WebhookQueueFull(1)

    monkeypatch.setattr(api.app.state.integrations, "submit_webhook", full)  # type: ignore[attr-defined]
    assert hook(api, iid, secret, json={}).status_code == 429


# -- key handling at startup and migration -------------------------------------------------


def test_key_file_generated_on_first_start(auth_client: TestClient, tmp_path: Path) -> None:
    key = tmp_path / "data" / "secret.key"
    assert key.exists() and key.stat().st_mode & 0o777 == 0o600


def test_secret_key_setting_disables_key_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("LUMTRACKER_SECRET_KEY", "s" * 40)
    with TestClient(create_app(Settings())):
        pass
    assert not (tmp_path / "data" / "secret.key").exists()


def test_migration_is_safe_on_existing_database(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path / 'old.db'}"
    run_migrations_sync(url, "0006")
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute(
            "insert into user (id, username, is_admin, is_active, created_at) values (1,'a',1,1,'2026-01-01')"
        )
        db.commit()
    run_migrations_sync(url)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("select count(*) from user").fetchone() == (1,)
        assert db.execute("select count(*) from integration_instance").fetchone() == (0,)
        # a bare row gets the safe defaults
        db.execute(
            "insert into integration_instance (integration_id, name, user_id, created_at, updated_at)"
            " values ('x','n',1,'2026-01-01','2026-01-01')"
        )
        row = db.execute(
            "select enabled, direction, conflict_policy, config, interval_minutes, webhook_secret_hash"
            " from integration_instance"
        ).fetchone()
    assert row == (0, "in", "lumtracker_wins", "{}", None, None)
    run_migrations_sync(url)  # idempotent
