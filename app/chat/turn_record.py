from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import monotonic
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from app.chat.retrieval import ChatPlan
from app.config import Settings
from app.db.models import TurnRecord as TurnRecordRow
from app.obs.logging import get_logger

TURN_MESSAGE_RETENTION_DAYS = 30
_NOT_RUN_STAGES = (
    "rewriter",
    "cohere_intent",
    "snapshot_recovery",
    "direct_faq_contract",
    "generation",
)


class TurnPersistenceSession(Protocol):
    def add(self, instance: TurnRecordRow) -> None: ...

    async def commit(self) -> None: ...


TurnSessionFactory = Callable[[], AbstractAsyncContextManager[TurnPersistenceSession]]


@dataclass(slots=True)
class TurnRecord:
    trace_id: UUID
    session_id: UUID
    raw_message: str
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    completion_status: str = "interrupted"
    rewritten_message: str | None = None
    answer_text: str = ""
    path: str | None = None
    detected_intents: list[str] = field(default_factory=list)
    intent_scores: dict[str, float] | None = None
    search_degraded: bool | None = None
    gate_scores: dict[str, float] | None = None
    retrieved: list[dict[str, Any]] = field(default_factory=list)
    approved_links: list[dict[str, str]] = field(default_factory=list)
    provider: str | None = None
    model: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    latency_ms: int | None = None
    feedback_rating: int | None = None
    feedback_comment: str | None = None
    stages: dict[str, dict[str, object]] = field(default_factory=dict)
    _started_clock: float = field(default_factory=monotonic, repr=False)

    def __post_init__(self) -> None:
        self.stages = {stage: {"status": "not_run"} for stage in _NOT_RUN_STAGES}
        self.record("input_validation", {"status": "complete"})
        self.record("feedback", {"status": "not_run"})

    def record(self, stage: str, data: dict[str, object]) -> None:
        self.stages[stage] = {"status": "complete", **data}

    def record_plan(self, plan: ChatPlan, snapshot_available: bool) -> None:
        self.path = plan.path
        self.detected_intents = list(plan.intent)
        self.search_degraded = plan.degraded
        self.gate_scores = plan.confidence or None
        self.retrieved = [
            {
                "rank": rank,
                "chunk_key": hit.chunk_key,
                "doc_key": hit.doc_key,
                "score": hit.score,
                "vector_score": hit.vector_score,
                "bm25_score": hit.bm25_score,
            }
            for rank, hit in enumerate(plan.hits, start=1)
        ]
        self.approved_links = [
            {"key": link.link_key, "label": link.label, "url": link.url} for link in plan.links
        ]
        self.record("snapshot", {"available": snapshot_available})
        self.record(
            "legacy_intent_detection",
            {"intents": self.detected_intents},
        )
        self.record(
            "planning",
            {
                "path": self.path,
                "intent_scores": None,
                "search_degraded": self.search_degraded,
                "gate_scores": self.gate_scores,
                "retrieved_count": len(self.retrieved),
                "approved_link_count": len(self.approved_links),
            },
        )
        retrieval_ran = self.path in {"retrieval", "faq_direct"} or (
            self.path == "not_sure" and self.gate_scores is not None
        )
        if retrieval_ran:
            self.record(
                "retrieval",
                {
                    "degraded": self.search_degraded,
                    "gate_scores": self.gate_scores,
                    "retrieved": self.retrieved,
                },
            )
        else:
            self.stages["retrieval"] = {"status": "not_run"}

    def record_generation(
        self,
        provider: str,
        model: str,
        tokens_in: int | None,
        tokens_out: int | None,
        latency_ms: int,
        result: str,
        error_class: str | None,
    ) -> None:
        self.provider = provider
        self.model = model
        self.tokens_in = tokens_in
        self.tokens_out = tokens_out
        self.stages["generation"] = {
            "status": "complete",
            "result": result,
            "error_class": error_class,
            "latency_ms": max(0, latency_ms),
        }
        self.latency_ms = max(0, latency_ms)

    def observe_event(self, event: str, data: dict[str, object]) -> None:
        if event == "meta":
            self._observe_meta(data)
        elif event == "delta":
            text = data.get("t")
            if isinstance(text, str):
                self.answer_text += text
        elif event == "error":
            code = data.get("code")
            self.completion_status = "truncated" if code == "generation_truncated" else "degraded"
        elif event == "done" and self.completion_status != "truncated":
            self.completion_status = "degraded" if data.get("degraded") is True else "complete"

    def to_model(self) -> TurnRecordRow:
        self.latency_ms = max(0, int((monotonic() - self._started_clock) * 1000))
        return TurnRecordRow(
            trace_id=self.trace_id,
            session_id=self.session_id,
            created_at=self.created_at,
            raw_message=self.raw_message,
            rewritten_message=self.rewritten_message,
            answer_text=self.answer_text,
            completion_status=self.completion_status,
            path=self.path,
            detected_intents=self.detected_intents,
            intent_scores=self.intent_scores,
            search_degraded=self.search_degraded,
            gate_scores=self.gate_scores,
            retrieved=self.retrieved,
            approved_links=self.approved_links,
            provider=self.provider,
            model=self.model,
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            latency_ms=self.latency_ms,
            feedback_rating=self.feedback_rating,
            feedback_comment=self.feedback_comment,
            stages=self.stages,
        )

    def _observe_meta(self, data: dict[str, object]) -> None:
        path = data.get("path")
        intents = data.get("intent")
        degraded = data.get("degraded")
        links = data.get("links")
        if isinstance(path, str):
            self.path = path
        if isinstance(intents, list) and all(isinstance(item, str) for item in intents):
            self.detected_intents = intents
        if isinstance(degraded, bool):
            self.search_degraded = degraded
        if isinstance(links, dict):
            self.approved_links = _approved_links(links)


def _approved_links(links: dict[object, object]) -> list[dict[str, str]]:
    approved: list[dict[str, str]] = []
    for key, value in links.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue
        label = value.get("label")
        url = value.get("url")
        if isinstance(label, str) and isinstance(url, str):
            approved.append({"key": key, "label": label, "url": url})
    return approved


async def persist_turn_record(
    session_factory: TurnSessionFactory | None,
    record: TurnRecord,
    settings: Settings,
) -> None:
    if session_factory is None:
        get_logger("chat.turns", settings).error(
            "turn_record_persist_failed",
            error_type="session_factory_unavailable",
        )
        return
    task = asyncio.create_task(_persist(session_factory, record, settings))
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.shield(task)
        raise


async def _persist(
    session_factory: TurnSessionFactory,
    record: TurnRecord,
    settings: Settings,
) -> None:
    try:
        async with session_factory() as session:
            session.add(record.to_model())
            await session.commit()
    except SQLAlchemyError as exc:
        get_logger("chat.turns", settings).error(
            "turn_record_persist_failed",
            error_type=type(exc).__name__,
        )
