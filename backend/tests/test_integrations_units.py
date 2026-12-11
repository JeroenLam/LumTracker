"""Conflict resolution, encryption, redaction, schema handling and the registry."""

from __future__ import annotations

import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from lumtracker.config import Settings
from lumtracker.integrations import (
    Capabilities,
    ConfigInvalid,
    ConflictPolicy,
    CredentialError,
    Integration,
    IntegrationConfig,
    ItemState,
    Redactor,
    SecretBox,
    SyncResult,
    Winner,
    differs,
    load_secret_box,
    register_integration,
    registered_integration_classes,
    resolve_conflict,
)
from lumtracker.integrations.crypto import load_or_create_key_file
from lumtracker.integrations.registry import check_integration_class, load_builtin_integrations
from lumtracker.integrations.schema import (
    decode_config,
    describe_fields,
    encode_config,
    merge_config,
    public_values,
    rotate_stored,
    validate_config,
)
from lumtracker.integrations.service import (
    hash_webhook_secret,
    new_webhook_secret,
    webhook_secret_matches,
)
from lumtracker.integrations.testing import ExampleConfig, ExampleIntegration
from lumtracker.models import LibraryStatus

T0 = datetime(2026, 1, 1, tzinfo=UTC)
T1 = T0 + timedelta(days=1)
CUR, DONE = LibraryStatus.CURRENT, LibraryStatus.COMPLETED
P = ConflictPolicy


def st(
    status: LibraryStatus | None = CUR,
    progress: int | None = 3,
    score: int | None = 50,
    at: datetime | None = None,
) -> ItemState:
    return ItemState(status, progress, score, at)


# -- conflict resolution -------------------------------------------------------------------


@pytest.mark.parametrize("policy", list(P))
def test_one_sided_items_never_conflict(policy: ConflictPolicy) -> None:
    only_local = resolve_conflict(st(), None, policy)
    only_remote = resolve_conflict(None, st(), policy)
    assert (only_local.winner, only_local.conflict) == (Winner.LOCAL, False)
    assert (only_remote.winner, only_remote.conflict) == (Winner.REMOTE, False)
    assert resolve_conflict(None, None, policy) == resolve_conflict(None, None, P.REMOTE_WINS)
    assert resolve_conflict(None, None, policy).winner is Winner.NONE


@pytest.mark.parametrize("policy", list(P))
def test_agreement_is_not_a_conflict_even_with_different_timestamps(policy: ConflictPolicy) -> None:
    r = resolve_conflict(st(at=T0), st(at=T1), policy)
    assert (r.winner, r.conflict) == (Winner.NONE, False)


def test_untracked_fields_do_not_count_as_differences() -> None:
    assert not differs(st(score=None), st(score=90))
    assert not differs(st(progress=None), st(progress=9))
    assert differs(st(score=10), st(score=90))
    assert differs(st(status=DONE), st(status=CUR))


@pytest.mark.parametrize(
    ("policy", "local_at", "remote_at", "expected"),
    [
        (P.LUMTRACKER_WINS, T1, T0, Winner.LOCAL),
        (P.LUMTRACKER_WINS, T0, T1, Winner.LOCAL),
        (P.LUMTRACKER_WINS, None, None, Winner.LOCAL),
        (P.REMOTE_WINS, T1, T0, Winner.REMOTE),
        (P.REMOTE_WINS, T0, T1, Winner.REMOTE),
        (P.REMOTE_WINS, None, None, Winner.REMOTE),
        (P.NEWEST_WINS, T1, T0, Winner.LOCAL),
        (P.NEWEST_WINS, T0, T1, Winner.REMOTE),
        (P.NEWEST_WINS, T0, T0, Winner.LOCAL),  # tie: LumTracker
        (P.NEWEST_WINS, None, None, Winner.LOCAL),
        (P.NEWEST_WINS, None, T0, Winner.REMOTE),  # a timestamp beats none
        (P.NEWEST_WINS, T0, None, Winner.LOCAL),
    ],
)
def test_conflict_matrix(
    policy: ConflictPolicy, local_at: datetime | None, remote_at: datetime | None, expected: Winner
) -> None:
    local = st(DONE, 12, 90, local_at)
    remote = st(CUR, 5, 40, remote_at)
    r = resolve_conflict(local, remote, policy)
    assert r.winner is expected and r.conflict is True
    assert r.state == (remote if expected is Winner.REMOTE else local)


# -- encryption ----------------------------------------------------------------------------


