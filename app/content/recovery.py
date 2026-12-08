from __future__ import annotations

import asyncio
from time import monotonic

from fastapi import Request
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.content.snapshot import ContentSnapshot, load_active_snapshot
from app.obs.logging import get_logger

_LOCK_WAIT_SECONDS = 10.0
_FAILURE_COOLDOWN_SECONDS = 10.0


async def recover_active_snapshot(request: Request) -> ContentSnapshot | None:
    state = request.app.state
    active_snapshot: ContentSnapshot | None = getattr(state, "active_snapshot", None)
    if active_snapshot is not None:
        return active_snapshot

    session_factory: async_sessionmaker[AsyncSession] | None = getattr(
        state,
        "session_factory",
        None,
    )
    if session_factory is None:
        return None

    settings: Settings = state.settings
    lock: asyncio.Lock = state.snapshot_recovery_lock
    if monotonic() < state.snapshot_retry_after:
        return None
    try:
        await asyncio.wait_for(lock.acquire(), timeout=_LOCK_WAIT_SECONDS)
    except TimeoutError:
        get_logger("content.snapshot", settings).warning(
            "snapshot_recovery_lock_wait_expired",
            wait_seconds=_LOCK_WAIT_SECONDS,
        )
        return None

    try:
        active_snapshot = state.active_snapshot
        if active_snapshot is not None:
            return active_snapshot
        if monotonic() < state.snapshot_retry_after:
            return None
        try:
            async with session_factory() as session:
                active_snapshot = await load_active_snapshot(session, settings)
        except (SQLAlchemyError, ValueError) as exc:
            state.snapshot_error = (
                "release_validation_failed"
                if isinstance(exc, ValueError)
                else "database_unavailable"
            )
            state.snapshot_retry_after = monotonic() + _FAILURE_COOLDOWN_SECONDS
            get_logger("content.snapshot", settings).warning(
                "snapshot_recovery_failed",
                error_type=type(exc).__name__,
                cooldown_seconds=_FAILURE_COOLDOWN_SECONDS,
            )
            return None
        if active_snapshot is None:
            state.snapshot_error = "no_active_release"
            state.snapshot_retry_after = monotonic() + _FAILURE_COOLDOWN_SECONDS
            get_logger("content.snapshot", settings).warning(
                "snapshot_recovery_failed",
                reason="no_active_release",
            )
            return None
        state.active_snapshot = active_snapshot
        state.snapshot_error = None
        state.snapshot_retry_after = 0.0
        return active_snapshot
    finally:
        lock.release()
