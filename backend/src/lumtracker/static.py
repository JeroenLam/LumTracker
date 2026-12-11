"""Serving the built frontend with SPA fallback."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response
from starlette.exceptions import HTTPException

from lumtracker.auth.deps import public


def mount_static(app: FastAPI, static_dir: Path) -> bool:
    """Serve ``static_dir`` at ``/`` if it has an index.html; return whether mounted."""
    index = static_dir / "index.html"
    if not index.is_file():
        return False
    root = static_dir.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    @public  # the app shell must load so the login screen can render
    async def spa(path: str) -> Response:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (root / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(index)

    return True
