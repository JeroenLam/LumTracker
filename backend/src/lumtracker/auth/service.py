"""Account, session and API-key operations. Functions flush; callers commit."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.passwords import (
    burn_verification,
    hash_password,
    needs_rehash,
    verify_password,
)
from lumtracker.auth.tokens import (
    display_prefix,
    hash_token,
    new_api_key,
    new_session_token,
)
from lumtracker.config import AuthSettings
from lumtracker.models import ApiKey, AuthSession, User
from lumtracker.models.types import utcnow

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,63}$")
#: Don't write ``last_seen`` / ``last_used`` on every request.
TOUCH_INTERVAL = timedelta(minutes=5)
#: Hard cap so Argon2 cannot be used to burn CPU with megabyte-long "passwords".
MAX_PASSWORD_LENGTH = 1024


class AuthError(Exception):
    """A rejected account operation; ``code`` is machine-readable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class InvalidCredentials(AuthError):
    """Wrong username/password (deliberately indistinguishable)."""

    def __init__(self) -> None:
        super().__init__("invalid_credentials", "Invalid username or password")


def normalize_username(username: str) -> str:
    """Lowercase and validate a username."""
    name = username.strip().lower()
    if not USERNAME_RE.match(name):
        raise AuthError(
            "invalid_username",
            "Username must be 3-64 characters: letters, digits, '.', '_' or '-'",
        )
    return name


