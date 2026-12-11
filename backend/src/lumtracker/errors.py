"""Consistent JSON error envelope and exception handlers."""

from __future__ import annotations

from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from lumtracker.logging import request_id_var


def error_response(
    status_code: int,
    code: str,
    message: str,
    request_id: str | None = None,
    details: object = None,
) -> JSONResponse:
    """Build the standard ``{"error": {...}}`` response."""
    error: dict[str, object] = {
        "code": code,
        "message": message,
        "request_id": request_id or request_id_var.get(),
    }
    if details is not None:
        error["details"] = details
    return JSONResponse({"error": error}, status_code=status_code)


def _code_for(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).name.lower()
    except ValueError:
        return "error"


async def _http_exception(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    response = error_response(exc.status_code, _code_for(exc.status_code), str(exc.detail))
    if exc.headers:
        response.headers.update(exc.headers)
    return response


async def _validation_exception(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    return error_response(
        422,
        "validation_error",
        "Request validation failed",
        details=jsonable_encoder(exc.errors(), custom_encoder={Exception: str}),
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Install handlers for HTTP and validation errors (500s: see RequestIdMiddleware)."""
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(RequestValidationError, _validation_exception)
