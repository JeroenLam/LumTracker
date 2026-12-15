"""Module scoping for read APIs: the ``module`` query parameter as a tuple of media types.

Every module-aware endpoint takes ``scope: ModuleScope`` (one shared dependency) and passes it to
its service as ``media_types``. ``None`` means "no module given": nothing is narrowed. A tuple
(possibly empty, as for Games, which owns no media types) restricts to exactly those types.
Use :func:`narrow` to combine it with an endpoint's own ``type`` filter and :func:`in_scope` to
turn it into SQL; an empty tuple becomes ``false()`` (never an ``IN ()``).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated, Any

from fastapi import Depends, Query
from sqlalchemy import ColumnElement, false, true

from lumtracker.models import MediaType
from lumtracker.modules.registry import MODULES, ModuleId, media_types_of, parse_module

#: ``None``: no module (everything); a tuple: only those media types (empty: none).
MediaScope = tuple[MediaType, ...] | None

_KNOWN = {t.value: t for t in MediaType}


def scope_of(module: ModuleId | str | None) -> MediaScope:
    """The media types of a module (registry order), or ``None`` for no module.

    Registry entries that are not ``MediaType`` members yet (a module may name a type before the
    enum member exists) are skipped.
    """
    if module is None:
        return None
    return tuple(_KNOWN[t] for t in media_types_of(module) if t in _KNOWN)


def module_scope(
    module: Annotated[
        str | None,
        Query(
            description=(
                "Only this module's media types (`watch`, `read` or `games`). Combined with "
                "`type`, a type outside the module gives an empty result. Unknown: 422."
            ),
            json_schema_extra={"enum": [m.id.value for m in MODULES]},
        ),
    ] = None,
) -> MediaScope:
    """FastAPI dependency: validate ``?module=`` and resolve it to media types."""
    return None if module is None else scope_of(parse_module(module))


#: Annotation for an endpoint parameter: ``scope: ModuleScope``.
ModuleScope = Annotated[MediaScope, Depends(module_scope)]


def narrow(scope: MediaScope, media_type: MediaType | None) -> MediaScope:
    """Combine a module scope with a single ``type`` filter.

    ``None`` when neither is given, ``(type,)`` when only the type is, the scope when only the
    module is, and ``()`` when the type is outside the module.
    """
    if media_type is None:
        return scope
    if scope is None or media_type in scope:
        return (media_type,)
    return ()


def types_in_scope(capable: Iterable[MediaType], scope: MediaScope) -> list[MediaType]:
    """``capable`` types inside ``scope`` (all of them for no scope), sorted by value."""
    return sorted((t for t in capable if scope is None or t in scope), key=lambda m: m.value)


def in_scope(column: Any, scope: MediaScope) -> ColumnElement[bool]:
    """SQL predicate: ``column`` is one of the scope's types.

    ``true()`` for no scope, ``false()`` for an empty one.
    """
    if scope is None:
        return true()
    return column.in_(scope) if scope else false()
