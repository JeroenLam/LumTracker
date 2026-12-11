"""Authentication: passwords, tokens, sessions, API keys, proxy mode and the HTTP API."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from conftest import PASSWORD
from lumtracker.auth import passwords, service, tokens
from lumtracker.auth.service import AuthError, InvalidCredentials
from lumtracker.auth.throttle import LoginThrottle
from lumtracker.config import AuthSettings, Settings
from lumtracker.db import create_engine, create_session_factory, run_migrations
from lumtracker.main import create_app
from lumtracker.models import ApiKey, AuthSession, User

NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)
AUTH = AuthSettings()


def make_client(auth: AuthSettings | None = None, **kw: Any) -> TestClient:
    return TestClient(create_app(Settings(auth=auth or AuthSettings())), **kw)


@pytest.fixture
def fresh() -> Iterator[TestClient]:
    """App with no accounts yet."""
    with make_client() as c:
        yield c


def api_routes(app: Any) -> list[APIRoute]:
    """All API routes, flattening FastAPI's nested included routers."""
    found: list[APIRoute] = []
    for r in app.routes:
        for inner in getattr(getattr(r, "original_router", None), "routes", [r]):
            if isinstance(inner, APIRoute):
                found.append(inner)
    return found


def setup_admin(c: TestClient, username: str = "admin") -> None:
    r = c.post("/api/auth/setup", json={"username": username, "password": PASSWORD})
    assert r.status_code == 201, r.text


def login(c: TestClient, username: str, password: str = PASSWORD) -> int:
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    return int(r.status_code)


def new_user(admin: TestClient, username: str, *, is_admin: bool = False) -> None:
    r = admin.post(
        "/api/users", json={"username": username, "password": PASSWORD, "is_admin": is_admin}
    )
    assert r.status_code == 201, r.text


# --- passwords & tokens ---------------------------------------------------------------


def test_password_hash_roundtrip_and_salting() -> None:
    h1, h2 = passwords.hash_password("s3cret-pass"), passwords.hash_password("s3cret-pass")
    assert h1 != h2 and h1.startswith("$argon2id$")
    assert passwords.verify_password(h1, "s3cret-pass")
    assert not passwords.verify_password(h1, "wrong")


def test_malformed_hash_fails_closed() -> None:
    assert passwords.verify_password("not-a-hash", "x") is False
    assert passwords.verify_password("", "x") is False


def test_needs_rehash_detects_weaker_parameters() -> None:
    from argon2 import PasswordHasher

    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash("pw")
    passwords.set_hasher(PasswordHasher(time_cost=2, memory_cost=8, parallelism=1))
    assert passwords.needs_rehash(weak)
    assert not passwords.needs_rehash(passwords.hash_password("pw"))


def test_burn_verification_never_raises() -> None:
    passwords.burn_verification("anything")
    passwords.burn_verification("x" * 5000)


def test_tokens_are_random_hashed_and_recognisable() -> None:
    a, b = tokens.new_api_key(), tokens.new_api_key()
    assert a != b and a.startswith("lt_") and len(a) > 40
    assert tokens.hash_token(a) == tokens.hash_token(a) != tokens.hash_token(b)
    assert len(tokens.hash_token(a)) == 64 and a not in tokens.hash_token(a)
    assert tokens.display_prefix(a) == a[:9] and len(tokens.new_session_token()) >= 40


# --- login throttle -------------------------------------------------------------------


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_throttle_blocks_after_max_failures_then_recovers() -> None:
    clock = FakeClock()
    t = LoginThrottle(3, 60, clock=clock)
    for _ in range(2):
        t.record_failure("k")
    assert t.retry_after("k") is None
    t.record_failure("k")
    assert t.retry_after("k") == 60
    clock.now += 45
    assert t.retry_after("k") == 15
    clock.now += 16
    assert t.retry_after("k") is None


def test_throttle_keys_are_independent_and_reset_clears() -> None:
    t = LoginThrottle(1, 60, clock=FakeClock())
    t.record_failure("a")
    assert t.retry_after("a") is not None and t.retry_after("b") is None
    t.reset("a")
    assert t.retry_after("a") is None
    assert t.retry_after("never-seen") is None


