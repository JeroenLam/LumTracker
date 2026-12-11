"""Run the server: ``python -m lumtracker``."""

from __future__ import annotations

import uvicorn

from lumtracker.config import get_settings


def main() -> None:
    """Start uvicorn using the configured host and port."""
    settings = get_settings()
    uvicorn.run(
        "lumtracker.main:app",
        host=settings.host,
        port=settings.port,
        log_config=None,
        access_log=False,  # LumTracker logs method and path itself; URLs can embed tokens
    )


if __name__ == "__main__":  # pragma: no cover
    main()
