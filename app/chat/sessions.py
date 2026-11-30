from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta


def create_session_token() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")


def hash_session_token(token: str, pepper: str) -> str:
    return hmac.new(
        pepper.encode("utf-8"),
        token.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()


def session_expiry(minutes: int, max_hours: int, now: datetime | None = None) -> datetime:
    current = now or datetime.now(UTC)
    return min(current + timedelta(minutes=minutes), current + timedelta(hours=max_hours))


def session_max_expiry(created_at: datetime, max_hours: int) -> datetime:
    return created_at + timedelta(hours=max_hours)
