"""Encryption of credentials at rest, and redaction of secrets from text.

* :class:`SecretBox` encrypts with Fernet (AES-128-CBC + HMAC-SHA256, authenticated). The
  Fernet key is derived from the configured master key with HKDF, so the master key can be
  any long random string.
* The master key comes from ``LUMTRACKER_SECRET_KEY`` / ``secret_key``; if unset a key file
  ``<data_dir>/secret.key`` is created on first start with mode ``0600``.
* Rotation: put the new key in ``secret_key`` and the old one(s) in ``previous_secret_keys``.
  Old keys can still decrypt, and :meth:`SecretBox.rotate` re-encrypts under the new key
  (the engine does this for every instance at startup).
"""

from __future__ import annotations

import base64
import logging
import os
import secrets
import stat
from collections.abc import Iterable, Sequence
from pathlib import Path
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from lumtracker.config import Settings
from lumtracker.integrations.errors import CredentialError

logger = logging.getLogger(__name__)

TOKEN_PREFIX = "enc:v1:"
KEY_FILENAME = "secret.key"
MIN_KEY_LENGTH = 16
REDACTED = "***"
_MIN_REDACT_LENGTH = 3


def _derive(master: str) -> Fernet:
    if len(master) < MIN_KEY_LENGTH:
        raise CredentialError(f"the secret key must be at least {MIN_KEY_LENGTH} characters long")
    raw = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"lumtracker-integration-secrets-v1"
    ).derive(master.encode())
    return Fernet(base64.urlsafe_b64encode(raw))


class SecretBox:
    """Encrypts and decrypts short secret strings under the master key."""

    def __init__(self, key: str, previous: Sequence[str] = ()) -> None:
        self._primary = _derive(key)
        self._all = MultiFernet([self._primary, *(_derive(k) for k in previous)])

    @staticmethod
    def is_token(value: object) -> bool:
        """Whether ``value`` looks like something :meth:`encrypt` produced."""
        return isinstance(value, str) and value.startswith(TOKEN_PREFIX)

    def encrypt(self, plaintext: str) -> str:
        """Encrypt under the primary key; the result is safe to store."""
        return TOKEN_PREFIX + self._primary.encrypt(plaintext.encode()).decode()

    def decrypt(self, token: str) -> str:
        """Decrypt a token. Raises :class:`CredentialError` (never the key or token) on failure."""
        if not self.is_token(token):
            raise CredentialError("stored credential is not in the expected format")
        try:
            return self._all.decrypt(token[len(TOKEN_PREFIX) :].encode()).decode()
        except InvalidToken:
            raise CredentialError(
                "stored credentials cannot be decrypted with the current secret key"
            ) from None

    def rotate(self, token: str) -> str:
        """Re-encrypt ``token`` under the primary key; unchanged if it already is."""
        if not self.is_token(token):
            raise CredentialError("stored credential is not in the expected format")
        try:
            self._primary.decrypt(token[len(TOKEN_PREFIX) :].encode())
            return token
        except InvalidToken:
            pass
        try:
            return TOKEN_PREFIX + self._all.rotate(token[len(TOKEN_PREFIX) :].encode()).decode()
        except InvalidToken:
            raise CredentialError(
                "stored credentials cannot be decrypted with the current secret key"
            ) from None


def _read_key_file(path: Path) -> str:
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        logger.warning("%s is accessible to other users (mode %o); run chmod 600", path, mode)
    return path.read_text().strip()


def load_or_create_key_file(path: Path) -> str:
    """Return the master key stored at ``path``, creating it (mode 0600) if absent."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return _read_key_file(path)
    with os.fdopen(fd, "w") as fh:
        fh.write(secrets.token_urlsafe(48) + "\n")
    logger.info("Generated a new credential encryption key at %s; back it up with your data", path)
    return _read_key_file(path)


def load_secret_box(settings: Settings) -> SecretBox:
    """Build the box from settings: explicit key first, else the key file in ``data_dir``."""
    if settings.secret_key is not None and settings.secret_key.get_secret_value():
        key = settings.secret_key.get_secret_value()
    else:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        key = load_or_create_key_file(settings.data_dir / KEY_FILENAME)
    previous = [k.get_secret_value() for k in settings.previous_secret_keys]
    return SecretBox(key, previous)


class Redactor:
    """Removes known secret values from text before it is stored, logged or returned."""

    def __init__(self, secret_values: Iterable[str] = ()) -> None:
        values: set[str] = set()
        for value in secret_values:
            if len(value) >= _MIN_REDACT_LENGTH:
                values.add(value)
                values.add(quote(value, safe=""))  # as it appears inside a URL
        self._values = sorted(values, key=len, reverse=True)  # longest first

    def __call__(self, text: str) -> str:
        """Return ``text`` with every secret replaced by ``***``."""
        for value in self._values:
            text = text.replace(value, REDACTED)
        return text
