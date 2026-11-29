from __future__ import annotations

import asyncio
import hashlib
import hmac
from datetime import UTC, datetime
from uuid import UUID

import pytest
from app.chat.retrieval import ChatPlan
from app.chat.turn_record import TurnRecord, persist_turn_record
from app.config import Settings
from app.content.snapshot import SnapshotLink
from app.db.models import TurnRecord as TurnRecordRow
from app.obs.writer import make_trace_record
from app.search.hybrid import SearchHit


def test_turn_record_captures_plan_and_unbuilt_stages_explicitly() -> None:
    record = TurnRecord(UUID(int=1), UUID(int=2), "How much is the course?")
    plan = ChatPlan(
        path="retrieval",
        intent=("fee",),
        answer=None,
        prompt="grounded prompt",
        links=(
            SnapshotLink(
                link_key="fees",
                kind="course",
                label="Course details",
                url="https://zit.example/fees",
                description="Fees",
                aliases=(),
                priority=1,
            ),
        ),
        hits=(
            SearchHit(
                chunk_key="chunk-1",
                doc_key="course:sample",
                score=0.8,
                text="Private chunk contents are not copied.",
                vector_score=0.7,
                bm25_score=0.5,
            ),
        ),
        degraded=False,
        confidence={"vector": 0.7, "bm25": 0.5},
    )

    record.record_plan(plan, snapshot_available=True)
    row = record.to_model()

    assert row.raw_message == "How much is the course?"
    assert row.path == "retrieval"
    assert row.detected_intents == ["fee"]
    assert row.gate_scores == {"vector": 0.7, "bm25": 0.5}
    assert row.retrieved == [
        {
            "rank": 1,
            "chunk_key": "chunk-1",
            "doc_key": "course:sample",
            "score": 0.8,
            "vector_score": 0.7,
            "bm25_score": 0.5,
        }
    ]
    assert row.approved_links[0]["key"] == "fees"
    assert row.stages["rewriter"] == {"status": "not_run"}
    assert row.stages["cohere_intent"] == {"status": "not_run"}


def test_turn_record_observes_stream_text_and_completion_status() -> None:
    record = TurnRecord(UUID(int=3), UUID(int=4), "question")
    record.observe_event(
        "meta",
        {
            "path": "retrieval",
            "intent": ["fee"],
            "degraded": False,
            "links": {},
        },
    )
    record.observe_event("delta", {"t": "The answer."})
    record.observe_event("done", {"degraded": False})

    assert record.answer_text == "The answer."
    assert record.completion_status == "complete"

    truncated = TurnRecord(UUID(int=5), UUID(int=6), "question")
    truncated.observe_event("error", {"code": "generation_truncated"})
    truncated.observe_event("done", {"degraded": True})

    assert truncated.completion_status == "truncated"


def test_trace_and_turn_records_do_not_add_ip_or_secret_fields() -> None:
    trace = make_trace_record(
        UUID(int=7),
        datetime.now(UTC),
        1,
        200,
        "/api/v1/chat/stream",
    )
    turn = TurnRecord(UUID(int=8), UUID(int=9), "safe test message").to_model()
    trace_values = str(trace)
    turn_values = str(
        {column.name: getattr(turn, column.name) for column in turn.__table__.columns}
    )
    ip_address = "203.0.113.8"
    ip_hash = hmac.new(
        b"test-session-pepper",
        ip_address.encode(),
        hashlib.sha256,
    ).hexdigest()

    assert trace["kind"] == "chat"
    assert "ip_hash" not in trace_values
    assert "ip_hash" not in turn_values
    assert ip_address not in trace_values + turn_values
    assert ip_hash not in trace_values + turn_values
    assert "sensitive-test-token" not in trace_values + turn_values


async def test_turn_persistence_uses_a_fresh_session_and_survives_cancellation() -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    persisted: list[TurnRecordRow] = []

    class FakeSession:
        def add(self, value: TurnRecordRow) -> None:
            persisted.append(value)

        async def commit(self) -> None:
            started.set()
            await release.wait()

    class SessionContext:
        async def __aenter__(self) -> FakeSession:
            return FakeSession()

        async def __aexit__(self, *_: object) -> None:
            return None

    class SessionFactory:
        def __call__(self) -> SessionContext:
            return SessionContext()

    record = TurnRecord(UUID(int=10), UUID(int=11), "question")
    task = asyncio.create_task(
        persist_turn_record(
            SessionFactory(),
            record,
            Settings(_env_file=None),
        )
    )
    await started.wait()
    task.cancel()
    release.set()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert len(persisted) == 1
    assert persisted[0].trace_id == record.trace_id