def test_encrypt_roundtrip_and_no_plaintext() -> None:
    box = SecretBox("a" * 32)
    token = box.encrypt("hunter2-secret")
    assert "hunter2" not in token and SecretBox.is_token(token)
    assert box.decrypt(token) == "hunter2-secret"
    assert box.encrypt("x") != box.encrypt("x")  # random IV


def test_wrong_key_fails_safely_without_leaking() -> None:
    token = SecretBox("a" * 32).encrypt("hunter2-secret")
    other = SecretBox("b" * 32)
    with pytest.raises(CredentialError) as exc:
        other.decrypt(token)
    assert "hunter2" not in str(exc.value) and "b" * 32 not in str(exc.value)
    with pytest.raises(CredentialError):
        other.decrypt("not-a-token")
    with pytest.raises(CredentialError):
        other.rotate("not-a-token")
    with pytest.raises(CredentialError):
        other.rotate(token)


def test_short_key_is_rejected() -> None:
    with pytest.raises(CredentialError):
        SecretBox("short")


def test_key_rotation_with_previous_keys() -> None:
    old = SecretBox("o" * 32)
    token = old.encrypt("s3cret-value")
    new = SecretBox("n" * 32, previous=["o" * 32])
    assert new.decrypt(token) == "s3cret-value"
    rotated = new.rotate(token)
    assert rotated != token
    assert SecretBox("n" * 32).decrypt(rotated) == "s3cret-value"  # old key no longer needed
    assert new.rotate(rotated) == rotated  # already current: untouched


def test_key_file_is_created_private_and_reused(tmp_path: Path) -> None:
    path = tmp_path / "secret.key"
    key = load_or_create_key_file(path)
    assert len(key) >= 32
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert load_or_create_key_file(path) == key


def test_key_file_with_loose_permissions_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "secret.key"
    path.write_text("x" * 40)
    os.chmod(path, 0o644)
    assert load_or_create_key_file(path) == "x" * 40
    assert "accessible to other users" in caplog.text


def test_load_secret_box_prefers_setting_over_file(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "d", secret_key=SecretStr("k" * 32))
    box = load_secret_box(settings)
    assert not (tmp_path / "d" / "secret.key").exists()
    assert SecretBox("k" * 32).decrypt(box.encrypt("v")) == "v"
    generated = load_secret_box(Settings(data_dir=tmp_path / "e"))
    assert (tmp_path / "e" / "secret.key").exists()
    assert generated.decrypt(generated.encrypt("v")) == "v"


# -- redaction -----------------------------------------------------------------------------


def test_redactor_removes_secrets_in_all_forms() -> None:
    redact = Redactor(["sup3r secret/key", "ab", "tokentoken"])
    text = "bad key sup3r secret/key; url ?k=sup3r%20secret%2Fkey and tokentoken, ab"
    out = redact(text)
    assert "sup3r" not in out and "tokentoken" not in out and "%2F" not in out
    assert out.endswith(", ab")  # too short to redact
    assert Redactor()("nothing") == "nothing"


# -- webhook secret ------------------------------------------------------------------------


def test_webhook_secret_matching() -> None:
    secret = new_webhook_secret()
    stored = hash_webhook_secret(secret)
    assert len(secret) >= 40
    assert webhook_secret_matches(secret, stored)
    assert not webhook_secret_matches(secret + "x", stored)
    assert not webhook_secret_matches("", stored)
    assert not webhook_secret_matches(None, stored)
    # No secret configured: nothing matches, not even empty or the hash of empty
    for candidate in (None, "", secret, hash_webhook_secret("")):
        assert not webhook_secret_matches(candidate, None)
    assert not webhook_secret_matches("", hash_webhook_secret(""))


# -- config schema -------------------------------------------------------------------------

BOX = SecretBox("t" * 32)


def good(**over: Any) -> dict[str, Any]:
    return {"base_url": "http://x", "api_key": "k-correct-123", **over}


def test_secret_fields_detected_by_type() -> None:
    assert ExampleConfig.secret_fields() == {"api_key", "token"}


def test_validate_does_not_echo_input() -> None:
    with pytest.raises(ConfigInvalid) as exc:
        validate_config(ExampleConfig, good(api_key=["leak-me-please"], batch_size="zz", extra=1))
    text = str(exc.value) + repr(exc.value.errors)
    assert "leak-me-please" not in text and "zz" not in text
    assert {e["field"] for e in exc.value.errors} >= {"api_key", "batch_size", "extra"}


