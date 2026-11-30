from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import Request
from sqlalchemy.exc import SQLAlchemyError

from app.chat.providers import Usage
from app.db.models import LLMCall
from app.obs.logging import get_logger


def llm_call(
    trace_id: UUID,
    provider: str,
    model: str,
    tier: int,
    started_at: datetime,
    duration_ms: int,
    status: str,
    error_class: str | None,
    status_code: int | None,
    ttfw_ms: int | None,
    usage: Usage | None,
    estimated_input_tokens: int,
    reserved_tokens: int,
    max_output_tokens: int,
    finish_reason: str | None,
) -> LLMCall:
    return LLMCall(
        trace_id=trace_id,
        provider=provider,
        model=model,
        tier=tier,
        started_at=started_at,
        duration_ms=duration_ms,
        status=status,
        error_class=error_class,
        http_status=status_code,
        ttfw_ms=ttfw_ms,
        tokens_in=usage.tokens_in if usage else None,
        tokens_out=usage.tokens_out if usage else None,
        est_tokens_in=estimated_input_tokens,
        reserved_out=max(0, reserved_tokens - estimated_input_tokens),
        max_output_tokens=max_output_tokens,
        finish_reason=finish_reason,
    )


async def persist_llm_calls(request: Request, records: list[LLMCall]) -> None:
    session_factory = getattr(request.app.state, "session_factory", None)
    if not records or session_factory is None:
        return
    try:
        async with session_factory() as session:
            session.add_all(records)
            await session.commit()
    except SQLAlchemyError as exc:
        get_logger("chat.telemetry", request.app.state.settings).error(
            "llm_call_persist_failed",
            error_type=type(exc).__name__,
        )
