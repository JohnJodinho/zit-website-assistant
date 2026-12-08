from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.config import Settings
from app.content.recovery import recover_active_snapshot
from app.content.snapshot import ContentSnapshot


class _SessionContext:
    async def __aenter__(self) -> object:
        return object()

    async def __aexit__(self, *_: object) -> None:
        return None


class _SessionFactory:
    def __call__(self) -> _SessionContext:
        return _SessionContext()


def _request() -> SimpleNamespace:
    state = SimpleNamespace(
        active_snapshot=None,
        session_factory=_SessionFactory(),
        settings=Settings(_env_file=None),
        snapshot_recovery_lock=asyncio.Lock(),
        snapshot_retry_after=0.0,
        snapshot_error=None,
    )
    return SimpleNamespace(app=SimpleNamespace(state=state))


def _snapshot() -> ContentSnapshot:
    return ContentSnapshot(release_id=1, chunks=(), links=(), loaded_at="test")


async def test_parallel_recovery_requests_share_one_snapshot_load(monkeypatch) -> None:
    request = _request()
    snapshot = _snapshot()
    calls = 0

    async def load_snapshot(*_: object) -> ContentSnapshot:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.01)
        return snapshot

    monkeypatch.setattr("app.content.recovery.load_active_snapshot", load_snapshot)

    results = await asyncio.gather(*(recover_active_snapshot(request) for _ in range(12)))

    assert calls == 1
    assert all(result is snapshot for result in results)
    assert request.app.state.active_snapshot is snapshot


async def test_failed_snapshot_recovery_honors_the_cooldown(monkeypatch) -> None:
    request = _request()
    calls = 0

    async def fail_to_load(*_: object) -> ContentSnapshot:
        nonlocal calls
        calls += 1
        raise ValueError("invalid test release")

    monkeypatch.setattr("app.content.recovery.load_active_snapshot", fail_to_load)

    assert await recover_active_snapshot(request) is None
    assert await recover_active_snapshot(request) is None

    assert calls == 1
    assert request.app.state.snapshot_error == "release_validation_failed"