def test_throttle_memory_is_bounded() -> None:
    clock = FakeClock()
    t = LoginThrottle(5, 60, clock=clock, max_keys=3)
    for i in range(10):
        clock.now += 1
        t.record_failure(f"k{i}")
    assert len(t._failures) <= 3


# --- service layer --------------------------------------------------------------------


@pytest.fixture
async def db(tmp_path: Path) -> AsyncIterator[AsyncSession]:
    url = f"sqlite+aiosqlite:///{tmp_path / 'auth.db'}"
    await run_migrations(url)
    engine = create_engine(url)
    try:
        async with create_session_factory(engine)() as s:
            yield s
    finally:
        await engine.dispose()


@pytest.mark.parametrize("name", ["ab", "has space", "-lead", "x" * 65, "ünï", ""])
def test_invalid_usernames(name: str) -> None:
    with pytest.raises(AuthError) as exc:
        service.normalize_username(name)
    assert exc.value.code == "invalid_username"


def test_username_normalised() -> None:
    assert service.normalize_username("  Alice.B-1 ") == "alice.b-1"


def test_password_policy() -> None:
    with pytest.raises(AuthError, match="at least 10"):
        service.check_password_policy("short", AUTH)
    with pytest.raises(AuthError, match="too long"):
        service.check_password_policy("x" * 2000, AUTH)
    service.check_password_policy("long enough pw", AUTH)


async def test_create_user_and_case_insensitive_uniqueness(db: AsyncSession) -> None:
    u = await service.create_user(db, AUTH, "Alice", PASSWORD)
    assert u.username == "alice" and u.password_hash and not u.is_admin and u.is_active
    with pytest.raises(AuthError) as exc:
        await service.create_user(db, AUTH, "ALICE", PASSWORD)
    assert exc.value.code == "username_taken"
    assert await service.count_users(db) == 1


async def test_verify_credentials_paths(db: AsyncSession) -> None:
    user = await service.create_user(db, AUTH, "alice", PASSWORD)
    ok = await service.verify_credentials(db, "ALICE", PASSWORD, NOW)
    assert ok.id == user.id and ok.last_login_at == NOW
    for who, pw in [("alice", "wrong"), ("nobody", PASSWORD), ("alice", "x" * 5000)]:
        with pytest.raises(InvalidCredentials):
            await service.verify_credentials(db, who, pw)
    user.is_active = False
    with pytest.raises(InvalidCredentials):
        await service.verify_credentials(db, "alice", PASSWORD)


