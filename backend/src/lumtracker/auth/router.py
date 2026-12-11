"""HTTP endpoints for accounts, sessions, API keys and user administration."""

from __future__ import annotations

import hmac
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth import service
from lumtracker.auth.deps import current_user, optional_user, public, require_admin
from lumtracker.auth.service import AuthError
from lumtracker.auth.throttle import LoginThrottle
from lumtracker.config import AuthSettings
from lumtracker.db import get_session
from lumtracker.models import ApiKey, User

router = APIRouter(prefix="/api/auth", tags=["auth"])
users_router = APIRouter(prefix="/api/users", tags=["users"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]
AdminUser = Annotated[User, Depends(require_admin)]


def _settings(request: Request) -> AuthSettings:
    settings: AuthSettings = request.app.state.settings.auth
    return settings


def _throttle(request: Request) -> LoginThrottle:
    throttle: LoginThrottle = request.app.state.login_throttle
    return throttle


def _auth_http_error(exc: AuthError) -> HTTPException:
    status = {"username_taken": 409}.get(exc.code, 400)
    return HTTPException(status_code=status, detail=exc.message)


# --- schemas -----------------------------------------------------------------------------


class UserOut(BaseModel):
    """Public view of an account."""

    id: int
    username: str
    is_admin: bool
    is_active: bool
    has_password: bool
    created_at: datetime
    last_login_at: datetime | None

    @classmethod
    def of(cls, user: User) -> UserOut:
        """Build from the ORM object (never exposes the hash)."""
        return cls(
            id=user.id,
            username=user.username,
            is_admin=user.is_admin,
            is_active=user.is_active,
            has_password=user.password_hash is not None,
            created_at=user.created_at,
            last_login_at=user.last_login_at,
        )


class StatusOut(BaseModel):
    """What the login screen needs before anyone is authenticated."""

    mode: str
    setup_required: bool
    authenticated: bool
    user: UserOut | None = None


class Credentials(BaseModel):
    """Login body."""

    username: str = Field(max_length=64)
    password: str = Field(max_length=1024)


class SetupIn(Credentials):
    """First-run setup body."""

    setup_token: str | None = Field(default=None, max_length=256)


class PasswordChangeIn(BaseModel):
    """Change-password body."""

    current_password: str = Field(max_length=1024)
    new_password: str = Field(max_length=1024)


class ApiKeyIn(BaseModel):
    """Create-key body."""

    name: str = Field(min_length=1, max_length=64)
    expires_at: datetime | None = None


class ApiKeyOut(BaseModel):
    """A key's metadata (the secret is only shown at creation)."""

    id: int
    name: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None

    @classmethod
    def of(cls, key: ApiKey) -> ApiKeyOut:
        """Build from the ORM object."""
        return cls(
            id=key.id,
            name=key.name,
            prefix=key.prefix,
            created_at=key.created_at,
            last_used_at=key.last_used_at,
            expires_at=key.expires_at,
        )


class ApiKeyCreated(ApiKeyOut):
    """Creation response: includes the plaintext token, exactly once."""

    token: str


# --- cookie helpers ----------------------------------------------------------------------


def _set_cookie(request: Request, response: Response, token: str) -> None:
    settings = _settings(request)
    secure = settings.cookie_secure
    if secure is None:
        secure = request.url.scheme == "https"

    response.set_cookie(
        settings.cookie_name,
        token,
        max_age=int(settings.session_ttl_days * 86400),
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )


async def _start_session(
    request: Request, response: Response, session: AsyncSession, user: User
) -> None:
    token = await service.create_session(
        session, _settings(request), user, request.headers.get("user-agent")
    )
    await session.commit()
    _set_cookie(request, response, token)


def _require_local_mode(request: Request) -> None:
    if _settings(request).mode != "local":
        raise HTTPException(status_code=403, detail="Local login is disabled (proxy auth mode)")


# --- auth endpoints ----------------------------------------------------------------------


@router.get("/status", response_model=StatusOut)
@public
async def auth_status(
    request: Request, session: DbSession, user: Annotated[User | None, Depends(optional_user)]
) -> StatusOut:
    """Public: auth mode, whether first-run setup is pending, and who is signed in."""
    mode = _settings(request).mode
    return StatusOut(
        mode=mode,
        setup_required=mode == "local" and await service.count_users(session) == 0,
        authenticated=user is not None,
        user=UserOut.of(user) if user else None,
    )


@router.post("/setup", response_model=UserOut, status_code=201)
@public
async def setup(body: SetupIn, request: Request, response: Response, session: DbSession) -> UserOut:
    """Create the first (admin) account. Only possible while no account exists."""
    _require_local_mode(request)
    settings = _settings(request)
    if await service.count_users(session) > 0:
        raise HTTPException(status_code=409, detail="Setup has already been completed")
    if settings.setup_token is not None:
        supplied = (body.setup_token or "").encode()
        if not hmac.compare_digest(supplied, settings.setup_token.get_secret_value().encode()):
            raise HTTPException(status_code=403, detail="Invalid setup token")
    try:
        user = await service.create_user(
            session, settings, body.username, body.password, is_admin=True
        )
    except AuthError as exc:
        raise _auth_http_error(exc) from exc
    # Two concurrent setups could both pass the check above: the lower id wins.
    if await service.count_users(session) > 1:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Setup has already been completed")
    await _start_session(request, response, session, user)
    return UserOut.of(user)


@router.post("/login", response_model=UserOut)
@public
async def login(
    body: Credentials, request: Request, response: Response, session: DbSession
) -> UserOut:
    """Sign in with username and password; sets the session cookie."""
    _require_local_mode(request)
    throttle = _throttle(request)
    client = request.client.host if request.client else "unknown"
    key = f"{client}|{body.username.strip().lower()}"
    wait = throttle.retry_after(key)
    if wait is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many failed login attempts. Try again later.",
            headers={"Retry-After": str(int(wait))},
        )
    try:
        user = await service.verify_credentials(session, body.username, body.password)
    except AuthError as exc:
        throttle.record_failure(key)
        raise HTTPException(status_code=401, detail=exc.message) from exc
    throttle.reset(key)
    await _start_session(request, response, session, user)
    return UserOut.of(user)


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, session: DbSession, _: CurrentUser) -> None:
    """End the current browser session (a no-op for API-key callers)."""
    token = getattr(request.state, "session_token", None)
    if token is not None:
        await service.delete_session(session, token)
        await session.commit()
    response.delete_cookie(_settings(request).cookie_name, path="/")


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    """The authenticated user."""
    return UserOut.of(user)


