from __future__ import annotations

from dataclasses import dataclass

from app.contacts import ContactAction
from app.content.snapshot import SnapshotLink
from app.search.hybrid import SearchHit


@dataclass(frozen=True, slots=True)
class ChatPlan:
    path: str
    intent: tuple[str, ...]
    answer: str | None
    prompt: str | None
    links: tuple[SnapshotLink, ...]
    hits: tuple[SearchHit, ...]
    degraded: bool
    confidence: dict[str, float]
    contact_actions: tuple[ContactAction, ...] = ()


def direct_chat_plan(
    path: str,
    answer: str,
    intents: frozenset[str],
    *,
    degraded: bool = False,
    confidence: dict[str, float] | None = None,
    contact_actions: tuple[ContactAction, ...] = (),
) -> ChatPlan:
    return ChatPlan(
        path=path,
        intent=tuple(sorted(intents)),
        answer=answer,
        prompt=None,
        links=(),
        hits=(),
        degraded=degraded,
        confidence=confidence or {},
        contact_actions=contact_actions,
    )
