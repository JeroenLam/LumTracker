"""Password hashing with Argon2id."""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()
_dummy_hash: str | None = None


def set_hasher(hasher: PasswordHasher) -> None:
    """Replace the hasher (tests use cheap parameters to stay fast)."""
    global _hasher, _dummy_hash
    _hasher = hasher
    _dummy_hash = None


def hash_password(password: str) -> str:
    """Return an encoded Argon2id hash (salt and parameters included)."""
    return _hasher.hash(password)


def verify_password(encoded: str, password: str) -> bool:
    """Constant-time check; malformed hashes simply fail."""
    try:
        return _hasher.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(encoded: str) -> bool:
    """Whether ``encoded`` uses weaker parameters than the current configuration."""
    return _hasher.check_needs_rehash(encoded)


def burn_verification(password: str) -> None:
    """Spend the same time as a real verification.

    Called when the username does not exist so response time does not reveal which usernames
    are registered.
    """
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = _hasher.hash("lumtracker-dummy")
    verify_password(_dummy_hash, password)
