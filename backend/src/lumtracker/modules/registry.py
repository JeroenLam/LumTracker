"""The module registry: which media types, routers and scheduler jobs belong to which module.

A *module* is a sub-application (Watch, Read, Games). The registry is plain data: modules list
the media types they own **by string** (so a module can name a type, such as ``book``, before the
``MediaType`` member exists), and ``tests/test_modules.py`` asserts that every ``MediaType``
belongs to exactly one module.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from fastapi import APIRouter, HTTPException


class ModuleId(StrEnum):
    """Stable module identifiers; they appear in URLs, preferences and the API."""

    WATCH = "watch"
    READ = "read"
    GAMES = "games"


@dataclass(frozen=True, slots=True)
class Module:
    """One sub-application.

    ``routers`` and ``scheduler_jobs`` are the hook for a module to declare what it adds to the
    app. They are empty today (existing routers and jobs are still mounted by ``main``); a later
    module registers its own here and ``main`` mounts them. ``scheduler_jobs`` holds callables
    that take the scheduler and register their jobs on it.
    """

    id: ModuleId
    label: str
    #: ``MediaType`` values this module owns, as strings. Empty for modules that are not Media.
    media_types: tuple[str, ...] = ()
    routers: tuple[APIRouter, ...] = field(default=(), compare=False)
    scheduler_jobs: tuple[Callable[[Any], None], ...] = field(default=(), compare=False)


#: Registration order is the display order.
MODULES: tuple[Module, ...] = (
    Module(ModuleId.WATCH, "Watch", ("anime", "movie", "series")),
    Module(ModuleId.READ, "Read", ("manga",)),  # `book` joins with the books issues
    Module(ModuleId.GAMES, "Games"),  # not Media: its own tables and routers
)

_BY_ID: dict[str, Module] = {m.id.value: m for m in MODULES}
_BY_MEDIA_TYPE: dict[str, Module] = {t: m for m in MODULES for t in m.media_types}


def get_module(module: ModuleId | str) -> Module:
    """The registered module for an id (the id must be valid, see :func:`parse_module`)."""
    return _BY_ID[str(module)]


def parse_module(value: str) -> ModuleId:
    """Validate a module id from a URL, query or body; unknown ids raise a 422 ``HTTPException``."""
    try:
        return ModuleId(value)
    except ValueError:
        known = ", ".join(m.id.value for m in MODULES)
        raise HTTPException(422, f"unknown module {value!r}; expected one of: {known}") from None


def module_of(media_type: str) -> ModuleId:
    """The module that owns a media type (a ``MediaType`` or its string value)."""
    try:
        return _BY_MEDIA_TYPE[str(media_type)].id
    except KeyError:
        raise ValueError(f"media type {media_type!r} belongs to no module") from None


def media_types_of(module: ModuleId | str) -> tuple[str, ...]:
    """The media types (string values) a module owns, in registry order."""
    return get_module(module).media_types
