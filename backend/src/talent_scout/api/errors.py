"""Uniform HTTP error schema and FastAPI exception handlers."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class ErrorDetail(BaseModel):
    code: str
    message: str
    retryable: bool = False
    request_id: str = ""


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


class APIError(Exception):
    """Domain HTTP exception rendered in the uniform ErrorEnvelope."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable


def _request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", ""))


def register_exception_handlers(app: FastAPI) -> None:
    """Attach uniform JSON error handlers to the FastAPI app."""

    @app.exception_handler(APIError)
    async def _handle_api_error(request: Request, exc: APIError) -> JSONResponse:
        body = ErrorEnvelope(
            error=ErrorDetail(
                code=exc.code,
                message=exc.message,
                retryable=exc.retryable,
                request_id=_request_id(request),
            )
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(HTTPException)
    async def _handle_http_exc(request: Request, exc: HTTPException) -> JSONResponse:
        body = ErrorEnvelope(
            error=ErrorDetail(
                code=f"http_{exc.status_code}",
                message=str(exc.detail),
                retryable=exc.status_code >= 500,
                request_id=_request_id(request),
            )
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(RequestValidationError)
    async def _handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(x) for x in first.get("loc", []))
        msg = first.get("msg", "Invalid request payload")
        detail = f"{loc}: {msg}" if loc else str(msg)
        body = ErrorEnvelope(
            error=ErrorDetail(
                code="validation_error",
                message=detail,
                retryable=False,
                request_id=_request_id(request),
            )
        )
        return JSONResponse(status_code=422, content=body.model_dump())

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        _ = exc
        body = ErrorEnvelope(
            error=ErrorDetail(
                code="internal_error",
                message="An unexpected internal error occurred.",
                retryable=True,
                request_id=_request_id(request),
            )
        )
        return JSONResponse(status_code=500, content=body.model_dump())


def json_error(status_code: int, code: str, message: str, *, request_id: str = "") -> JSONResponse:
    """Helper for middleware-level error responses."""
    payload: dict[str, Any] = ErrorEnvelope(
        error=ErrorDetail(code=code, message=message, retryable=False, request_id=request_id)
    ).model_dump()
    return JSONResponse(status_code=status_code, content=payload)
