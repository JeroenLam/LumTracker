"""Opaque bearer tokens for sessions and API keys.

Tokens are long random strings; only their SHA-256 digest is stored, so a leaked database
does not leak usable credentials.
"""

from __future__ import annotations

import hashlib
import secrets

API_KEY_PREFIX = "lt_"


def hash_token(token: str) -> str:
    """Hex SHA-256 of ``token``."""
    return hashlib.sha256(token.encode()).hexdigest()


def new_session_token() -> str:
    """A fresh 256-bit session token."""
    return secrets.token_urlsafe(32)


def new_api_key() -> str:
    """A fresh API key, recognisable by its ``lt_`` prefix (helps secret scanners)."""
    return API_KEY_PREFIX + secrets.token_urlsafe(32)


def display_prefix(token: str) -> str:
    """Non-secret leading characters shown in the UI to tell keys apart."""
    return token[: len(API_KEY_PREFIX) + 6]
