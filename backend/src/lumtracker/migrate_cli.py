"""Developer helper: ``python -m lumtracker.migrate_cli "message"`` autogenerates a migration."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from lumtracker.db import create_revision


def main(argv: list[str]) -> int:
    """Create a revision named after ``argv[0]``; print its path."""
    if len(argv) != 1 or not argv[0].strip():
        print('usage: python -m lumtracker.migrate_cli "describe the change"', file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        print(create_revision(argv[0], Path(tmp) / "scratch.db"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
