from collections.abc import Mapping
from uuid import UUID

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.obs.logging import get_logger


def _request_id(request: Request) -> str:
    return str(getattr(request.state, "trace_id", UUID(int=0)))


def error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    request_id = _request_id(request)
    response_headers = dict(headers or {})
    response_headers["X-Request-ID"] = request_id
    return JSONResponse(
        status_code=status_code,
        headers=response_headers,
        content={"error": {"code": code, "message": message, "trace_id": request_id}},
    )


async def handle_http_error(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):
        return error_response(request, 500, "internal_error", "An unexpected error occurred")
    detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
    code = detail if detail.replace("_", "").isalnum() else _http_error_code(exc.status_code)
    request.state.error_code = code
    return error_response(request, exc.status_code, code, detail, headers=exc.headers)


async def handle_validation_error(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    request.state.error_code = "validation_error"
    return error_response(request, 422, "validation_error", "Request validation failed")


async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    request.state.error_code = "internal_error"
    get_logger("api.errors").error(
        "unhandled_request_error",
        trace_id=_request_id(request),
        error_type=type(exc).__name__,
    )
    return error_response(request, 500, "internal_error", "An unexpected error occurred")


def _http_error_code(status_code: int) -> str:
    return {
        400: "bad_request",
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        409: "conflict",
        413: "payload_too_large",
        429: "rate_limited",
        503: "service_unavailable",
    }.get(status_code, "request_error")
