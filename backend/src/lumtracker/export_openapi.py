"""Write the API's OpenAPI document to a file (the frontend generates its client from it).

``python -m lumtracker.export_openapi ../frontend/openapi.json`` (``make openapi``).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from lumtracker.config import Settings
from lumtracker.main import create_app


def build_document() -> dict[str, Any]:
    """The OpenAPI document for a default configuration."""
    document: dict[str, Any] = create_app(Settings()).openapi()
    return document


def render(document: dict[str, Any]) -> str:
    """Stable text form: sorted keys and a trailing newline keep diffs small."""
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m lumtracker.export_openapi <output.json>", file=sys.stderr)
        return 2
    Path(args[0]).write_text(render(build_document()), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
