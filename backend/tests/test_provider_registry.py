"""Tests for provider settings, the class registry and ProviderRegistry."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

import pytest
from fastapi.testclient import TestClient

from fakes import FakeProvider, KeyedProvider
from lumtracker.config import ProviderConfig, Settings
from lumtracker.main import create_app
from lumtracker.models.enums import MediaType
from lumtracker.providers import (
    MetadataProvider,
    ProviderCapabilities,
    ProviderConfigError,
    ProviderRegistry,
    register_provider,
    registered_provider_classes,
)

CLASSES: dict[str, type[MetadataProvider]] = {"fake": FakeProvider, "keyed": KeyedProvider}


def test_all_enabled_by_default_except_unconfigured_keyed() -> None:
    reg = ProviderRegistry({}, CLASSES)
    assert reg.is_enabled("fake")
    assert not reg.is_enabled("keyed")  # needs an api_key
    status = {s["name"]: s for s in reg.status()}
    assert "api_key" in (status["keyed"]["error"] or "")
    assert status["fake"]["error"] is None


def test_keyed_provider_enabled_with_key_and_options_passed_through() -> None:
    reg = ProviderRegistry({"keyed": ProviderConfig(api_key="s3cret")}, CLASSES)  # type: ignore[call-arg]
    assert reg.is_enabled("keyed")
    assert reg.get("keyed").options["api_key"] == "s3cret"


def test_status_never_exposes_option_values() -> None:
    reg = ProviderRegistry({"keyed": ProviderConfig(api_key="s3cret")}, CLASSES)  # type: ignore[call-arg]
    assert "s3cret" not in repr(reg.status())
    assert "s3cret" not in repr(ProviderConfig(api_key="s3cret"))  # type: ignore[call-arg]


def test_disabled_provider_not_built() -> None:
    reg = ProviderRegistry({"fake": ProviderConfig(enabled=False)}, CLASSES)
    assert not reg.is_enabled("fake")
    assert reg.enabled() == []
    with pytest.raises(ProviderConfigError, match="not enabled"):
        reg.get("fake")


def test_unknown_provider_errors() -> None:
    reg = ProviderRegistry({}, CLASSES)
    with pytest.raises(ProviderConfigError, match="unknown"):
        reg.get("nope")
    with pytest.raises(ProviderConfigError):
        reg.set_enabled("nope", True)
    with pytest.raises(ProviderConfigError):
        reg.set_priority("nope", 1)


def test_unknown_config_is_ignored_with_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    ProviderRegistry({"ghost": ProviderConfig()}, CLASSES)
    assert "unknown provider 'ghost'" in caplog.text


def test_priority_ordering_and_media_type_filter() -> None:
    reg = ProviderRegistry(
        {"fake": ProviderConfig(priority=50), "keyed": ProviderConfig(priority=10, api_key="k")},  # type: ignore[call-arg]
        CLASSES,
    )
    assert reg.names() == ["keyed", "fake"]
    assert [p.name for p in reg.enabled()] == ["keyed", "fake"]
    assert [p.name for p in reg.enabled(MediaType.MOVIE)] == ["keyed"]
    assert [p.name for p in reg.enabled(MediaType.MANGA)] == []
    reg.set_priority("fake", 1)
    assert reg.names() == ["fake", "keyed"]


def test_runtime_toggle() -> None:
    reg = ProviderRegistry({"fake": ProviderConfig(enabled=False)}, CLASSES)
    reg.set_enabled("fake", True)
    assert reg.is_enabled("fake")
    reg.set_enabled("fake", False)
    assert not reg.is_enabled("fake") and reg.enabled() == []


def test_enabling_keyed_provider_without_key_stays_disabled() -> None:
    reg = ProviderRegistry({}, CLASSES)
    reg.set_enabled("keyed", True)
    assert not reg.is_enabled("keyed")


async def test_aclose_closes_instances_once() -> None:
    reg = ProviderRegistry({}, {"fake": FakeProvider})
    fake = reg.get("fake")
    await reg.aclose()
    await reg.aclose()
    assert isinstance(fake, FakeProvider) and fake.closed == 1


def test_custom_factory_is_used() -> None:
    built: list[dict[str, object]] = []

    def factory(cls: type[MetadataProvider], options: object) -> MetadataProvider:
        built.append(dict(options))  # type: ignore[call-overload]
        return cls(options)  # type: ignore[arg-type]

    ProviderRegistry({}, {"fake": FakeProvider}, factory=factory)
    assert built == [{}]


# --- class registry ------------------------------------------------------------------


def test_register_provider_rejects_bad_and_duplicate_names() -> None:
    class Bad(FakeProvider):
        name: ClassVar[str] = "Bad-Name"

    with pytest.raises(ValueError, match="lowercase"):
        register_provider(Bad)

    class Other(FakeProvider):
        name: ClassVar[str] = "dupe_test"
        capabilities: ClassVar[ProviderCapabilities] = FakeProvider.capabilities

    register_provider(Other)
    try:
        assert register_provider(Other) is Other  # idempotent for the same class

        class Clash(Other):
            pass

        with pytest.raises(ValueError, match="already registered"):
            register_provider(Clash)
        assert registered_provider_classes()["dupe_test"] is Other
    finally:
        from lumtracker.providers import registry

        registry._PROVIDER_CLASSES.pop("dupe_test", None)


# --- settings integration ------------------------------------------------------------


def test_provider_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUMTRACKER_PROVIDERS__TMDB__API_KEY", "abc")
    monkeypatch.setenv("LUMTRACKER_PROVIDERS__ANILIST__ENABLED", "false")
    monkeypatch.setenv("LUMTRACKER_PROVIDERS__ANILIST__PRIORITY", "5")
    cfg = Settings().providers
    assert cfg["tmdb"].options == {"api_key": "abc"}
    assert cfg["anilist"].enabled is False and cfg["anilist"].priority == 5


def test_provider_settings_from_toml_and_env_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "d"
    data.mkdir()
    (data / "config.toml").write_text(
        '[providers.tmdb]\napi_key = "from-file"\npriority = 7\n'
        "[providers.anilist]\nenabled = false\n"
    )
    monkeypatch.setenv("LUMTRACKER_DATA_DIR", str(data))
    cfg = Settings().providers
    assert cfg["tmdb"].options["api_key"] == "from-file" and cfg["tmdb"].priority == 7
    assert cfg["anilist"].enabled is False
    monkeypatch.setenv("LUMTRACKER_PROVIDERS__TMDB__API_KEY", "from-env")
    assert Settings().providers["tmdb"].options["api_key"] == "from-env"


# --- API + lifespan ------------------------------------------------------------------


def test_providers_endpoint_lists_registered_providers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from lumtracker.providers import registry

    monkeypatch.setitem(registry._PROVIDER_CLASSES, "fake", FakeProvider)
    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        assert client.get("/api/providers").status_code == 401  # not public
        client.post("/api/auth/setup", json={"username": "admin", "password": "a long password"})
        body = client.get("/api/providers").json()
    fake = next(p for p in body if p["name"] == "fake")
    assert fake["enabled"] is True and fake["media_types"] == ["anime"]
    assert fake["has_units"] is True


def test_providers_closed_on_shutdown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lumtracker.providers import registry

    monkeypatch.setitem(registry._PROVIDER_CLASSES, "fake", FakeProvider)
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app):
        fake = app.state.providers.get("fake")
    assert fake.closed == 1


def test_load_builtin_providers_imports_source_modules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import sys

    from lumtracker.providers import load_builtin_providers, sources

    good = tmp_path / "good_src.py"
    good.write_text("LOADED = True\n")
    bad = tmp_path / "bad_src.py"
    bad.write_text("raise RuntimeError('broken provider')\n")
    monkeypatch.setattr(sources, "__path__", [str(tmp_path)])
    try:
        loaded = load_builtin_providers()
    finally:
        for mod in ("good_src", "bad_src"):
            sys.modules.pop(f"{sources.__name__}.{mod}", None)
    assert loaded == [f"{sources.__name__}.good_src"]
    assert "Could not load provider module" in caplog.text
