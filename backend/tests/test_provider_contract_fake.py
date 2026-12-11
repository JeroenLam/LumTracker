"""The fake provider passes the shared contract (proves the contract itself is satisfiable)."""

import pytest

from fakes import FakeProvider
from lumtracker.models.enums import MediaType
from lumtracker.providers import MetadataProvider
from provider_contract import ProviderContract, Sample


class TestFakeProviderContract(ProviderContract):
    samples = [Sample(MediaType.ANIME, "frieren", known_id="1", unknown_id="404")]

    @pytest.fixture
    def provider(self) -> MetadataProvider:
        return FakeProvider()
