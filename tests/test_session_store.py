from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import cast

import pytest
from app.chat.session_store import create_session_record, find_session
from app.config import Settings
from app.db.models import SessionRecord
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession


class FakeSession:
    def __init__(self, record: object | None = None) -> None:
        self.added: list[object] = []
        self.record = record
        self.commits = 0

    def add(self, record: object) -> None:
        self.added.append(record)

    async def scalar(self, _: object) -> object | None:
        return self.record

    async def commit(self) -> None:
        self.commits += 1


def settings() -> Settings:
    return Settings(
        _env_file=None,
        session_pepper=SecretStr("local-test-pepper"),
        session_ttl_minutes=30,
        session_max_hours=4,
    )


@pytest.mark.asyncio
async def test_created_session_does_not_store_an_ip_address() -> None:
    session = FakeSession()
    created = await create_session_record(
        cast(AsyncSession, session),
        settings(),
        "a" * 43,
        "test-agent",
    )

    record = session.added[0]
    assert isinstance(record, SessionRecord)
    assert record.ip_hash is None
    assert record.ua_hash is not None
    assert created.expires_at <= created.max_expires_at


@pytest.mark.asyncio
async def test_find_session_slides_idle_expiry_but_caps_it_at_max_age() -> None:
    now = datetime.now(UTC)
    record = SimpleNamespace(
        created_at=now - timedelta(hours=1),
        expires_at=now + timedelta(minutes=1),
        last_seen_at=None,
    )
    session = FakeSession(record)

    found = await find_session(cast(AsyncSession, session), settings(), "a" * 43)

    assert found is record
    assert record.last_seen_at >= now
    assert record.expires_at >= now + timedelta(minutes=29)
    assert record.expires_at <= now + timedelta(minutes=31)
    assert session.commits == 1


@pytest.mark.asyncio
async def test_find_session_never_extends_past_maximum_age() -> None:
    now = datetime.now(UTC)
    record = SimpleNamespace(
        created_at=now - timedelta(hours=3, minutes=59),
        expires_at=now + timedelta(minutes=30),
        last_seen_at=None,
    )
    session = FakeSession(record)

    found = await find_session(cast(AsyncSession, session), settings(), "a" * 43)

    assert found is record
    assert record.expires_at <= record.created_at + timedelta(hours=4)
    assert record.expires_at >= now


@pytest.mark.asyncio
async def test_find_session_rejects_idle_expired_record_without_committing() -> None:
    record = SimpleNamespace(
        created_at=datetime.now(UTC) - timedelta(hours=1),
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
        last_seen_at=None,
    )
    session = FakeSession(record)

    found = await find_session(cast(AsyncSession, session), settings(), "a" * 43)

    assert found is None
    assert session.commits == 0