def test_encode_stores_ciphertext_only_and_decodes_back() -> None:
    cfg = validate_config(ExampleConfig, good(token="tok-12345"))
    stored = encode_config(ExampleConfig, cfg, BOX)
    assert "k-correct-123" not in repr(stored) and "tok-12345" not in repr(stored)
    assert SecretBox.is_token(stored["api_key"]) and stored["batch_size"] == 50
    back = decode_config(ExampleConfig, stored, BOX)
    assert isinstance(back, ExampleConfig)
    assert back.api_key.get_secret_value() == "k-correct-123"
    assert "k-correct-123" not in repr(back)
    with pytest.raises(CredentialError):
        decode_config(ExampleConfig, stored, SecretBox("z" * 32))
    broken = {**stored, "batch_size": "many"}
    with pytest.raises(CredentialError):
        decode_config(ExampleConfig, broken, BOX)


def test_public_values_hide_secrets() -> None:
    stored = encode_config(ExampleConfig, validate_config(ExampleConfig, good()), BOX)
    values, flags = public_values(ExampleConfig, stored)
    assert "api_key" not in values and values["base_url"] == "http://x"
    assert flags == {"api_key": True, "token": False}


def test_merge_keeps_blank_secrets_replaces_and_clears() -> None:
    stored = encode_config(
        ExampleConfig, validate_config(ExampleConfig, good(token="t-one-111")), BOX
    )

    kept = merge_config(ExampleConfig, stored, {"api_key": "", "library": "x"}, BOX)
    assert isinstance(kept, ExampleConfig)
    assert kept.api_key.get_secret_value() == "k-correct-123" and kept.library == "x"
    assert kept.token is not None and kept.token.get_secret_value() == "t-one-111"

    replaced = merge_config(ExampleConfig, stored, {"api_key": "new-key-999"}, BOX)
    assert isinstance(replaced, ExampleConfig)
    assert replaced.api_key.get_secret_value() == "new-key-999"

    cleared = merge_config(ExampleConfig, stored, {"token": None}, BOX)
    assert isinstance(cleared, ExampleConfig) and cleared.token is None

    # old credentials unreadable (key lost) but being replaced: still works
    lost = SecretBox("q" * 32)
    ok = merge_config(ExampleConfig, stored, {"api_key": "new-key-999", "token": None}, lost)
    assert isinstance(ok, ExampleConfig)
    with pytest.raises(CredentialError):
        merge_config(ExampleConfig, stored, {"library": "y"}, lost)
    with pytest.raises(ConfigInvalid):
        merge_config(ExampleConfig, stored, {"nope": 1}, BOX)


def test_rotate_stored() -> None:
    old = SecretBox("o" * 32)
    stored = encode_config(ExampleConfig, validate_config(ExampleConfig, good()), old)
    new = SecretBox("n" * 32, previous=["o" * 32])
    rotated = rotate_stored(ExampleConfig, stored, new)
    assert rotated["api_key"] != stored["api_key"] and rotated["base_url"] == "http://x"
    decode_config(ExampleConfig, rotated, SecretBox("n" * 32))


def test_describe_fields() -> None:

    fields = {f.name: f for f in describe_fields(ExampleConfig)}
    assert (
        fields["api_key"].secret
        and fields["api_key"].required
        and fields["api_key"].default is None
    )
    assert fields["token"].secret and not fields["token"].required
    assert fields["batch_size"].type == "integer" and fields["batch_size"].default == 50
    assert (fields["batch_size"].minimum, fields["batch_size"].maximum) == (1, 500)
    assert fields["verbose"].type == "boolean"
    assert fields["base_url"].label == "Server URL" and fields["base_url"].description
    assert fields["library"].default == "default" and not fields["library"].required
    assert [f.name for f in describe_fields(ExampleConfig)][0] == "base_url"


class ChoiceConfig(IntegrationConfig):
    mode: Literal["a", "b"] = "a"
    ratio: float | None = None
    key: SecretStr | None = None


def test_describe_choices_and_optional_numbers() -> None:
    fields = {f.name: f for f in describe_fields(ChoiceConfig)}
    assert fields["mode"].type == "select" and fields["mode"].choices == ["a", "b"]
    assert fields["ratio"].type == "number"
    assert fields["key"].format is None and fields["key"].secret


# -- registry ------------------------------------------------------------------------------


def make_cls(**over: Any) -> type[Integration[Any]]:
    attrs: dict[str, Any] = {
        "id": "thing",
        "name": "Thing",
        "description": "d",
        "config_model": ExampleConfig,
        "capabilities": Capabilities(supports_in=True),
        "test_connection": ExampleIntegration.test_connection,
        "sync_in": ExampleIntegration.sync_in,
    }
    attrs.update(over)
    return type("Thing", (Integration,), attrs)


