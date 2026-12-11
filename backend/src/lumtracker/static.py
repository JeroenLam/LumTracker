"""Serving the built frontend with SPA fallback."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response
from starlette.exceptions import HTTPException

from lumtracker.auth.deps import public

_NO_CACHE = "no-cache"
_IMMUTABLE = "public, max-age=31536000, immutable"


def _file_response(path: Path, root: Path) -> FileResponse:
    """Serve a built file with the cache/content headers the PWA needs.

    - ``/sw.js``: never cached long (browsers re-check it for updates), allowed to control ``/``.
    - ``/manifest.webmanifest``: the manifest media type, revalidated.
    - ``/assets/*``: content-hashed by the build, so cached for a year.
    - everything else (``index.html``, icons): revalidated on each use.
    """
    rel = path.resolve().relative_to(root).as_posix()
    if rel == "sw.js":
        return FileResponse(
            path,
            media_type="text/javascript",
            headers={"Cache-Control": _NO_CACHE, "Service-Worker-Allowed": "/"},
        )
    if rel == "manifest.webmanifest":
        return FileResponse(
            path, media_type="application/manifest+json", headers={"Cache-Control": _NO_CACHE}
        )
    if rel.startswith("assets/"):
        return FileResponse(path, headers={"Cache-Control": _IMMUTABLE})
    return FileResponse(path, headers={"Cache-Control": _NO_CACHE})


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
            return _file_response(candidate, root)
        return _file_response(index, root)

    return True