def check_password_policy(password: str, settings: AuthSettings) -> None:
    """Enforce length limits (no composition rules; length is what matters)."""
    if len(password) < settings.min_password_length:
        raise AuthError(
            "weak_password", f"Password must be at least {settings.min_password_length} characters"
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise AuthError("invalid_password", "Password is too long")


# --- users -------------------------------------------------------------------------------


async def count_users(session: AsyncSession) -> int:
    """Number of accounts."""
    return int(await session.scalar(select(func.count()).select_from(User)) or 0)


async def count_active_admins(session: AsyncSession) -> int:
    """Number of active admin accounts."""
    stmt = select(func.count()).select_from(User).where(User.is_admin, User.is_active)
    return int(await session.scalar(stmt) or 0)


async def get_user_by_name(session: AsyncSession, username: str) -> User | None:
    """Find a user by (normalised) username."""
    return await session.scalar(select(User).where(User.username == username.strip().lower()))


async def create_user(
    session: AsyncSession,
    settings: AuthSettings,
    username: str,
    password: str | None,
    *,
    is_admin: bool = False,
) -> User:
    """Create an account (``password=None`` for proxy-authenticated users)."""
    name = normalize_username(username)
    if password is not None:
        check_password_policy(password, settings)
    if await get_user_by_name(session, name) is not None:
        raise AuthError("username_taken", "That username is already taken")
    user = User(
        username=name,
        password_hash=hash_password(password) if password is not None else None,
        is_admin=is_admin,
    )
    session.add(user)
    await session.flush()
    return user


async def set_password(
    session: AsyncSession, settings: AuthSettings, user: User, new_password: str
) -> None:
    """Set a new password after checking the policy."""
    check_password_policy(new_password, settings)
    user.password_hash = hash_password(new_password)
    await session.flush()


async def verify_credentials(
    session: AsyncSession, username: str, password: str, now: datetime | None = None
) -> User:
    """Return the user for valid credentials, else raise :class:`InvalidCredentials`.

    Unknown users, passwordless (proxy) users and inactive users all cost one Argon2
    verification and produce the same error.
    """
    too_long = len(password) > MAX_PASSWORD_LENGTH
    user = None if too_long else await get_user_by_name(session, username)
    if user is None or not user.password_hash or not user.is_active:
        burn_verification(password[:MAX_PASSWORD_LENGTH])
        raise InvalidCredentials
    if not verify_password(user.password_hash, password):
        raise InvalidCredentials
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = now or utcnow()
    await session.flush()
    return user


# --- sessions ----------------------------------------------------------------------------


async def create_session(
    session: AsyncSession,
    settings: AuthSettings,
    user: User,
    user_agent: str | None,
    now: datetime | None = None,
) -> str:
    """Start a browser session; returns the secret cookie value (stored hashed)."""
    now = now or utcnow()
    await session.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
    token = new_session_token()
    session.add(
        AuthSession(
            user_id=user.id,
            token_hash=hash_token(token),
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(days=settings.session_ttl_days),
            user_agent=(user_agent or "")[:256] or None,
        )
    )
    await session.flush()
    return token


async def user_for_session(
    session: AsyncSession, token: str, now: datetime | None = None
) -> User | None:
    """The active user owning a valid, unexpired session token."""
    now = now or utcnow()
    row = await session.scalar(
        select(AuthSession).where(AuthSession.token_hash == hash_token(token))
    )
    if row is None or row.expires_at <= now:
        return None
    user = await session.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    if now - row.last_seen_at >= TOUCH_INTERVAL:
        row.last_seen_at = now
        await session.flush()
    return user


async def delete_session(session: AsyncSession, token: str) -> None:
    """End one session."""
    await session.execute(delete(AuthSession).where(AuthSession.token_hash == hash_token(token)))


async def delete_user_sessions(
    session: AsyncSession, user_id: int, *, keep_token: str | None = None
) -> None:
    """End all of a user's sessions, optionally keeping the current one."""
    stmt = delete(AuthSession).where(AuthSession.user_id == user_id)
    if keep_token is not None:
        stmt = stmt.where(AuthSession.token_hash != hash_token(keep_token))
    await session.execute(stmt)


# --- API keys ----------------------------------------------------------------------------


async def create_api_key(
    session: AsyncSession,
    user: User,
    name: str,
    expires_at: datetime | None = None,
) -> tuple[ApiKey, str]:
    """Create a key; the plaintext token is returned once and never stored."""
    token = new_api_key()
    key = ApiKey(
        user_id=user.id,
        name=name.strip()[:64] or "key",
        prefix=display_prefix(token),
        token_hash=hash_token(token),
        expires_at=expires_at,
    )
    session.add(key)
    await session.flush()
    return key, token


async def user_for_api_key(
    session: AsyncSession, token: str, now: datetime | None = None
) -> User | None:
    """The active user owning a valid API key."""
    now = now or utcnow()
    key = await session.scalar(select(ApiKey).where(ApiKey.token_hash == hash_token(token)))
    if key is None or key.revoked_at is not None:
        return None
    if key.expires_at is not None and key.expires_at <= now:
        return None
    user = await session.get(User, key.user_id)
    if user is None or not user.is_active:
        return None
    if key.last_used_at is None or now - key.last_used_at >= TOUCH_INTERVAL:
        key.last_used_at = now
        await session.flush()
    return user


async def list_api_keys(session: AsyncSession, user_id: int) -> list[ApiKey]:
    """A user's non-revoked keys, newest first."""
    stmt = (
        select(ApiKey)
        .where(ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None))
        .order_by(ApiKey.id.desc())
    )
    return list((await session.execute(stmt)).scalars())


async def revoke_api_key(
    session: AsyncSession, user_id: int, key_id: int, now: datetime | None = None
) -> bool:
    """Revoke one of the user's keys; ``False`` if it does not exist."""
    key = await session.scalar(
        select(ApiKey).where(
            ApiKey.id == key_id, ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None)
        )
    )
    if key is None:
        return False
    key.revoked_at = now or utcnow()
    await session.flush()
    return True


# --- reverse-proxy users -----------------------------------------------------------------


async def get_or_create_proxy_user(
    session: AsyncSession, settings: AuthSettings, username: str
) -> User | None:
    """Resolve the user named by the proxy header, creating it when allowed."""
    try:
        name = normalize_username(username)
    except AuthError:
        return None
    user = await get_user_by_name(session, name)
    if user is not None:
        return user if user.is_active else None
    if not settings.proxy_auto_create:
        return None
    admins = {a.strip().lower() for a in settings.proxy_admins}
    return await create_user(session, settings, name, None, is_admin=name in admins)