def test_registration_checks() -> None:
    check_integration_class(make_cls())
    bad: list[dict[str, Any]] = [
        {"id": "Bad"},
        {"id": ""},
        {"id": "a-b"},
        {"name": ""},
        {"description": ""},
        {"config_model": dict},
        {"capabilities": Capabilities()},
        {"capabilities": Capabilities(supports_in=True, supports_out=True)},  # no sync_out
        {"capabilities": Capabilities(supports_out=True)},  # sync_in implemented, undeclared
    ]
    for over in bad:
        with pytest.raises(ValueError):
            check_integration_class(make_cls(**over))


def test_register_is_idempotent_but_rejects_duplicates() -> None:
    cls = make_cls(id="zz_registry_test")
    assert register_integration(cls) is cls
    assert register_integration(cls) is cls
    assert registered_integration_classes()["zz_registry_test"] is cls
    with pytest.raises(ValueError, match="already registered"):
        register_integration(make_cls(id="zz_registry_test"))
    from lumtracker.integrations import registry

    del registry._CLASSES["zz_registry_test"]


def test_production_registry_has_no_example_connector() -> None:
    load_builtin_integrations()
    assert "example" not in registered_integration_classes()


def test_loader_skips_broken_modules(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import lumtracker.integrations.connectors as pkg

    (tmp_path / "good_mod.py").write_text("X = 1\n")
    (tmp_path / "bad_mod.py").write_text("raise RuntimeError('nope')\n")
    monkeypatch.setattr(pkg, "__path__", [str(tmp_path)])
    monkeypatch.setattr(pkg, "__name__", "lumtracker_fake_connectors")
    monkeypatch.syspath_prepend(str(tmp_path.parent))
    # Modules are resolved by name; point the package name at the temp directory instead.
    import sys
    import types

    fake = types.ModuleType("lumtracker_fake_connectors")
    fake.__path__ = [str(tmp_path)]
    monkeypatch.setitem(sys.modules, "lumtracker_fake_connectors", fake)
    monkeypatch.setattr("lumtracker.integrations.connectors", fake, raising=False)
    loaded = load_builtin_integrations()
    assert loaded == ["lumtracker_fake_connectors.good_mod"]
    assert "Could not load integration module" in caplog.text


# -- results -------------------------------------------------------------------------------


def test_sync_result_guard_and_merge() -> None:
    from lumtracker.integrations import IntegrationError

    r = SyncResult(created=1)
    with r.guard("a"):
        raise IntegrationError("expected")
    with r.guard("b"):
        raise KeyError("x")
    with r.guard("c"):
        r.updated += 1
    assert r.failed == 2 and [e.item for e in r.errors] == ["a", "b"]
    assert r.errors[0].message == "expected" and r.errors[1].message.startswith("KeyError")
    other = SyncResult(skipped=2, conflicts=1)
    other.add_error("d", "m")
    r.merge(other)
    assert (r.created, r.updated, r.skipped, r.conflicts, r.failed) == (1, 1, 2, 1, 3)
    assert "3 failed" in r.summary


async def test_base_defaults_and_session_rollback(tmp_path: Path) -> None:
    from integration_contract import make_context, make_session_factory
    from lumtracker.integrations import ConnectionStatus, NotSupported
    from lumtracker.models import User

    class Minimal(Integration[ExampleConfig]):
        id = "minimal"
        name = "Minimal"
        description = "d"
        config_model = ExampleConfig
        capabilities = Capabilities(supports_in=True)

        async def test_connection(self) -> ConnectionStatus:
            return ConnectionStatus(True, "ok")

    db, factory, uid = await make_session_factory(tmp_path / "m.db")
    ctx = make_context(factory, uid)
    m = Minimal(ExampleConfig(base_url="u", api_key="kkkk"))  # type: ignore[arg-type]
    assert "hidden" in repr(m)
    for call in (m.sync_in(ctx), m.sync_out(ctx), m.handle_webhook(ctx, {}, {})):
        with pytest.raises(NotSupported):
            await call
    await m.aclose()
    assert ctx.now().tzinfo is not None
    with pytest.raises(RuntimeError):
        async with ctx.session() as s:
            s.add(User(username="ghost"))
            await s.flush()
            raise RuntimeError("fail")
    async with ctx.session() as s:
        assert await s.scalar(select(User).where(User.username == "ghost")) is None
    await db.dispose()