@router.post("/password", status_code=204)
async def change_password(
    body: PasswordChangeIn, request: Request, session: DbSession, user: CurrentUser
) -> None:
    """Change your password; every *other* session is signed out."""
    _require_local_mode(request)
    db_user = await session.get(User, user.id)
    assert db_user is not None
    if not db_user.password_hash:
        raise HTTPException(status_code=400, detail="This account has no local password")
    try:
        await service.verify_credentials(session, db_user.username, body.current_password)
        await service.set_password(session, _settings(request), db_user, body.new_password)
    except service.InvalidCredentials as exc:
        raise HTTPException(status_code=403, detail="Current password is incorrect") from exc
    except AuthError as exc:
        raise _auth_http_error(exc) from exc
    await service.delete_user_sessions(
        session, db_user.id, keep_token=getattr(request.state, "session_token", None)
    )
    await session.commit()


@router.get("/keys", response_model=list[ApiKeyOut])
async def list_keys(session: DbSession, user: CurrentUser) -> list[ApiKeyOut]:
    """Your API keys (secrets are never shown again)."""
    return [ApiKeyOut.of(k) for k in await service.list_api_keys(session, user.id)]


@router.post("/keys", response_model=ApiKeyCreated, status_code=201)
async def create_key(body: ApiKeyIn, session: DbSession, user: CurrentUser) -> ApiKeyCreated:
    """Create an API key. The token is returned **once**; store it now."""
    key, token = await service.create_api_key(session, user, body.name, body.expires_at)
    await session.commit()
    return ApiKeyCreated(**ApiKeyOut.of(key).model_dump(), token=token)


@router.delete("/keys/{key_id}", status_code=204)
async def delete_key(key_id: int, session: DbSession, user: CurrentUser) -> None:
    """Revoke one of your API keys."""
    if not await service.revoke_api_key(session, user.id, key_id):
        raise HTTPException(status_code=404, detail="API key not found")
    await session.commit()


# --- user administration ----------------------------------------------------------------


class UserCreateIn(BaseModel):
    """Admin creates an account."""

    username: str = Field(max_length=64)
    password: str = Field(max_length=1024)
    is_admin: bool = False


class UserUpdateIn(BaseModel):
    """Admin edits an account; omitted fields stay unchanged."""

    is_admin: bool | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, max_length=1024)


@users_router.get("", response_model=list[UserOut])
async def list_users(session: DbSession, _: AdminUser) -> list[UserOut]:
    """All accounts (admin only)."""
    from sqlalchemy import select

    rows = (await session.execute(select(User).order_by(User.id))).scalars()
    return [UserOut.of(u) for u in rows]


@users_router.post("", response_model=UserOut, status_code=201)
async def create_user(
    body: UserCreateIn, request: Request, session: DbSession, _: AdminUser
) -> UserOut:
    """Create an account (admin only)."""
    try:
        user = await service.create_user(
            session, _settings(request), body.username, body.password, is_admin=body.is_admin
        )
    except AuthError as exc:
        raise _auth_http_error(exc) from exc
    await session.commit()
    return UserOut.of(user)


@users_router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: int, body: UserUpdateIn, request: Request, session: DbSession, admin: AdminUser
) -> UserOut:
    """Change role/active state or reset a password (admin only).

    The last active administrator can never be demoted or deactivated.
    """
    target = await session.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    removes_admin = (body.is_admin is False and target.is_admin) or (
        body.is_active is False and target.is_admin and target.is_active
    )
    if removes_admin and await service.count_active_admins(session) <= 1:
        raise HTTPException(status_code=409, detail="Cannot remove the last active administrator")
    if body.is_admin is not None:
        target.is_admin = body.is_admin
    if body.is_active is not None:
        target.is_active = body.is_active
    try:
        if body.password is not None:
            await service.set_password(session, _settings(request), target, body.password)
    except AuthError as exc:
        raise _auth_http_error(exc) from exc
    if body.is_active is False or body.password is not None:
        await service.delete_user_sessions(session, target.id)
    await session.commit()
    return UserOut.of(target)


@users_router.delete("/{user_id}", status_code=204)
async def delete_user(user_id: int, session: DbSession, admin: AdminUser) -> None:
    """Delete an account and its library (admin only; not yourself, not the last admin)."""
    if user_id == admin.id:
        raise HTTPException(status_code=409, detail="You cannot delete your own account")
    target = await session.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    if target.is_admin and target.is_active and await service.count_active_admins(session) <= 1:
        raise HTTPException(status_code=409, detail="Cannot remove the last active administrator")
    await session.delete(target)
    await session.commit()