async def test_passwordless_user_cannot_log_in_and_unknown_user_costs_a_hash(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await service.create_user(db, AUTH, "proxyuser", None)
    burned: list[str] = []
    monkeypatch.setattr(service, "burn_verification", burned.append)
    for who in ("proxyuser", "ghost"):
        with pytest.raises(InvalidCredentials):
            await service.verify_credentials(db, who, "whatever-pass")
    assert len(burned) == 2  # same work whether or not the account exists


async def test_login_upgrades_weak_hash(db: AsyncSession) -> None:
    from argon2 import PasswordHasher

    user = await service.create_user(db, AUTH, "alice", PASSWORD)
    old = user.password_hash
    passwords.set_hasher(PasswordHasher(time_cost=2, memory_cost=8, parallelism=1))
    await service.verify_credentials(db, "alice", PASSWORD)
    assert user.password_hash != old and passwords.verify_password(
        user.password_hash or "", PASSWORD
    )


async def test_session_lifecycle(db: AsyncSession) -> None:
    user = await service.create_user(db, AUTH, "alice", PASSWORD)
    token = await service.create_session(db, AUTH, user, "UA/1", NOW)
    row = await db.scalar(select(AuthSession))
    assert (
        row is not None
        and row.token_hash == tokens.hash_token(token)
        and token not in row.token_hash
    )
    assert (await service.user_for_session(db, token, NOW + timedelta(days=1))) is user
    assert await service.user_for_session(db, token, NOW + timedelta(days=31)) is None  # expired
    assert await service.user_for_session(db, "bogus", NOW) is None
    await service.delete_session(db, token)
    assert await service.user_for_session(db, token, NOW) is None


async def test_session_touch_is_rate_limited_and_inactive_users_rejected(db: AsyncSession) -> None:
    user = await service.create_user(db, AUTH, "alice", PASSWORD)
    token = await service.create_session(db, AUTH, user, None, NOW)
    row = await db.scalar(select(AuthSession))
    assert row is not None
    await service.user_for_session(db, token, NOW + timedelta(minutes=1))
    assert row.last_seen_at == NOW
    await service.user_for_session(db, token, NOW + timedelta(minutes=10))
    assert row.last_seen_at == NOW + timedelta(minutes=10)
    user.is_active = False
    assert await service.user_for_session(db, token, NOW + timedelta(minutes=11)) is None


async def test_expired_sessions_are_purged_on_new_login(db: AsyncSession) -> None:
    user = await service.create_user(db, AUTH, "alice", PASSWORD)
    await service.create_session(db, AUTH, user, None, NOW)
    await service.create_session(db, AUTH, user, None, NOW + timedelta(days=60))
    assert len((await db.execute(select(AuthSession))).scalars().all()) == 1


async def test_delete_user_sessions_can_keep_current(db: AsyncSession) -> None:
    user = await service.create_user(db, AUTH, "alice", PASSWORD)
    keep = await service.create_session(db, AUTH, user, None, NOW)
    other = await service.create_session(db, AUTH, user, None, NOW)
    await service.delete_user_sessions(db, user.id, keep_token=keep)
    assert await service.user_for_session(db, keep, NOW) is user
    assert await service.user_for_session(db, other, NOW) is None
    await service.delete_user_sessions(db, user.id)
    assert await service.user_for_session(db, keep, NOW) is None


async def test_api_key_lifecycle(db: AsyncSession) -> None:
    user = await service.create_user(db, AUTH, "alice", PASSWORD)
    key, token = await service.create_api_key(db, user, "  home server  ", NOW + timedelta(days=1))
    assert key.name == "home server" and key.prefix == token[:9]
    assert token not in key.token_hash and key.token_hash == tokens.hash_token(token)
    assert await service.user_for_api_key(db, token, NOW) is user
    assert key.last_used_at == NOW
    assert await service.user_for_api_key(db, token, NOW + timedelta(days=2)) is None  # expired
    assert await service.user_for_api_key(db, "lt_nope", NOW) is None
    assert [k.id for k in await service.list_api_keys(db, user.id)] == [key.id]
    assert not await service.revoke_api_key(db, user.id + 1, key.id)  # not yours
    assert await service.revoke_api_key(db, user.id, key.id, NOW)
    assert await service.user_for_api_key(db, token, NOW) is None
    assert await service.list_api_keys(db, user.id) == []
    assert not await service.revoke_api_key(db, user.id, key.id)


async def test_api_key_of_inactive_user_rejected(db: AsyncSession) -> None:
    user = await service.create_user(db, AUTH, "alice", PASSWORD)
    _, token = await service.create_api_key(db, user, "k")
    user.is_active = False
    assert await service.user_for_api_key(db, token) is None


async def test_unnamed_key_gets_default_name(db: AsyncSession) -> None:
    user = await service.create_user(db, AUTH, "alice", PASSWORD)
    key, _ = await service.create_api_key(db, user, "   ")
    assert key.name == "key"


async def test_proxy_user_creation_rules(db: AsyncSession) -> None:
    cfg = AuthSettings(mode="proxy", proxy_admins=["Boss"])
    boss = await service.get_or_create_proxy_user(db, cfg, "boss")
    pleb = await service.get_or_create_proxy_user(db, cfg, "pleb")
    assert boss and boss.is_admin and boss.password_hash is None
    assert pleb and not pleb.is_admin
    assert (await service.get_or_create_proxy_user(db, cfg, "pleb")) is pleb
    assert await service.get_or_create_proxy_user(db, cfg, "bad name!") is None
    pleb.is_active = False
    assert await service.get_or_create_proxy_user(db, cfg, "pleb") is None
    no_create = AuthSettings(mode="proxy", proxy_auto_create=False)
    assert await service.get_or_create_proxy_user(db, no_create, "newcomer") is None


# --- first-run setup & status ---------------------------------------------------------


def test_status_before_and_after_setup(fresh: TestClient) -> None:
    s = fresh.get("/api/auth/status").json()
    assert s == {"mode": "local", "setup_required": True, "authenticated": False, "user": None}
    setup_admin(fresh)
    s = fresh.get("/api/auth/status").json()
    assert s["setup_required"] is False and s["authenticated"] and s["user"]["username"] == "admin"
    assert s["user"]["is_admin"] and "password_hash" not in str(s)


def test_setup_creates_admin_logs_in_and_sets_a_hardened_cookie(fresh: TestClient) -> None:
    r = fresh.post("/api/auth/setup", json={"username": "Admin", "password": PASSWORD})
    assert r.status_code == 201 and r.json()["username"] == "admin" and r.json()["is_admin"]
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/" in cookie
    assert "secure" not in cookie  # plain-http test client
    assert fresh.get("/api/auth/me").json()["username"] == "admin"


def test_setup_can_only_run_once(fresh: TestClient) -> None:
    setup_admin(fresh)
    r = fresh.post("/api/auth/setup", json={"username": "evil", "password": PASSWORD})
    assert r.status_code == 409


def test_setup_validates_input(fresh: TestClient) -> None:
    assert (
        fresh.post("/api/auth/setup", json={"username": "ab", "password": PASSWORD}).status_code
        == 400
    )
    assert (
        fresh.post("/api/auth/setup", json={"username": "admin", "password": "short"}).status_code
        == 400
    )
    assert fresh.get("/api/auth/status").json()["setup_required"] is True  # nothing was created


def test_setup_token_is_enforced_when_configured() -> None:
    with make_client(AuthSettings(setup_token=SecretStr("s3tup-t0ken"))) as c:
        body = {"username": "admin", "password": PASSWORD}
        assert c.post("/api/auth/setup", json=body).status_code == 403
        assert c.post("/api/auth/setup", json={**body, "setup_token": "wrong"}).status_code == 403
        assert (
            c.post("/api/auth/setup", json={**body, "setup_token": "s3tup-t0ken"}).status_code
            == 201
        )


def test_secure_cookie_over_https() -> None:
    with make_client(base_url="https://testserver") as c:
        r = c.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert "secure" in r.headers["set-cookie"].lower()


def test_secure_cookie_explicit_override() -> None:
    with make_client(AuthSettings(cookie_secure=True)) as c:
        r = c.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert "secure" in r.headers["set-cookie"].lower()


# --- secure by default ----------------------------------------------------------------


def test_every_non_public_route_rejects_anonymous_callers(fresh: TestClient) -> None:
    """The guard against ever shipping an unprotected endpoint."""
    checked = 0
    for route in api_routes(fresh.app):
        if getattr(route.endpoint, "__lumtracker_public__", False):
            continue
        path = re.sub(r"\{[^}]+\}", "1", route.path)
        for method in route.methods or ():
            r = fresh.request(method, path, json={})
            assert r.status_code == 401, f"{method} {path} is not protected ({r.status_code})"
            assert r.headers["www-authenticate"] == "Bearer"
            checked += 1
    assert checked >= 10


def test_public_routes_are_exactly_the_expected_ones(fresh: TestClient) -> None:
    public = {
        f"{m} {r.path}"
        for r in api_routes(fresh.app)
        if getattr(r.endpoint, "__lumtracker_public__", False)
        for m in (r.methods or ())
    }
    assert public == {
        "GET /api/health",
        "GET /api/version",
        "GET /api/auth/status",
        "POST /api/auth/setup",
        "POST /api/auth/login",
        "POST /api/integrations/webhook/{instance_id}",
        "GET /api/calendar.ics",  # authenticated by its own per-user feed token
    }


def test_spa_shell_stays_reachable_without_login(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html>app</html>")
    app = create_app(Settings(static_dir=tmp_path))
    with TestClient(app) as c:
        assert c.get("/").text == "<html>app</html>"
        assert c.get("/library/3").text == "<html>app</html>"
        assert c.get("/api/providers").status_code == 401
        assert c.get("/api/nope").status_code == 404  # never serves the SPA for /api


# --- login / logout -------------------------------------------------------------------


def test_login_logout_roundtrip(auth_client: TestClient) -> None:
    other = TestClient(auth_client.app)
    with other:
        assert login(other, "admin") == 200
        assert other.get("/api/auth/me").status_code == 200
        assert other.post("/api/auth/logout").status_code == 204
        assert other.get("/api/auth/me").status_code == 401  # cookie cleared AND session deleted


def test_logout_invalidates_the_session_server_side(auth_client: TestClient) -> None:
    stolen = auth_client.cookies.get("lumtracker_session")
    assert auth_client.post("/api/auth/logout").status_code == 204
    replay = TestClient(auth_client.app, cookies={"lumtracker_session": stolen})
    with replay:
        assert replay.get("/api/auth/me").status_code == 401


def test_login_failures_are_uniform(auth_client: TestClient) -> None:
    a = auth_client.post(
        "/api/auth/login", json={"username": "admin", "password": "wrong-pass-123"}
    )
    b = auth_client.post(
        "/api/auth/login", json={"username": "nobody", "password": "wrong-pass-123"}
    )
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["message"] == b.json()["error"]["message"]


def test_login_is_throttled_per_user_and_address() -> None:
    with make_client(AuthSettings(login_max_failures=3)) as c:
        setup_admin(c)
        c.post("/api/auth/logout")
        for _ in range(3):
            assert login(c, "admin", "wrong-pass-123") == 401
        blocked = c.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
        assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) >= 1
        # the right password does not bypass the lock, and other usernames are unaffected
        assert login(c, "someone-else", "wrong-pass-123") == 401


def test_successful_login_resets_the_failure_count() -> None:
    with make_client(AuthSettings(login_max_failures=3)) as c:
        setup_admin(c)
        c.post("/api/auth/logout")
        for _ in range(2):
            login(c, "admin", "wrong-pass-123")
        assert login(c, "admin") == 200
        c.post("/api/auth/logout")
        for _ in range(2):
            assert login(c, "admin", "wrong-pass-123") == 401


def test_overlong_credentials_are_rejected_cheaply(auth_client: TestClient) -> None:
    r = auth_client.post("/api/auth/login", json={"username": "a" * 100, "password": "x" * 5000})
    assert r.status_code == 422


# --- API keys -------------------------------------------------------------------------


def test_api_key_flow(auth_client: TestClient) -> None:
    created = auth_client.post("/api/auth/keys", json={"name": "script"})
    assert created.status_code == 201
    token = created.json()["token"]
    assert token.startswith("lt_")
    listed = auth_client.get("/api/auth/keys").json()
    assert [k["name"] for k in listed] == ["script"] and "token" not in listed[0]
    assert listed[0]["prefix"] == token[:9]

    bare = TestClient(auth_client.app)
    with bare:
        assert bare.get("/api/auth/me").status_code == 401
        assert (
            bare.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()[
                "username"
            ]
            == "admin"
        )
        assert bare.get("/api/auth/me", headers={"X-Api-Key": token}).status_code == 200
        assert (
            bare.get("/api/auth/me", headers={"Authorization": "Bearer lt_wrong"}).status_code
            == 401
        )
        key_id = created.json()["id"]
        assert auth_client.delete(f"/api/auth/keys/{key_id}").status_code == 204
        assert bare.get("/api/auth/me", headers={"X-Api-Key": token}).status_code == 401
    assert auth_client.get("/api/auth/keys").json() == []
    assert auth_client.delete(f"/api/auth/keys/{key_id}").status_code == 404


def test_invalid_api_key_does_not_fall_back_to_a_valid_cookie(auth_client: TestClient) -> None:
    assert auth_client.get("/api/auth/me").status_code == 200
    r = auth_client.get("/api/auth/me", headers={"Authorization": "Bearer lt_garbage"})
    assert r.status_code == 401


def test_keys_are_private_to_their_owner(auth_client: TestClient) -> None:
    new_user(auth_client, "bob")
    key_id = auth_client.post("/api/auth/keys", json={"name": "mine"}).json()["id"]
    with TestClient(auth_client.app) as bob:
        assert login(bob, "bob") == 200
        assert bob.get("/api/auth/keys").json() == []
        assert bob.delete(f"/api/auth/keys/{key_id}").status_code == 404


def test_expired_api_key_is_rejected(auth_client: TestClient) -> None:
    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    token = auth_client.post("/api/auth/keys", json={"name": "old", "expires_at": past}).json()[
        "token"
    ]
    with TestClient(auth_client.app) as bare:
        assert bare.get("/api/auth/me", headers={"X-Api-Key": token}).status_code == 401


def test_key_name_validation(auth_client: TestClient) -> None:
    assert auth_client.post("/api/auth/keys", json={"name": ""}).status_code == 422


# --- CSRF -----------------------------------------------------------------------------


def test_cross_origin_writes_with_a_session_cookie_are_blocked(auth_client: TestClient) -> None:
    evil = {"Origin": "https://evil.example"}
    assert auth_client.post("/api/auth/keys", json={"name": "x"}, headers=evil).status_code == 403
    assert (
        auth_client.post(
            "/api/auth/keys", json={"name": "x"}, headers={"Sec-Fetch-Site": "cross-site"}
        ).status_code
        == 403
    )
    same = {"Origin": "http://testserver"}
    assert auth_client.post("/api/auth/keys", json={"name": "x"}, headers=same).status_code == 201
    assert auth_client.get("/api/auth/me", headers=evil).status_code == 200  # reads are safe
    assert auth_client.post("/api/auth/keys", json={"name": "y"}).status_code == 201  # no Origin


def test_api_keys_are_not_subject_to_the_origin_check(auth_client: TestClient) -> None:
    token = auth_client.post("/api/auth/keys", json={"name": "k"}).json()["token"]
    with TestClient(auth_client.app) as bare:
        r = bare.post(
            "/api/auth/keys",
            json={"name": "z"},
            headers={"X-Api-Key": token, "Origin": "https://other.example"},
        )
        assert r.status_code == 201


# --- password change ------------------------------------------------------------------


def test_change_password_revokes_other_sessions_but_keeps_this_one(auth_client: TestClient) -> None:
    with TestClient(auth_client.app) as laptop:
        assert login(laptop, "admin") == 200
        new = "an even longer new password"
        r = auth_client.post(
            "/api/auth/password", json={"current_password": PASSWORD, "new_password": new}
        )
        assert r.status_code == 204
        assert auth_client.get("/api/auth/me").status_code == 200  # current session kept
        assert laptop.get("/api/auth/me").status_code == 401  # other session ended
    with TestClient(auth_client.app) as fresh_login:
        assert login(fresh_login, "admin") == 401
        assert login(fresh_login, "admin", new) == 200


def test_change_password_checks_current_and_policy(auth_client: TestClient) -> None:
    bad = auth_client.post(
        "/api/auth/password", json={"current_password": "nope-nope-nope", "new_password": "x" * 12}
    )
    assert bad.status_code == 403
    weak = auth_client.post(
        "/api/auth/password", json={"current_password": PASSWORD, "new_password": "short"}
    )
    assert weak.status_code == 400
    assert login(TestClient(auth_client.app), "admin") == 200


# --- user administration --------------------------------------------------------------


def test_non_admins_cannot_manage_users(auth_client: TestClient) -> None:
    new_user(auth_client, "bob")
    with TestClient(auth_client.app) as bob:
        assert login(bob, "bob") == 200
        assert bob.get("/api/users").status_code == 403
        assert (
            bob.post("/api/users", json={"username": "x" * 5, "password": PASSWORD}).status_code
            == 403
        )
        assert bob.patch("/api/users/1", json={"is_admin": False}).status_code == 403
        assert bob.delete("/api/users/1").status_code == 403


def test_admin_user_management(auth_client: TestClient) -> None:
    new_user(auth_client, "bob")
    users = auth_client.get("/api/users").json()
    assert [u["username"] for u in users] == ["admin", "bob"]
    assert all("password" not in u and "hash" not in str(u) for u in users)
    bob_id = users[1]["id"]
    assert (
        auth_client.post("/api/users", json={"username": "BOB", "password": PASSWORD}).status_code
        == 409
    )
    r = auth_client.patch(f"/api/users/{bob_id}", json={"is_admin": True})
    assert r.json()["is_admin"] is True
    assert auth_client.patch("/api/users/999", json={"is_admin": True}).status_code == 404
    assert auth_client.delete(f"/api/users/{bob_id}").status_code == 204
    assert auth_client.delete(f"/api/users/{bob_id}").status_code == 404


def test_deactivating_a_user_ends_their_sessions_and_blocks_login(auth_client: TestClient) -> None:
    new_user(auth_client, "bob")
    bob_id = next(u["id"] for u in auth_client.get("/api/users").json() if u["username"] == "bob")
    with TestClient(auth_client.app) as bob:
        assert login(bob, "bob") == 200
        assert (
            auth_client.patch(f"/api/users/{bob_id}", json={"is_active": False}).status_code == 200
        )
        assert bob.get("/api/auth/me").status_code == 401
        assert login(bob, "bob") == 401


def test_admin_password_reset_signs_the_user_out(auth_client: TestClient) -> None:
    new_user(auth_client, "bob")
    bob_id = next(u["id"] for u in auth_client.get("/api/users").json() if u["username"] == "bob")
    with TestClient(auth_client.app) as bob:
        assert login(bob, "bob") == 200
        assert (
            auth_client.patch(f"/api/users/{bob_id}", json={"password": "short"}).status_code == 400
        )
        assert (
            auth_client.patch(
                f"/api/users/{bob_id}", json={"password": "brand new password"}
            ).status_code
            == 200
        )
        assert bob.get("/api/auth/me").status_code == 401
        assert login(bob, "bob", "brand new password") == 200


def test_the_last_active_admin_is_protected(auth_client: TestClient) -> None:
    me = auth_client.get("/api/auth/me").json()["id"]
    assert auth_client.patch(f"/api/users/{me}", json={"is_admin": False}).status_code == 409
    assert auth_client.patch(f"/api/users/{me}", json={"is_active": False}).status_code == 409
    assert auth_client.delete(f"/api/users/{me}").status_code == 409  # also self-delete
    new_user(auth_client, "bob", is_admin=True)
    assert auth_client.patch(f"/api/users/{me}", json={"is_admin": False}).status_code == 200


def test_cannot_delete_yourself_even_with_other_admins(auth_client: TestClient) -> None:
    new_user(auth_client, "bob", is_admin=True)
    me = auth_client.get("/api/auth/me").json()["id"]
    assert auth_client.delete(f"/api/users/{me}").status_code == 409


def test_deleting_a_user_cascades_their_sessions_and_keys(auth_client: TestClient) -> None:
    new_user(auth_client, "bob")
    bob_id = next(u["id"] for u in auth_client.get("/api/users").json() if u["username"] == "bob")
    with TestClient(auth_client.app) as bob:
        login(bob, "bob")
        token = bob.post("/api/auth/keys", json={"name": "k"}).json()["token"]
        assert auth_client.delete(f"/api/users/{bob_id}").status_code == 204
        assert bob.get("/api/auth/me").status_code == 401
        assert bob.get("/api/auth/me", headers={"X-Api-Key": token}).status_code == 401


# --- proxy mode -----------------------------------------------------------------------


def proxy_client(**kw: Any) -> TestClient:
    cfg = AuthSettings(mode="proxy", proxy_trusted_networks=["10.0.0.0/8"], **kw)
    return make_client(cfg, client=("10.1.2.3", 5000))


def test_proxy_header_authenticates_from_a_trusted_network() -> None:
    with proxy_client() as c:
        assert c.get("/api/auth/me").status_code == 401  # no header
        r = c.get("/api/auth/me", headers={"Remote-User": "Alice"})
        assert r.status_code == 200 and r.json()["username"] == "alice"
        assert r.json()["has_password"] is False and r.json()["is_admin"] is False


def test_proxy_header_is_ignored_from_untrusted_addresses() -> None:
    cfg = AuthSettings(mode="proxy", proxy_trusted_networks=["10.0.0.0/8"])
    with make_client(cfg, client=("203.0.113.9", 5000)) as c:
        assert c.get("/api/auth/me", headers={"Remote-User": "admin"}).status_code == 401
    with make_client(cfg) as c:  # TestClient's default client host is not an IP at all
        assert c.get("/api/auth/me", headers={"Remote-User": "admin"}).status_code == 401


def test_proxy_mode_with_no_trusted_networks_trusts_nobody() -> None:
    with make_client(AuthSettings(mode="proxy"), client=("10.1.2.3", 1)) as c:
        assert c.get("/api/auth/me", headers={"Remote-User": "admin"}).status_code == 401


def test_bad_trusted_network_entries_never_grant_trust() -> None:
    cfg = AuthSettings(mode="proxy", proxy_trusted_networks=["nonsense", "10.0.0.0/8"])
    with make_client(cfg, client=("192.168.1.1", 1)) as c:
        assert c.get("/api/auth/me", headers={"Remote-User": "x-user"}).status_code == 401
    with make_client(cfg, client=("10.9.9.9", 1)) as c:
        assert c.get("/api/auth/me", headers={"Remote-User": "x-user"}).status_code == 200


def test_proxy_admins_and_custom_header_and_auto_create_off() -> None:
    with proxy_client(proxy_admins=["boss"], proxy_header="X-Forwarded-User") as c:
        r = c.get("/api/auth/me", headers={"X-Forwarded-User": "boss"})
        assert r.json()["is_admin"] is True
        assert c.get("/api/auth/me", headers={"Remote-User": "boss"}).status_code == 401
    with proxy_client(proxy_auto_create=False) as c:
        assert c.get("/api/auth/me", headers={"Remote-User": "stranger"}).status_code == 401


def test_proxy_mode_disables_local_login_and_setup() -> None:
    with proxy_client() as c:
        s = c.get("/api/auth/status").json()
        assert s["mode"] == "proxy" and s["setup_required"] is False
        assert (
            c.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD}).status_code
            == 403
        )
        assert (
            c.post("/api/auth/login", json={"username": "admin", "password": PASSWORD}).status_code
            == 403
        )
        headers = {"Remote-User": "alice"}
        r = c.post(
            "/api/auth/password",
            json={"current_password": "x", "new_password": "y" * 12},
            headers=headers,
        )
        assert r.status_code == 403


