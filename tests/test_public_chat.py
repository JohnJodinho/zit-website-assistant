from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest
from app.api.public.chat import ChatRequest, chat_stream
from app.chat.session_store import CreatedSession
from app.chat.turnstile import TurnstileUnavailable
from app.config import Settings
from app.db.models import Trace, TurnRecord
from app.db.session import get_db_session
from app.main import create_app
from fastapi import Request
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession


class FakeTurnRecordSession:
    def __init__(self, records: list[TurnRecord]) -> None:
        self.records = records

    def add(self, record: TurnRecord) -> None:
        self.records.append(record)

    async def commit(self) -> None:
        return None


class FakeTurnRecordSessionContext:
    def __init__(self, session: FakeTurnRecordSession) -> None:
        self.session = session

    async def __aenter__(self) -> FakeTurnRecordSession:
        return self.session

    async def __aexit__(self, *_: object) -> None:
        return None


class FakeTurnRecordSessionFactory:
    def __init__(self) -> None:
        self.records: list[TurnRecord] = []

    def __call__(self) -> FakeTurnRecordSessionContext:
        return FakeTurnRecordSessionContext(FakeTurnRecordSession(self.records))


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app(
        Settings(
            _env_file=None,
            rollout_percent=100,
            session_pepper=SecretStr("local-test-pepper"),
        )
    )

    async def session_override() -> AsyncGenerator[None, None]:
        yield None

    app.dependency_overrides[get_db_session] = session_override
    with TestClient(app) as test_client:
        yield test_client


def test_public_config_reports_rollout_state() -> None:
    with TestClient(create_app(Settings(_env_file=None))) as client:
        assert client.get("/api/v1/config").json()["enabled"] is False

    settings = Settings(_env_file=None, rollout_percent=100)
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/v1/config").json()
        assert response["enabled"] is True
        assert "third-party AI services" in response["privacy_notice"]
        assert "30 days" in response["privacy_notice"]


