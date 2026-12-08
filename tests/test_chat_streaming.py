from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

import pytest
from app.chat.cache import AnswerCache
from app.chat.generation import MAX_OUTPUT_TOKENS, AttemptFailure
from app.chat.providers import ProviderUpdate, Usage
from app.chat.quota import QuotaManager
from app.chat.retrieval import ChatPlan
from app.chat.rewriter import RewriteResult
from app.chat.streaming import (
    ClientDisconnected,
    _emit_complete_sentences,
    _output_limit_reached,
    _provider_events,
    stream_chat,
)
from app.chat.turn_record import TurnRecord
from app.config import Settings
from app.db.models import LLMCall


def test_complete_sentence_extraction_keeps_unfinished_tail() -> None:
    remaining, sentences = _emit_complete_sentences("One. Two! Tail")

    assert sentences == ["One.", "Two!"]
    assert remaining == "Tail"


@pytest.mark.parametrize(
    ("finish_reason", "tokens_out"),
    [
        ("length", 10),
        ("MAX_TOKENS", 10),
        (None, MAX_OUTPUT_TOKENS),
    ],
)
def test_output_limit_is_detected_from_provider_reason_or_usage(
    finish_reason: str | None,
    tokens_out: int,
) -> None:
    generation = SimpleNamespace(
        finish_reason=finish_reason,
        max_output_tokens=MAX_OUTPUT_TOKENS,
        usage=SimpleNamespace(tokens_out=tokens_out),
    )

    assert _output_limit_reached(generation)


async def test_provider_events_emit_sse_ping_during_slow_stream() -> None:
    async def provider_stream():
        await asyncio.sleep(0.03)
        yield "answer", None

    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(settings=SimpleNamespace(sse_ping_seconds=0.005))
        ),
        is_disconnected=lambda: asyncio.sleep(0, result=False),
    )
    generation = SimpleNamespace(stream=provider_stream())

    events = [event async for event in _provider_events(request, generation)]

    assert None in events
    assert ("answer", None) in events


async def test_provider_events_stop_when_client_disconnects() -> None:
    async def provider_stream():
        await asyncio.Event().wait()
        yield "unreachable", None

    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(sse_ping_seconds=5))),
        is_disconnected=lambda: asyncio.sleep(0, result=True),
    )
    generation = SimpleNamespace(stream=provider_stream())

    with pytest.raises(ClientDisconnected):
        await asyncio.wait_for(anext(_provider_events(request, generation)), timeout=1)


async def test_ten_fake_provider_streams_complete_concurrently() -> None:
    active = 0
    peak_active = 0

    async def stream_one(index: int) -> list[tuple[str, None] | None]:
        async def provider_stream():
            nonlocal active, peak_active
            active += 1
            peak_active = max(peak_active, active)
            await asyncio.sleep(0.01)
            yield f"answer-{index}", None
            active -= 1

        request = SimpleNamespace(
            app=SimpleNamespace(
                state=SimpleNamespace(settings=SimpleNamespace(sse_ping_seconds=1))
            ),
            is_disconnected=lambda: asyncio.sleep(0, result=False),
        )
        generation = SimpleNamespace(stream=provider_stream())
        return [event async for event in _provider_events(request, generation)]

    results = await asyncio.gather(*(stream_one(index) for index in range(10)))

    assert peak_active == 10
    assert all((f"answer-{index}", None) in results[index] for index in range(10))


async def test_output_limit_is_reported_as_incomplete_and_saved_to_trace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        _env_file=None,
        llm_models=json.dumps(
            [
                {
                    "model": "test-model",
                    "provider": "groq",
                    "tier": 1,
                    "enabled": True,
                    "free_confirmed": True,
                    "rpm": 30,
                    "rpd": 100,
                    "tpm": 8000,
                    "tpd": 200000,
                }
            ]
        ),
    )

    class FakeProvider:
        async def stream(
            self,
            *,
            model: str,
            prompt: str,
            max_output_tokens: int,
        ) -> AsyncGenerator[tuple[str, ProviderUpdate | None], None]:
            assert model == "test-model"
            assert prompt == "a test prompt"
            assert max_output_tokens == MAX_OUTPUT_TOKENS
            yield "[Apply](https://evil.example). The first sentence is complete. ", None
            yield (
                "",
                ProviderUpdate(
                    usage=Usage(100, MAX_OUTPUT_TOKENS),
                    finish_reason="length",
                ),
            )

    class FakeSession:
        async def commit(self) -> None:
            return None

    async def prepare_plan(*_: object, **__: object) -> ChatPlan:
        return ChatPlan(
            path="retrieval",
            intent=("courses",),
            answer=None,
            prompt="a test prompt",
            links=(),
            hits=(),
            degraded=False,
            confidence={},
        )

    records: list[LLMCall] = []

    async def persist_calls(_: object, calls: list[LLMCall]) -> None:
        records.extend(calls)

    monkeypatch.setattr("app.chat.streaming.prepare_chat_plan", prepare_plan)
    monkeypatch.setattr("app.chat.streaming.get_providers", lambda _: {"groq": FakeProvider()})
    monkeypatch.setattr("app.chat.streaming.answer_is_grounded", lambda *_: True)
    monkeypatch.setattr("app.chat.streaming._persist_llm_calls", persist_calls)

    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                settings=settings,
                active_snapshot=None,
                answer_cache=AnswerCache(),
                quota_manager=QuotaManager(),
                session_factory=None,
            )
        ),
        is_disconnected=lambda: asyncio.sleep(0, result=False),
    )
    session_record = SimpleNamespace(id=UUID(int=2), turn_count=0, last_seen_at=None)

    events = [
        event
        async for event in stream_chat(
            request,
            FakeSession(),
            session_record,
            "question",
            UUID(int=1),
        )
    ]

    assert ("error", {"code": "generation_truncated"}) in events
    assert ("done", {"finish": "stop", "actions": [], "degraded": True}) in events
    streamed_text = "".join(
        str(data["t"]) for event, data in events if event == "delta" and "t" in data
    )
    assert streamed_text.startswith("Apply. The first sentence is complete.")
    assert "evil.example" not in streamed_text
    assert len(records) == 1
    assert records[0].status == "partial"
    assert records[0].error_class == "output_token_limit"
    assert records[0].tokens_out == MAX_OUTPUT_TOKENS
    assert records[0].max_output_tokens == MAX_OUTPUT_TOKENS
    assert records[0].finish_reason == "length"


