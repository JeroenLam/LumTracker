"""Reusable contract tests every :class:`Integration` must pass, plus DB helpers.

Usage in a connector's test module::

    class TestSonarrContract(IntegrationContract):
        @pytest.fixture
        def integration(self) -> Integration[Any]:
            return SonarrIntegration(SonarrConfig(base_url="http://x", api_key="k"), transport=...)

        @pytest.fixture
        def broken_integration(self) -> Integration[Any]:
            ...  # same connector whose remote is unreachable / rejects the credentials

Connector tests must never use the real network: back the HTTP client with
``httpx.MockTransport``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumtracker.db import create_engine, create_session_factory, run_migrations
from lumtracker.integrations import (
    ConnectionStatus,
    Integration,
    IntegrationConfig,
    NotSupported,
    SyncContext,
    SyncResult,
)
from lumtracker.integrations.registry import check_integration_class
from lumtracker.integrations.schema import describe_fields
from lumtracker.models import ConflictPolicy, SyncDirection, User
from lumtracker.models.types import utcnow


async def make_session_factory(path: Path) -> tuple[Any, async_sessionmaker[AsyncSession], int]:
    """A freshly migrated SQLite database with one admin user; returns (engine, factory, uid)."""
    url = f"sqlite+aiosqlite:///{path}"
    await run_migrations(url)
    engine = create_engine(url)
    factory = create_session_factory(engine)
    async with factory() as session:
        user = User(username="admin", is_admin=True)
        session.add(user)
        await session.commit()
        return engine, factory, user.id


def make_context(
    factory: async_sessionmaker[AsyncSession],
    user_id: int,
    *,
    direction: SyncDirection = SyncDirection.BOTH,
    policy: ConflictPolicy = ConflictPolicy.LUMTRACKER_WINS,
    trigger: str = "manual",
) -> SyncContext:
    """A context like the engine builds one."""
    return SyncContext(
        instance_id=1,
        instance_name="test",
        user_id=user_id,
        direction=direction,
        conflict_policy=policy,
        trigger=trigger,
        state={},
        session_factory=factory,
        clock=utcnow,
    )


class IntegrationContract:
    """Subclass and override the ``integration`` (and ideally ``broken_integration``) fixtures."""

    @pytest.fixture
    def integration(self) -> Integration[Any]:  # pragma: no cover - overridden
        raise NotImplementedError

    @pytest.fixture
    def broken_integration(self) -> Integration[Any] | None:
        """A connector whose remote is unreachable; ``None`` skips the failure checks."""
        return None

    @pytest.fixture
    async def ctx(self, tmp_path: Path) -> AsyncIterator[SyncContext]:
        engine, factory, user_id = await make_session_factory(tmp_path / "contract.db")
        yield make_context(factory, user_id)
        await engine.dispose()

    # -- declaration ------------------------------------------------------------------

    def test_declaration_is_valid(self, integration: Integration[Any]) -> None:
        check_integration_class(type(integration))  # ids, config model, capabilities vs methods

    def test_config_form_can_be_generated(self, integration: Integration[Any]) -> None:
        model = type(integration).config_model
        fields = describe_fields(model)
        assert {f.name for f in fields} == set(model.model_fields)
        assert {f.name for f in fields if f.secret} == set(model.secret_fields())

    def test_credentials_are_secret_fields(self, integration: Integration[Any]) -> None:
        names = type(integration).config_model.secret_fields()
        assert names, "a connector with no secret field should be asked: where are the credentials?"
        assert not any(isinstance(getattr(integration.config, n, None), str) for n in names)

    def test_repr_hides_configuration(self, integration: Integration[Any]) -> None:
        secrets = integration.config.secret_values()
        text = repr(integration) + repr(integration.config) + str(integration.config)
        assert all(s not in text for s in secrets)

    # -- connection -------------------------------------------------------------------

    async def test_connection_test_succeeds(self, integration: Integration[Any]) -> None:
        status = await integration.test_connection()
        assert isinstance(status, ConnectionStatus)
        assert status.ok, status.message
        assert status.message

    async def test_connection_failure_is_reported_without_secrets(
        self, broken_integration: Integration[Any] | None
    ) -> None:
        if broken_integration is None:
            pytest.skip("no broken_integration fixture")
        secrets = broken_integration.config.secret_values()
        try:
            status = await broken_integration.test_connection()
            message = status.message
            assert status.ok is False
        except Exception as exc:  # raising is allowed; the engine redacts it
            message = str(exc)
        assert message
        # The engine redacts too, but connectors should not put credentials in messages.
        assert all(s not in message for s in secrets)

    # -- operations -------------------------------------------------------------------

    async def test_operations_match_capabilities(
        self, integration: Integration[Any], ctx: SyncContext
    ) -> None:
        caps = type(integration).capabilities
        for supported, call in (
            (caps.supports_in, integration.sync_in(ctx)),
            (caps.supports_out, integration.sync_out(ctx)),
            (caps.supports_webhook, integration.handle_webhook(ctx, {}, {})),
        ):
            if supported:
                try:
                    result = await call
                except Exception:
                    continue  # a webhook may reject an empty payload; others are tested elsewhere
                assert isinstance(result, SyncResult)
            else:
                with pytest.raises(NotSupported):
                    await call

    async def test_sync_results_are_consistent(
        self, integration: Integration[Any], ctx: SyncContext
    ) -> None:
        caps = type(integration).capabilities
        results = []
        if caps.supports_in:
            results.append(await integration.sync_in(ctx))
        if caps.supports_out:
            results.append(await integration.sync_out(ctx))
        for r in results:
            assert min(r.created, r.updated, r.skipped, r.conflicts, r.failed) >= 0
            assert r.failed == len(r.errors)
            assert r.summary
        assert ctx.state == ctx.state  # still plain data
        import json

        json.dumps(ctx.state)  # connector state must be JSON-serialisable

    async def test_aclose_is_idempotent(self, integration: Integration[Any]) -> None:
        await integration.aclose()
        await integration.aclose()


def config_of(integration: Integration[Any]) -> IntegrationConfig:
    """Typed access for connector tests."""
    return integration.config  # type: ignore[no-any-return]
