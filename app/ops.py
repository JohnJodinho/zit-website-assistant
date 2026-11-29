from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.chat.turn_record import TURN_MESSAGE_RETENTION_DAYS
from app.db.models import SessionRecord, TurnRecord
from app.obs.logging import get_logger


async def run_retention(
    session: AsyncSession,
    retention_days: int = TURN_MESSAGE_RETENTION_DAYS,
) -> tuple[int, int]:
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    expired_turns = await session.execute(
        update(TurnRecord)
        .where(
            TurnRecord.created_at < cutoff,
            TurnRecord.raw_message.is_not(None) | TurnRecord.rewritten_message.is_not(None),
        )
        .values(raw_message=None, rewritten_message=None)
    )
    expired_sessions = await session.execute(
        delete(SessionRecord).where(SessionRecord.last_seen_at < cutoff)
    )
    await session.commit()
    deleted_sessions = int(getattr(expired_sessions, "rowcount", 0) or 0)
    expired_messages = int(getattr(expired_turns, "rowcount", 0) or 0)
    return deleted_sessions, expired_messages


def next_retention_run(now: datetime) -> datetime:
    if now.tzinfo is None:
        raise ValueError("retention scheduler requires a timezone-aware clock")
    current = now.astimezone(UTC)
    scheduled = current.replace(hour=2, minute=0, second=0, microsecond=0)
    return scheduled if scheduled > current else scheduled + timedelta(days=1)


async def run_nightly_retention(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    logger = get_logger("ops.retention")
    while True:
        current = clock().astimezone(UTC)
        scheduled = next_retention_run(current)
        await sleep((scheduled - current).total_seconds())
        try:
            async with session_factory() as session:
                deleted_sessions, expired_messages = await run_retention(session)
            logger.info(
                "retention_completed",
                deleted_sessions=deleted_sessions,
                expired_turn_messages=expired_messages,
            )
        except SQLAlchemyError as exc:
            logger.error("retention_failed", error_type=type(exc).__name__)