@pytest.mark.parametrize(
    ("path", "plan_answer", "failures", "expected_answer", "expected_provider"),
    [
        ("fallback", "Please contact ZIT Admissions.", [], "Please contact ZIT Admissions.", None),
        (
            "retrieval",
            None,
            [
                AttemptFailure(
                    model_id="failed-model",
                    provider="groq",
                    tier=1,
                    error_class="ProviderError",
                    status_code=503,
                    started_at=datetime.now(UTC),
                    duration_ms=12,
                    reserved_tokens=700,
                    estimated_input_tokens=100,
                    max_output_tokens=600,
                    finish_reason=None,
                )
            ],
            "Please contact ZIT Admissions for help with this question.",
            "groq",
        ),
    ],
)
async def test_fallback_and_model_failure_answers_are_recorded(
    path: str,
    plan_answer: str | None,
    failures: list[AttemptFailure],
    expected_answer: str,
    expected_provider: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = TurnRecord(UUID(int=20), UUID(int=21), "question")
    plan = ChatPlan(
        path=path,
        intent=("admissions",),
        answer=plan_answer,
        prompt="grounded prompt" if plan_answer is None else None,
        links=(),
        hits=(),
        degraded=plan_answer is not None,
        confidence={},
    )

    async def prepare_plan(*_: object, **__: object) -> ChatPlan:
        return plan

    async def fail_generation(*_: object) -> tuple[None, list[AttemptFailure]]:
        return None, failures

    async def persist_calls(*_: object) -> None:
        return None

    monkeypatch.setattr("app.chat.streaming.prepare_chat_plan", prepare_plan)
    monkeypatch.setattr("app.chat.streaming.get_providers", lambda _: {})
    monkeypatch.setattr("app.chat.streaming.begin_generation", fail_generation)
    monkeypatch.setattr("app.chat.streaming._persist_llm_calls", persist_calls)

    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                settings=Settings(_env_file=None),
                active_snapshot=None,
                answer_cache=AnswerCache(),
                quota_manager=QuotaManager(),
                session_factory=None,
            )
        ),
        state=SimpleNamespace(turn_record=record),
        is_disconnected=lambda: asyncio.sleep(0, result=False),
    )
    events = [
        event
        async for event in stream_chat(
            request,
            SimpleNamespace(commit=lambda: asyncio.sleep(0)),
            SimpleNamespace(id=UUID(int=22), turn_count=0, last_seen_at=None),
            "question",
            record.trace_id,
        )
    ]
    for event, payload in events:
        record.observe_event(event, payload)

    assert record.completion_status == "degraded"
    assert record.answer_text == expected_answer
    assert record.provider == expected_provider
    assert record.model == ("failed-model" if expected_provider else None)
    if failures:
        assert record.stages["generation"]["error_class"] == "ProviderError"
        assert record.stages["generation"]["latency_ms"] == 12
        assert record.stages["generation_attempts"]["attempts"][0]["status"] == "failed"


async def test_rewritten_message_drives_planning_but_turn_retains_raw_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = TurnRecord(UUID(int=30), UUID(int=31), "And how long is it?")
    plan = ChatPlan(
        path="not_sure",
        intent=(),
        answer="I'm not sure based on the information available.",
        prompt=None,
        links=(),
        hits=(),
        degraded=True,
        confidence={},
    )
    seen: dict[str, object] = {}

    async def rewrite(*_: object) -> RewriteResult:
        return RewriteResult(
            "What is the duration of Data Analysis?",
            False,
            "complete",
            2,
        )

    async def prepare_plan(
        _: object,
        question: str,
        __: object,
        *,
        injection_detected: bool,
    ) -> ChatPlan:
        seen["question"] = question
        seen["injection_detected"] = injection_detected
        return plan

    class FakeSession:
        async def commit(self) -> None:
            return None

    monkeypatch.setattr("app.chat.rewriter.rewrite_message", rewrite)
    monkeypatch.setattr("app.chat.streaming.prepare_chat_plan", prepare_plan)
    monkeypatch.setattr("app.chat.streaming.get_providers", lambda _: {})

    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                settings=Settings(_env_file=None),
                active_snapshot=None,
                answer_cache=AnswerCache(),
                quota_manager=QuotaManager(),
                session_factory=None,
            )
        ),
        state=SimpleNamespace(turn_record=record),
        is_disconnected=lambda: asyncio.sleep(0, result=False),
    )
    events = [
        event
        async for event in stream_chat(
            request,
            FakeSession(),
            SimpleNamespace(id=UUID(int=31), turn_count=0, last_seen_at=None),
            record.raw_message,
            record.trace_id,
        )
    ]

    assert seen == {
        "question": "What is the duration of Data Analysis?",
        "injection_detected": False,
    }
    assert record.raw_message == "And how long is it?"
    assert record.rewritten_message == "What is the duration of Data Analysis?"
    assert ("delta", {"t": plan.answer}) in events
