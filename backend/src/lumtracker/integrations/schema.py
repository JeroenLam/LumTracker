"""Typed configuration schemas for connectors, secret handling and form descriptions.

A connector declares its settings as a pydantic model deriving from :class:`IntegrationConfig`.
**Any field typed** ``SecretStr`` **(or** ``SecretStr | None``) **is a secret**: it is encrypted
at rest, never returned by the API, and redacted from logs and error messages.
"""

from __future__ import annotations

import types
from collections.abc import Mapping
from typing import Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

from lumtracker.integrations.crypto import SecretBox
from lumtracker.integrations.errors import ConfigInvalid, CredentialError


def _involves(annotation: Any, target: type) -> bool:
    if annotation is target:
        return True
    origin = get_origin(annotation)
    if origin is Union or origin is types.UnionType:
        return any(_involves(a, target) for a in get_args(annotation))
    return False


class IntegrationConfig(BaseModel):
    """Base class of connector settings. Unknown keys are rejected, text is stripped."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @classmethod
    def secret_fields(cls) -> frozenset[str]:
        """Names of the fields holding secrets (typed ``SecretStr``)."""
        return frozenset(
            name for name, f in cls.model_fields.items() if _involves(f.annotation, SecretStr)
        )

    def secret_values(self) -> list[str]:
        """Plaintext of every secret that is set (for redaction)."""
        out = []
        for name in self.secret_fields():
            value = getattr(self, name)
            if isinstance(value, SecretStr) and value.get_secret_value():
                out.append(value.get_secret_value())
        return out


def validate_config(model: type[IntegrationConfig], values: Mapping[str, Any]) -> IntegrationConfig:
    """Validate ``values``; failures become :class:`ConfigInvalid` without echoing any input."""
    try:
        return model.model_validate(dict(values))
    except ValidationError as exc:
        errors = [
            {
                "field": ".".join(str(p) for p in e["loc"]) or "config",
                "message": str(e["msg"]),
            }
            for e in exc.errors(include_input=False, include_url=False, include_context=False)
        ]
        raise ConfigInvalid(errors) from None


# -- storage format ----------------------------------------------------------------------


def encode_config(
    model: type[IntegrationConfig], config: IntegrationConfig, box: SecretBox
) -> dict[str, Any]:
    """The JSON stored in the database: plain values, secrets as encrypted tokens."""
    secret_names = model.secret_fields()
    stored: dict[str, Any] = {}
    for name in model.model_fields:
        value = getattr(config, name)
        if name in secret_names:
            if isinstance(value, SecretStr) and value.get_secret_value():
                stored[name] = box.encrypt(value.get_secret_value())
        else:
            stored[name] = config.model_dump(mode="json", include={name})[name]
    return stored


def decrypt_stored(
    model: type[IntegrationConfig], stored: Mapping[str, Any], box: SecretBox
) -> dict[str, Any]:
    """Stored JSON with the secrets decrypted (raises :class:`CredentialError`)."""
    secret_names = model.secret_fields()
    return {k: (box.decrypt(v) if k in secret_names and v else v) for k, v in stored.items()}


def decode_config(
    model: type[IntegrationConfig], stored: Mapping[str, Any], box: SecretBox
) -> IntegrationConfig:
    """Rebuild the validated config from stored JSON."""
    try:
        return validate_config(model, decrypt_stored(model, stored, box))
    except ConfigInvalid as exc:
        raise CredentialError(f"stored configuration is no longer valid ({exc})") from None


def merge_config(
    model: type[IntegrationConfig],
    stored: Mapping[str, Any],
    incoming: Mapping[str, Any],
    box: SecretBox,
) -> IntegrationConfig:
    """Apply a partial update to stored settings and validate the result.

    A key left out keeps its value. For a **secret** field, an empty string also keeps the
    stored value ("leave blank to keep"), and ``null`` clears it. Non-secret fields are
    replaced by whatever is sent.
    """
    secret_names = model.secret_fields()
    merged: dict[str, Any] = {}
    for key, value in stored.items():
        if key not in secret_names:
            merged[key] = value
        elif key in incoming and incoming[key] != "":
            continue  # replaced or cleared below; the old value is not needed (or decrypted)
        else:
            merged[key] = box.decrypt(value) if value else value
    for key, value in incoming.items():
        if key in secret_names and value in ("", None):
            continue  # blank keeps the stored value, null clears it (handled above)
        merged[key] = value
    return validate_config(model, merged)


def public_values(
    model: type[IntegrationConfig], stored: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, bool]]:
    """What the API may show: non-secret values, and which secrets are set (never their value)."""
    secret_names = model.secret_fields()
    values = {k: v for k, v in stored.items() if k not in secret_names}
    flags = {name: bool(stored.get(name)) for name in sorted(secret_names)}
    return values, flags


def rotate_stored(
    model: type[IntegrationConfig], stored: Mapping[str, Any], box: SecretBox
) -> dict[str, Any]:
    """Re-encrypt every stored secret under the primary key."""
    secret_names = model.secret_fields()
    return {k: (box.rotate(v) if k in secret_names and v else v) for k, v in stored.items()}


# -- form description -------------------------------------------------------------------

FieldType = Literal["string", "integer", "number", "boolean", "select"]


class ConfigField(BaseModel):
    """One input of the settings form, derived from the config model."""

    name: str
    label: str
    description: str | None = None
    type: FieldType
    #: ``url`` for URL-ish text; the UI may pick a better input.
    format: str | None = None
    required: bool
    secret: bool
    default: Any = None
    choices: list[str] | None = None
    minimum: float | None = None
    maximum: float | None = None


def _resolve(prop: Mapping[str, Any]) -> Mapping[str, Any]:
    """Unwrap ``Optional[...]`` (an ``anyOf`` with ``null``) to the concrete property."""
    for option in prop.get("anyOf", ()):
        if option.get("type") != "null":
            return {**option, **{k: v for k, v in prop.items() if k != "anyOf"}}
    return prop


def describe_fields(model: type[IntegrationConfig]) -> list[ConfigField]:
    """Describe ``model``'s fields for a generated form (declaration order)."""
    schema = model.model_json_schema()
    defs = schema.get("$defs", {})
    secret_names = model.secret_fields()
    fields: list[ConfigField] = []
    for name, info in model.model_fields.items():
        prop = _resolve(schema["properties"][name])
        if "$ref" in prop:
            prop = {**defs.get(prop["$ref"].rsplit("/", 1)[-1], {}), **prop}
        choices = [str(c) for c in prop["enum"]] if "enum" in prop else None
        kind = prop.get("type")
        field_type: FieldType
        if choices:
            field_type = "select"
        elif kind in ("integer", "number", "boolean"):
            field_type = kind
        else:
            field_type = "string"
        secret = name in secret_names
        default = None if info.is_required() or secret else prop.get("default")
        fmt = prop.get("format")
        fields.append(
            ConfigField(
                name=name,
                label=info.title or name.replace("_", " ").capitalize(),
                description=info.description,
                type=field_type,
                format=None if secret else (str(fmt) if fmt else None),
                required=info.is_required(),
                secret=secret,
                default=default,
                choices=choices,
                minimum=prop.get("minimum"),
                maximum=prop.get("maximum"),
            )
        )
    return fields
