from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.sessions import hash_session_token, session_expiry, session_max_expiry
from app.config import Settings
from app.db.models import SessionRecord

_SESSION_TOKEN = re.compile(r"^[A-Za-z0-9_-]{40,48}$")


@dataclass(frozen=True)
class CreatedSession:
    session_token: str
    session_id: UUID
    expires_at: datetime
    max_expires_at: datetime


async def create_session_record(
    session: AsyncSession,
    settings: Settings,
    token: str,
    user_agent: str,
) -> CreatedSession:
    pepper = _session_pepper(settings)
    now = datetime.now(UTC)
    max_expires_at = session_max_expiry(now, settings.session_max_hours)
    expires_at = session_expiry(
        settings.session_ttl_minutes,
        settings.session_max_hours,
        now,
    )
    session_id = uuid4()
    session.add(
        SessionRecord(
            id=session_id,
            token_hash=hash_session_token(token, pepper),
            ua_hash=_hash_user_agent(user_agent, pepper),
            created_at=now,
            last_seen_at=now,
            expires_at=expires_at,
            turn_count=0,
            state={},
        )
    )
    await session.commit()
    return CreatedSession(token, session_id, expires_at, max_expires_at)


async def find_session(
    session: AsyncSession,
    settings: Settings,
    token: str,
) -> SessionRecord | None:
    if not _SESSION_TOKEN.fullmatch(token):
        return None
    try:
        token_hash = hash_session_token(token, _session_pepper(settings))
    except UnicodeEncodeError:
        return None
    record = await session.scalar(
        select(SessionRecord).where(SessionRecord.token_hash == token_hash)
    )
    if record is None or record.created_at is None:
        return None
    now = datetime.now(UTC)
    max_expires_at = session_max_expiry(record.created_at, settings.session_max_hours)
    if record.expires_at <= now or max_expires_at <= now:
        return None
    record.last_seen_at = now
    record.expires_at = min(
        now + timedelta(minutes=settings.session_ttl_minutes),
        max_expires_at,
    )
    await session.commit()
    return record


def _session_pepper(settings: Settings) -> str:
    if settings.session_pepper is None:
        raise ValueError("SESSION_PEPPER is required for public sessions")
    return settings.session_pepper.get_secret_value()


def _hash_user_agent(value: str, pepper: str) -> str | None:
    if not value:
        return None
    return hmac.new(pepper.encode(), value.encode(), hashlib.sha256).hexdigest()
