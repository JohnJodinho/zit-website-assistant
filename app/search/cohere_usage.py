from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.obs.logging import get_logger

MONTHLY_LIMIT = 1000
MINUTE_LIMIT = 10
WARNING_LIMIT = 800

_RESERVE_CALL = text(
    """
    WITH accepted AS (
        INSERT INTO assistant.cohere_usage_monthly AS usage
            (month_start, calls_used, recent_calls)
        VALUES (:month_start, 1, ARRAY[:now]::timestamptz[])
        ON CONFLICT (month_start) DO UPDATE
        SET calls_used = usage.calls_used + 1,
            recent_calls = array_append(
                ARRAY(
                    SELECT recent.stamp
                    FROM unnest(usage.recent_calls) AS recent(stamp)
                    WHERE recent.stamp > :cutoff
                ),
                :now
            )
        WHERE usage.calls_used < :monthly_limit
          AND cardinality(
              ARRAY(
                  SELECT recent.stamp
                  FROM unnest(usage.recent_calls) AS recent(stamp)
                  WHERE recent.stamp > :cutoff
              )
          ) < :minute_limit
        RETURNING calls_used
    )
    SELECT calls_used FROM accepted
    """
)

_READ_USAGE = text(
    """
    SELECT calls_used,
        cardinality(
            ARRAY(
                SELECT recent.stamp
                FROM unnest(recent_calls) AS recent(stamp)
                WHERE recent.stamp > :cutoff
            )
        ) AS recent_calls
    FROM assistant.cohere_usage_monthly
    WHERE month_start = :month_start
    """
)


@dataclass(frozen=True, slots=True)
class UsageReservation:
    allowed: bool
    status: str
    calls_used: int | None = None


async def reserve_cohere_call(
    session_factory: async_sessionmaker[AsyncSession] | None,
    *,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> UsageReservation:
    if session_factory is None:
        return UsageReservation(False, "database_unavailable")
    current_time = now or datetime.now(UTC)
    if current_time.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    month_start = date(current_time.year, current_time.month, 1)
    parameters = {
        "month_start": month_start,
        "now": current_time,
        "cutoff": current_time - timedelta(seconds=60),
        "monthly_limit": MONTHLY_LIMIT,
        "minute_limit": MINUTE_LIMIT,
    }
    try:
        async with session_factory() as session:
            result = await session.execute(_RESERVE_CALL, parameters)
            row = result.first()
            if row is not None:
                calls_used = int(row[0])
                await session.commit()
                _warn_at_limits(calls_used, settings)
                return UsageReservation(True, "reserved", calls_used)
            result = await session.execute(_READ_USAGE, parameters)
            row = result.first()
            await session.commit()
    except SQLAlchemyError as exc:
        get_logger("search.cohere", settings).error(
            "cohere_usage_counter_failed",
            error_type=type(exc).__name__,
        )
        return UsageReservation(False, "database_unavailable")

    if row is None:
        return UsageReservation(False, "counter_unavailable")
    calls_used, recent_calls = int(row[0]), int(row[1])
    if calls_used >= MONTHLY_LIMIT:
        return UsageReservation(False, "monthly_limit", calls_used)
    if recent_calls >= MINUTE_LIMIT:
        return UsageReservation(False, "minute_limit", calls_used)
    return UsageReservation(False, "reservation_conflict", calls_used)


def _warn_at_limits(calls_used: int, settings: Settings | None) -> None:
    if calls_used in {WARNING_LIMIT, MONTHLY_LIMIT}:
        get_logger("search.cohere", settings).warning(
            "cohere_monthly_usage_threshold",
            calls_used=calls_used,
            monthly_limit=MONTHLY_LIMIT,
        )
