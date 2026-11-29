from __future__ import annotations

import hashlib
import hmac
from collections.abc import AsyncGenerator
from typing import Any

from app.config import Settings
from app.db.session import get_db_session
from app.main import create_app
from app.obs.writer import route_category_for_path
from fastapi.testclient import TestClient
from pydantic import SecretStr


def test_request_route_categories_cover_public_admin_and_other_paths() -> None:
    assert route_category_for_path("/api/v1/chat/stream") == "chat"
    assert route_category_for_path("/api/v1/sessions") == "session"
    assert route_category_for_path("/api/v1/config") == "config"
    assert route_category_for_path("/api/v1/feedback") == "feedback"
    assert route_category_for_path("/api/v1/client-events") == "client_event"
    assert route_category_for_path("/api/v1/health") == "health"
    assert route_category_for_path("/admin/v1/traces") == "admin"
    assert route_category_for_path("/unmapped") == "other"


class TraceCollector:
    def __init__(self) -> None:
        self.traces: list[dict[str, Any]] = []
        self.spans: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []

    async def enqueue(
        self,
        trace: dict[str, Any],
        span: dict[str, Any],
        error: dict[str, Any] | None = None,
    ) -> bool:
        self.traces.append(trace)
        self.spans.append(span)
        if error is not None:
            self.errors.append(error)
        return True


def test_every_early_failure_is_traced_with_route_category_and_error_code() -> None:
    app = create_app(
        Settings(
            _env_file=None,
            rollout_percent=100,
            session_pepper=SecretStr("test-session-pepper"),
            turnstile_enabled=True,
            turnstile_secret=SecretStr("test-turnstile-secret"),
        )
    )
    collector = TraceCollector()
    app.state.telemetry_writer = collector

    async def session_override() -> AsyncGenerator[None, None]:
        yield None

    app.dependency_overrides[get_db_session] = session_override

    async def fail() -> None:
        raise RuntimeError("private request value must not be logged")

    app.add_api_route("/test-error", fail)

    client_ip = "203.0.113.8"
    ip_hash = hmac.new(
        b"test-session-pepper",
        client_ip.encode(),
        hashlib.sha256,
    ).hexdigest()

    with TestClient(
        app,
        raise_server_exceptions=False,
        client=(client_ip, 8080),
    ) as client:
        normal = client.get("/api/v1/config")
        unauthorized = client.post("/api/v1/chat/stream", json={"message": "hello"})
        forbidden = client.post("/api/v1/sessions", json={})
        invalid = client.post("/api/v1/chat/stream", json={"message": ""})
        cors_rejected = client.options(
            "/api/v1/config",
            headers={
                "Origin": "https://not-allowed.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        not_found = client.get("/missing-route")
        failed = client.get("/test-error")

    chat_traces = [row for row in collector.traces if row["kind"] == "chat"]
    session_traces = [row for row in collector.traces if row["kind"] == "session"]
    failed_trace = next(row for row in collector.traces if row["route"] == "/test-error")

    assert normal.status_code == 200
    assert unauthorized.status_code == 401
    assert forbidden.status_code == 403
    assert invalid.status_code == 422
    assert cors_rejected.status_code == 400
    assert not_found.status_code == 404
    assert failed.status_code == 500
    assert any(row["error_code"] == "session_required" for row in chat_traces)
    assert any(row["error_code"] == "validation_error" for row in chat_traces)
    assert session_traces[0]["error_code"] == "turnstile_verification_failed"
    assert any(row["kind"] == "config" for row in collector.traces)
    assert any(
        row["kind"] == "config" and row["error_code"] == "cors_rejected" for row in collector.traces
    )
    assert any(
        row["error_code"] == "not_found" and row["status"] == "error" for row in collector.traces
    )
    assert any(
        row["attrs"]["http.status_code"] == 400 and row["attrs"]["route_category"] == "config"
        for row in collector.spans
    )
    assert failed_trace["error_code"] == "internal_error"
    assert all("private request value" not in str(row) for row in collector.errors)
    assert all("client" not in row["kind"] for row in collector.traces)
    persisted_request_data = str(collector.traces + collector.spans + collector.errors)
    assert client_ip not in persisted_request_data
    assert ip_hash not in persisted_request_data
