"""Instance management: create/update/delete, credential encoding, webhook secrets.

Framework-free (no HTTP); callers commit. The HTTP layer is :mod:`.router`.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.integrations.base import Integration
from lumtracker.integrations.crypto import SecretBox
from lumtracker.integrations.errors import ConfigInvalid, UnknownInstance, UnknownIntegration
from lumtracker.integrations.schema import encode_config, merge_config, validate_config
from lumtracker.models import ConflictPolicy, IntegrationInstance, SyncDirection

Classes = Mapping[str, type[Integration[Any]]]

#: Slowest/fastest automatic interval an instance may ask for, minutes.
MIN_INTERVAL_MINUTES = 5
MAX_INTERVAL_MINUTES = 7 * 24 * 60
_DUMMY_HASH = hashlib.sha256(b"lumtracker-dummy-webhook-secret").hexdigest()


def new_webhook_secret() -> str:
    """A fresh random webhook secret (shown to the admin once; only its hash is stored)."""
    return secrets.token_urlsafe(32)


def hash_webhook_secret(secret: str) -> str:
    """SHA-256 hex digest. The secret is long and random, so a fast hash is appropriate."""
    return hashlib.sha256(secret.encode()).hexdigest()


def webhook_secret_matches(candidate: str | None, stored_hash: str | None) -> bool:
    """Constant-time check; always does the same work whether or not a secret is configured.

    Returns ``False`` when no secret is configured, so a disabled webhook can never be
    opened with an empty or any other value.
    """
    digest = hash_webhook_secret(candidate or "")
    ok = hmac.compare_digest(digest, stored_hash or _DUMMY_HASH)
    return ok and bool(candidate) and stored_hash is not None


def _cls(classes: Classes, integration_id: str) -> type[Integration[Any]]:
    try:
        return classes[integration_id]
    except KeyError:
        raise UnknownIntegration(integration_id) from None


def check_direction(cls: type[Integration[Any]], direction: SyncDirection) -> None:
    """Reject a direction the connector cannot do."""
    caps = cls.capabilities
    needs_in = direction in (SyncDirection.IN, SyncDirection.BOTH)
    needs_out = direction in (SyncDirection.OUT, SyncDirection.BOTH)
    problems = []
    if needs_in and not caps.supports_in:
        problems.append(f"{cls.name} cannot import from the remote")
    if needs_out and not caps.supports_out:
        problems.append(f"{cls.name} cannot export to the remote")
    if problems:
        raise ConfigInvalid([{"field": "direction", "message": "; ".join(problems)}])


def check_interval(interval: int | None) -> None:
    """Reject intervals outside the supported range (``None`` means manual only)."""
    if interval is not None and not MIN_INTERVAL_MINUTES <= interval <= MAX_INTERVAL_MINUTES:
        raise ConfigInvalid(
            [
                {
                    "field": "interval_minutes",
                    "message": f"must be between {MIN_INTERVAL_MINUTES} and "
                    f"{MAX_INTERVAL_MINUTES} minutes",
                }
            ]
        )


async def list_instances(session: AsyncSession) -> list[IntegrationInstance]:
    """Every instance, oldest first."""
    stmt = select(IntegrationInstance).order_by(IntegrationInstance.id)
    return list((await session.execute(stmt)).scalars().all())


async def get_instance(session: AsyncSession, instance_id: int) -> IntegrationInstance:
    """One instance or :class:`UnknownInstance`."""
    instance = await session.get(IntegrationInstance, instance_id)
    if instance is None:
        raise UnknownInstance(instance_id)
    return instance


async def create_instance(
    session: AsyncSession,
    classes: Classes,
    box: SecretBox,
    *,
    integration_id: str,
    name: str,
    user_id: int,
    config: Mapping[str, Any],
    enabled: bool,
    direction: SyncDirection,
    conflict_policy: ConflictPolicy,
    interval_minutes: int | None,
) -> tuple[IntegrationInstance, str | None]:
    """Validate and store a new instance.

    Returns the row and, for connectors that accept webhooks, the freshly generated webhook
    secret in plaintext (this is the only time it is available).
    """
    cls = _cls(classes, integration_id)
    check_direction(cls, direction)
    check_interval(interval_minutes)
    validated = validate_config(cls.config_model, config)
    secret = new_webhook_secret() if cls.capabilities.supports_webhook else None
    instance = IntegrationInstance(
        integration_id=integration_id,
        name=name,
        user_id=user_id,
        enabled=enabled,
        config=encode_config(cls.config_model, validated, box),
        state={},
        direction=direction,
        conflict_policy=conflict_policy,
        interval_minutes=interval_minutes,
        webhook_secret_hash=hash_webhook_secret(secret) if secret else None,
    )
    session.add(instance)
    await session.flush()
    return instance, secret


async def update_instance(
    session: AsyncSession,
    classes: Classes,
    box: SecretBox,
    instance: IntegrationInstance,
    changes: Mapping[str, Any],
) -> IntegrationInstance:
    """Apply a partial update (only keys present in ``changes``).

    ``config`` is merged field by field (see :func:`~.schema.merge_config`): omitted keys and
    blank secrets are kept.
    """
    cls = _cls(classes, instance.integration_id)
    direction = changes.get("direction", instance.direction)
    check_direction(cls, direction)
    if "interval_minutes" in changes:
        check_interval(changes["interval_minutes"])
    if "config" in changes and changes["config"] is not None:
        merged = merge_config(cls.config_model, instance.config, changes["config"], box)
        instance.config = encode_config(cls.config_model, merged, box)
    for key in ("name", "enabled", "direction", "conflict_policy", "interval_minutes"):
        if key in changes:
            setattr(instance, key, changes[key])
    await session.flush()
    return instance


async def delete_instance(session: AsyncSession, instance: IntegrationInstance) -> None:
    """Delete an instance; its sync log goes with it (``ON DELETE CASCADE``)."""
    await session.delete(instance)
    await session.flush()


def set_webhook_secret(instance: IntegrationInstance, classes: Classes) -> str:
    """Generate and store a new webhook secret; returns it (once). Rotates any previous one."""
    cls = _cls(classes, instance.integration_id)
    if not cls.capabilities.supports_webhook:
        raise ConfigInvalid(
            [{"field": "webhook", "message": f"{cls.name} does not accept webhooks"}]
        )
    secret = new_webhook_secret()
    instance.webhook_secret_hash = hash_webhook_secret(secret)
    return secret


def clear_webhook_secret(instance: IntegrationInstance) -> None:
    """Disable the instance's webhook (nothing can authenticate against it afterwards)."""
    instance.webhook_secret_hash = None


async def authenticate_webhook(
    session: AsyncSession, classes: Classes, instance_id: int, candidate: str | None
) -> IntegrationInstance | None:
    """The instance if ``candidate`` is its valid webhook secret; otherwise ``None``.

    Unknown instance, disabled instance, webhook off, unsupported connector and wrong secret
    are indistinguishable to the caller (and cost the same time).
    """
    instance = await session.get(IntegrationInstance, instance_id)
    stored = instance.webhook_secret_hash if instance is not None else None
    matches = webhook_secret_matches(candidate, stored)
    if instance is None or not matches or not instance.enabled:
        return None
    cls = classes.get(instance.integration_id)
    if cls is None or not cls.capabilities.supports_webhook:
        return None
    return instance
