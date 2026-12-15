"""Modules (Watch, Read, Games): the registry and ``GET /api/modules``. See docs/modules.md."""

from lumtracker.modules.registry import (
    MODULES,
    Module,
    ModuleId,
    get_module,
    media_types_of,
    module_of,
    parse_module,
)
from lumtracker.modules.scope import (
    MediaScope,
    ModuleScope,
    in_scope,
    module_scope,
    narrow,
    scope_of,
    types_in_scope,
)

__all__ = [
    "MODULES",
    "MediaScope",
    "Module",
    "ModuleId",
    "ModuleScope",
    "get_module",
    "in_scope",
    "media_types_of",
    "module_of",
    "module_scope",
    "narrow",
    "parse_module",
    "scope_of",
    "types_in_scope",
]