def test_api_keys_work_in_proxy_mode_and_cookies_do_not() -> None:
    with proxy_client() as c:
        h = {"Remote-User": "alice"}
        token = c.post("/api/auth/keys", json={"name": "k"}, headers=h).json()["token"]
        with TestClient(c.app, client=("203.0.113.9", 1)) as outside:
            assert (
                outside.get("/api/auth/me", headers={"X-Api-Key": token}).json()["username"]
                == "alice"
            )
            outside.cookies.set("lumtracker_session", "anything")
            assert outside.get("/api/auth/me").status_code == 401


def test_proxy_user_deactivated_is_rejected() -> None:
    with proxy_client() as c:
        h = {"Remote-User": "alice"}
        c.get("/api/auth/me", headers=h)
        admin = {"Remote-User": "root"}
        c2 = proxy_client(proxy_admins=["root"])
        c2.close()
        # make alice inactive directly through the app's session factory
        import asyncio

        async def deactivate() -> None:
            async with cast(Any, c.app).state.session_factory() as s:
                user = await s.scalar(select(User).where(User.username == "alice"))
                user.is_active = False
                await s.commit()

        asyncio.run(deactivate())
        assert c.get("/api/auth/me", headers=h).status_code == 401
        assert admin  # silence unused


# --- schema ---------------------------------------------------------------------------


def test_auth_migration_gives_existing_users_safe_defaults(tmp_path: Path) -> None:
    import sqlite3
    from contextlib import closing

    from lumtracker.db import run_migrations_sync

    url = f"sqlite+aiosqlite:///{tmp_path / 'old.db'}"
    run_migrations_sync(url, "0004")
    with closing(sqlite3.connect(tmp_path / "old.db")) as conn:
        conn.execute(
            "INSERT INTO user (id, username, created_at) VALUES (1, 'legacy', '2026-01-01')"
        )
        conn.commit()
    run_migrations_sync(url)
    with closing(sqlite3.connect(tmp_path / "old.db")) as conn:
        row = conn.execute("SELECT is_admin, is_active, password_hash FROM user").fetchone()
    assert row == (0, 1, None)


def test_apikey_and_session_models_are_registered() -> None:
    assert ApiKey.__tablename__ == "api_key" and AuthSession.__tablename__ == "auth_session"