def test_session_route_creates_token_when_rollout_is_enabled(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def create_record(*_: object) -> CreatedSession:
        now = datetime.now(UTC)
        return CreatedSession(
            "a" * 43,
            UUID(int=1),
            now + timedelta(minutes=30),
            now + timedelta(hours=4),
        )

    monkeypatch.setattr("app.api.public.chat.create_session_record", create_record)

    response = client.post("/api/v1/sessions", json={})

    assert response.status_code == 200
    assert response.json()["session_token"] == "a" * 43
    assert response.json()["session_id"] == str(UUID(int=1))
    assert response.json()["expires_in_minutes"] == 30
    assert response.json()["expires_at"]
    assert response.json()["max_expires_at"]


def test_session_creation_limit_is_app_wide_and_ignores_client_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app(
        Settings(
            _env_file=None,
            rollout_percent=100,
            session_pepper=SecretStr("local-test-pepper"),
            session_creation_rate_limit_per_minute=1,
        )
    )

    async def session_override() -> AsyncGenerator[None, None]:
        yield None

    async def create_record(*_: object) -> CreatedSession:
        now = datetime.now(UTC)
        return CreatedSession(
            "a" * 43,
            UUID(int=1),
            now + timedelta(minutes=30),
            now + timedelta(hours=4),
        )

    app.dependency_overrides[get_db_session] = session_override
    monkeypatch.setattr("app.api.public.chat.create_session_record", create_record)

    with TestClient(app, client=("192.0.2.10", 1234)) as first_client:
        first = first_client.post("/api/v1/sessions", json={})
    with TestClient(app, client=("198.51.100.12", 5678)) as second_client:
        second = second_client.post(
            "/api/v1/sessions",
            json={},
            headers={"X-Forwarded-For": "203.0.113.1"},
        )

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "session_rate_limited"


def test_turnstile_failure_uses_only_one_app_wide_fail_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app(
        Settings(
            _env_file=None,
            rollout_percent=100,
            session_pepper=SecretStr("local-test-pepper"),
            turnstile_enabled=True,
            turnstile_secret=SecretStr("test-secret"),
            turnstile_fail_open_per_minute=1,
        )
    )

    async def session_override() -> AsyncGenerator[None, None]:
        yield None

    async def unavailable(*_: object, **__: object) -> bool:
        raise TurnstileUnavailable

    async def create_record(*_: object) -> CreatedSession:
        now = datetime.now(UTC)
        return CreatedSession(
            "a" * 43,
            UUID(int=1),
            now + timedelta(minutes=30),
            now + timedelta(hours=4),
        )

    app.dependency_overrides[get_db_session] = session_override
    monkeypatch.setattr("app.api.public.chat.verify_turnstile", unavailable)
    monkeypatch.setattr("app.api.public.chat.create_session_record", create_record)

    with TestClient(app) as client:
        first = client.post(
            "/api/v1/sessions",
            json={"turnstile_token": "test-token"},
        )
        second = client.post(
            "/api/v1/sessions",
            json={"turnstile_token": "test-token"},
        )

    assert first.status_code == 200, first.text
    assert second.status_code == 503
    assert second.json()["error"]["code"] == "turnstile_temporarily_unavailable"


def test_chat_rate_limit_is_bound_to_session_not_forwarded_ip(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_record = SimpleNamespace(id=UUID(int=24))

    async def find_record(*_: object) -> SimpleNamespace:
        return session_record

    async def fake_stream_chat(*_: object) -> AsyncGenerator[tuple[str, dict[str, object]], None]:
        yield "done", {"degraded": False}

    monkeypatch.setattr("app.api.public.chat.find_session", find_record)
    monkeypatch.setattr("app.api.public.chat.stream_chat", fake_stream_chat)

    responses = [
        client.post(
            "/api/v1/chat/stream",
            json={"message": "Question", "session_token": "a" * 43},
            headers={"X-Forwarded-For": f"203.0.113.{index}"},
        )
        for index in range(1, 12)
    ]

    assert all(response.status_code == 200 for response in responses[:10])
    assert responses[10].status_code == 429
    assert responses[10].json()["error"]["code"] == "chat_rate_limited"


def test_chat_route_requires_session_and_sends_original_message_unchanged(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = SimpleNamespace(id=UUID(int=1))
    streamed_questions: list[str] = []

    async def find_record(*_: object) -> SimpleNamespace:
        return record

    async def fake_stream_chat(
        *args: object,
    ) -> AsyncGenerator[tuple[str, dict[str, object]], None]:
        streamed_questions.append(str(args[3]))
        yield "meta", {"path": "greeting"}
        yield "delta", {"t": "Hello."}
        yield "done", {"finish": "stop"}

    monkeypatch.setattr("app.api.public.chat.find_session", find_record)
    monkeypatch.setattr("app.api.public.chat.stream_chat", fake_stream_chat)

    missing_session = client.post(
        "/api/v1/chat/stream",
        json={"message": "hello"},
    )
    assert missing_session.status_code == 401

    response = client.post(
        "/api/v1/chat/stream",
        json={
            "message": "My email is ada@example.com",
            "session_token": "a" * 43,
        },
    )

    assert response.status_code == 200
    assert "event: done" in response.text
    assert streamed_questions[0] == "My email is ada@example.com"
    assert client.app.state.active_sessions == set()


def test_normal_chat_stream_persists_a_complete_turn(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_record = SimpleNamespace(id=UUID(int=12))
    store = FakeTurnRecordSessionFactory()
    client.app.state.session_factory = store

    async def find_record(*_: object) -> SimpleNamespace:
        return session_record

    async def fake_stream_chat(*_: object) -> AsyncGenerator[tuple[str, dict[str, object]], None]:
        yield (
            "meta",
            {
                "path": "retrieval",
                "intent": ["fees"],
                "degraded": False,
                "links": {},
            },
        )
        yield "delta", {"t": "The answer."}
        yield "done", {"degraded": False}

    monkeypatch.setattr("app.api.public.chat.find_session", find_record)
    monkeypatch.setattr("app.api.public.chat.stream_chat", fake_stream_chat)

    response = client.post(
        "/api/v1/chat/stream",
        json={"message": "How much is tuition?", "session_token": "a" * 43},
    )

    assert response.status_code == 200
    assert len(store.records) == 1
    turn = store.records[0]
    assert turn.trace_id.hex == response.headers["x-request-id"].replace("-", "")
    assert turn.session_id == session_record.id
    assert turn.raw_message == "How much is tuition?"
    assert turn.rewritten_message == "How much is tuition?"
    assert turn.answer_text == "The answer."
    assert turn.completion_status == "complete"
    assert turn.path == "retrieval"
    assert turn.detected_intents == ["fees"]


async def test_closing_a_chat_stream_persists_the_interrupted_turn(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_record = SimpleNamespace(id=UUID(int=13))
    store = FakeTurnRecordSessionFactory()
    client.app.state.session_factory = store

    async def find_record(*_: object) -> SimpleNamespace:
        return session_record

    async def fake_stream_chat(*_: object) -> AsyncGenerator[tuple[str, dict[str, object]], None]:
        yield "meta", {"path": "retrieval", "intent": [], "links": {}}
        yield "delta", {"t": "Partial answer"}
        await asyncio.Event().wait()

    monkeypatch.setattr("app.api.public.chat.find_session", find_record)
    monkeypatch.setattr("app.api.public.chat.stream_chat", fake_stream_chat)
    app = client.app
    request = Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/chat/stream",
            "raw_path": b"/api/v1/chat/stream",
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 1234),
            "server": ("testserver", 80),
            "app": app,
            "state": {"trace_id": UUID(int=14)},
        }
    )
    async with AsyncSession() as db_session:
        response = await chat_stream(
            ChatRequest(message="question", session_token="a" * 43),
            request,
            db_session,
        )
    stream = response.body_iterator

    assert b"event: meta" in await anext(stream)
    assert b"event: delta" in await anext(stream)
    await stream.aclose()

    assert len(store.records) == 1
    assert store.records[0].answer_text == "Partial answer"
    assert store.records[0].completion_status == "interrupted"
    assert app.state.active_sessions == set()


def test_feedback_and_client_events_are_bound_to_the_session(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = SimpleNamespace(id=UUID(int=7))
    trace = SimpleNamespace(session_id=record.id, feedback=None)
    turn = SimpleNamespace(
        session_id=record.id,
        feedback_rating=None,
        feedback_comment=None,
        stages={},
    )
    persisted_spans: list[object] = []

    class FakeSession:
        async def get(self, model: object, _: UUID) -> SimpleNamespace | None:
            if model is Trace:
                return trace
            if model is TurnRecord:
                return turn
            return None

        def add(self, span: object) -> None:
            persisted_spans.append(span)

        async def commit(self) -> None:
            return None

    fake_session = FakeSession()

    async def session_override() -> AsyncGenerator[object, None]:
        yield fake_session

    async def find_record(*_: object) -> SimpleNamespace:
        return record

    client.app.dependency_overrides[get_db_session] = session_override
    monkeypatch.setattr("app.api.public.chat.find_session", find_record)

    feedback = client.post(
        "/api/v1/feedback",
        json={
            "trace_id": str(UUID(int=9)),
            "session_token": "a" * 43,
            "rating": 1,
            "comment": "Helpful answer.",
        },
    )
    event = client.post(
        "/api/v1/client-events",
        json={
            "trace_id": str(UUID(int=9)),
            "session_token": "a" * 43,
            "event": "feedback_submitted",
        },
    )

    assert feedback.status_code == 200
    assert trace.feedback == "1"
    assert turn.feedback_rating == 1
    assert turn.feedback_comment == "Helpful answer."
    assert turn.stages["feedback"]["status"] == "complete"
    assert event.status_code == 200
    assert len(persisted_spans) == 1


def test_feedback_comment_is_limited_to_500_characters(client: TestClient) -> None:
    response = client.post(
        "/api/v1/feedback",
        json={
            "trace_id": str(UUID(int=15)),
            "session_token": "a" * 43,
            "rating": -1,
            "comment": "x" * 501,
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
