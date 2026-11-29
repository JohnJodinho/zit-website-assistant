from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID, uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send
from structlog.contextvars import bind_contextvars, clear_contextvars

from app.config import Settings
from app.obs.logging import get_logger
from app.obs.writer import (
    TelemetryWriter,
    make_error_record,
    make_span_record,
    make_trace_record,
    route_category_for_path,
)


class RequestTraceMiddleware:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        state = scope.setdefault("state", {})
        trace_id = uuid4()
        span_id = uuid4().hex[:16]
        started_at = datetime.now(UTC)
        started_clock = perf_counter()
        state["trace_id"] = trace_id
        bind_contextvars(trace_id=str(trace_id))
        status_code = 499
        response_started = False

        async def send_with_trace(message: Message) -> None:
            nonlocal response_started, status_code
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                headers = [
                    (key, value)
                    for key, value in message.get("headers", [])
                    if key.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", str(trace_id).encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_trace)
        except Exception:
            if not response_started:
                status_code = 500
                state["error_code"] = "internal_error"
            raise
        finally:
            try:
                await self._record_request(
                    scope,
                    state,
                    trace_id,
                    span_id,
                    started_at,
                    int((perf_counter() - started_clock) * 1000),
                    status_code,
                )
            finally:
                clear_contextvars()

    async def _record_request(
        self,
        scope: Scope,
        state: dict[str, object],
        trace_id: UUID,
        span_id: str,
        started_at: datetime,
        elapsed_ms: int,
        status_code: int,
    ) -> None:
        path = scope.get("path", "")
        route = getattr(scope.get("route"), "path", "unmatched")
        category = route_category_for_path(path)
        error_code = state.get("error_code")
        if not isinstance(error_code, str):
            error_code = None
            if status_code == 400 and scope["method"] == "OPTIONS":
                error_code = "cors_rejected"
        writer: TelemetryWriter | None = getattr(scope["app"].state, "telemetry_writer", None)
        if writer is not None:
            trace = make_trace_record(
                trace_id,
                started_at,
                elapsed_ms,
                status_code,
                route,
                route_category=category,
                error_code=error_code,
            )
            session_id = state.get("session_id")
            if session_id is not None:
                trace["session_id"] = session_id
            enqueue_task = asyncio.create_task(
                writer.enqueue(
                    trace,
                    make_span_record(
                        trace_id,
                        span_id,
                        started_at,
                        elapsed_ms,
                        status_code,
                        route,
                        route_category=category,
                        method=scope["method"],
                    ),
                    make_error_record(trace_id, route, error_code) if status_code >= 500 else None,
                )
            )
            try:
                await asyncio.shield(enqueue_task)
            except asyncio.CancelledError:
                await asyncio.shield(enqueue_task)
                raise
        get_logger("api.request", self.settings).info(
            "request_complete",
            method=scope["method"],
            route=route,
            route_category=category,
            status_code=status_code,
            duration_ms=elapsed_ms,
        )
