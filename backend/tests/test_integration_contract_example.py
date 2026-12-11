"""The example connector passes the shared contract (proves the contract is satisfiable)."""

from __future__ import annotations

from typing import Any

import pytest

from integration_contract import IntegrationContract
from lumtracker.integrations import Integration
from lumtracker.integrations.testing import ExampleConfig, ExampleIntegration, ExampleRemote


@pytest.fixture(autouse=True)
def _fresh_remote() -> None:
    ExampleIntegration.remote = ExampleRemote()


class TestExampleContract(IntegrationContract):
    @pytest.fixture
    def integration(self) -> Integration[Any]:
        return ExampleIntegration(ExampleConfig(base_url="http://x", api_key="k-correct-123"))  # type: ignore[arg-type]

    @pytest.fixture
    def broken_integration(self) -> Integration[Any]:
        ExampleIntegration.remote.down = True
        return ExampleIntegration(ExampleConfig(base_url="http://x", api_key="k-correct-123"))  # type: ignore[arg-type]
