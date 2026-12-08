from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from time import monotonic

from fastapi import Request

from app.api.deps import get_embedding_client
from app.chat.answer import answer_is_grounded
from app.chat.plan import ChatPlan, direct_chat_plan
from app.chat.prompt import build_prompt
from app.chat.response_plans import (
    build_fast_response,
    category_response,
    links_for_hits,
    match_category,
    match_entity,
    mentions_contact,
)
from app.config import Settings
from app.contacts import ContactAction
from app.content.recovery import recover_active_snapshot
from app.content.snapshot import ContentSnapshot
from app.embeddings.client import EmbeddingServiceError
from app.obs.logging import get_logger
from app.search.faq_direct import faq_answer, select_direct_faq
from app.search.hybrid import InMemoryHybridSearch, SearchHit
from app.search.intent import choose_smalltalk_reply, match_smalltalk
from app.search.intent_router import IntentRoute, classify_message

__all__ = ["ChatPlan", "prepare_chat_plan"]

_SNAPSHOT_UNAVAILABLE = (
    "I can't access ZIT's information right now. "
    "Please contact ZIT directly using the options below."
)
_SEARCH_FALLBACK = (
    "I don't have reliable details about {subject} right now. "
    "You can ask ZIT directly using the contact options below."
)
_INJECTION_REFUSAL = "I can only help with accurate information about ZIT and its services."
_TOKEN = re.compile(r"[a-z0-9]+")
_SUBJECT_STOPWORDS = {
    "a",
    "about",
    "are",
    "can",
    "do",
    "does",
    "for",
    "how",
    "i",
    "is",
    "it",
    "me",
    "of",
    "please",
    "the",
    "what",
    "when",
    "where",
    "which",
    "who",
    "why",
    "with",
    "would",
    "you",
}


async def prepare_chat_plan(
    request: Request,
    question: str,
    snapshot: ContentSnapshot | None,
    *,
    injection_detected: bool = False,
) -> ChatPlan:
    settings: Settings = request.app.state.settings
    question = " ".join(question.split())
    early_reply = _early_reply(request, question, injection_detected)
    if early_reply is not None:
        return early_reply
    intent_route = await classify_message(request, question)
    _record_intent_route(request, intent_route)
    intents = frozenset(intent_route.labels)
    if snapshot is None:
        snapshot = await recover_active_snapshot(request)
    if snapshot is None:
        return direct_chat_plan(
            "snapshot_unavailable",
            _SNAPSHOT_UNAVAILABLE,
            intents,
            degraded=True,
            contact_actions=_contact_actions(request),
        )
    fast = _fast_route(question, intents, intent_route, snapshot, _contact_actions(request))
    if fast is not None:
        return fast
    return await _search_plan(request, question, intents, snapshot, settings)


def _early_reply(
    request: Request,
    question: str,
    injection_detected: bool,
) -> ChatPlan | None:
    if injection_detected:
        _record_smalltalk_gate(request, "not_run", reason="injection_refusal")
        return direct_chat_plan("refusal", _INJECTION_REFUSAL, frozenset({"injection"}))
    smalltalk = match_smalltalk(question)
    if smalltalk is None:
        _record_smalltalk_gate(request, "not_matched")
        return None
    _record_smalltalk_gate(request, "matched", category=smalltalk)
    _record_intent_route(
        request,
        IntentRoute((), None, {}, False, "smalltalk_gate", "not_run", None, 0),
    )
    return direct_chat_plan(
        smalltalk,
        choose_smalltalk_reply(smalltalk),
        frozenset({smalltalk}),
    )


def _fast_route(
    question: str,
    intents: frozenset[str],
    intent_route: IntentRoute,
    snapshot: ContentSnapshot,
    contact_actions: tuple[ContactAction, ...],
) -> ChatPlan | None:
    if not intent_route.fast_path:
        return None
    entity = match_entity(question, snapshot)
    if "apply" in intents and entity is None:
        category = match_category(question, snapshot)
        if category is not None:
            return category_response(category[0], category[1], intents)
    return build_fast_response(question, intents, entity, snapshot, contact_actions)


async def _search_plan(
    request: Request,
    question: str,
    intents: frozenset[str],
    snapshot: ContentSnapshot,
    settings: Settings,
) -> ChatPlan:
    vector = await _query_vector(request, question)
    search = InMemoryHybridSearch(snapshot)
    hits, gate = search.retrieve(vector, question, limit=20)
    best_vector = _float_value(gate.get("best_vector"))
    best_bm25 = _float_value(gate.get("best_bm25"))
    bm25_min = settings.gate_bm25_min_degraded if vector is None else settings.gate_bm25_min
    if best_vector < settings.gate_vector_min and best_bm25 < bm25_min:
        return direct_chat_plan(
            "not_sure",
            _SEARCH_FALLBACK.format(subject=_fallback_subject(question)),
            intents,
            degraded=vector is None,
            confidence={"vector": best_vector, "bm25": best_bm25},
            contact_actions=_contact_actions(request),
        )

    direct_plan = _direct_faq_plan(
        request,
        hits,
        intents,
        snapshot,
        settings,
        vector_available=vector is not None,
        best_vector=best_vector,
        best_bm25=best_bm25,
    )
    if direct_plan is not None:
        return direct_plan

    top_hits = tuple(hits[:3])
    links = links_for_hits(snapshot, top_hits)
    return ChatPlan(
        path="retrieval",
        intent=tuple(sorted(intents)),
        answer=None,
        prompt=build_prompt(question, top_hits, links),
        links=links,
        hits=top_hits,
        degraded=vector is None,
        confidence={"vector": best_vector, "bm25": best_bm25},
        contact_actions=_contact_actions(request),
    )


def _direct_faq_plan(
    request: Request,
    hits: list[SearchHit],
    intents: frozenset[str],
    snapshot: ContentSnapshot,
    settings: Settings,
    *,
    vector_available: bool,
    best_vector: float,
    best_bm25: float,
) -> ChatPlan | None:
    candidate = select_direct_faq(
        hits,
        tuple(sorted(intents)),
        settings,
        embeddings_available=vector_available,
    )
    if candidate is None:
        return None
    answer = faq_answer(candidate)
    if answer is None:
        return None
    links = links_for_hits(snapshot, (candidate,))
    contact_actions = (
        _contact_actions(request)
        if mentions_contact(answer) or any(link.kind == "contact" for link in links)
        else ()
    )
    if not answer_is_grounded(answer, (candidate,), links, contact_actions):
        return None
    return ChatPlan(
        path="faq_direct",
        intent=tuple(sorted(intents)),
        answer=answer,
        prompt=None,
        links=links,
        hits=(candidate,),
        degraded=not vector_available,
        confidence={"vector": best_vector, "bm25": best_bm25},
        contact_actions=contact_actions,
    )


async def _query_vector(request: Request, question: str) -> tuple[float, ...] | None:
    settings: Settings = request.app.state.settings
    if settings.zit_api_key is None:
        return None
    existing_cache = getattr(request.app.state, "query_embedding_cache", None)
    if isinstance(existing_cache, OrderedDict):
        cache: OrderedDict[str, tuple[float, tuple[float, ...]]] = existing_cache
    else:
        cache = OrderedDict()
        request.app.state.query_embedding_cache = cache
    key = hashlib.sha256(question.encode("utf-8")).hexdigest()
    now = monotonic()
    cached = cache.get(key)
    if cached is not None:
        created_at, vector = cached
        if now - created_at <= settings.session_cache_seconds:
            cache.move_to_end(key)
            return vector
        del cache[key]
    try:
        vectors = await get_embedding_client(request).embed_texts(
            [question],
            input_type="query",
        )
    except EmbeddingServiceError as exc:
        get_logger("chat.search", settings).warning(
            "query_embedding_failed",
            error_type=type(exc).__name__,
        )
        return None
    vector = tuple(vectors[0])
    cache[key] = (now, vector)
    while len(cache) > 512:
        cache.popitem(last=False)
    return vector


def _contact_actions(request: Request) -> tuple[ContactAction, ...]:
    actions = getattr(request.app.state, "contact_actions", ())
    return tuple(actions) if isinstance(actions, tuple) else ()


def _fallback_subject(question: str) -> str:
    words = [word for word in _TOKEN.findall(question.casefold()) if word not in _SUBJECT_STOPWORDS]
    return " ".join(words[:6]) or "that question"


def _float_value(value: object) -> float:
    return float(value) if isinstance(value, int | float) else 0.0


def _record_smalltalk_gate(
    request: Request,
    status: str,
    **data: str,
) -> None:
    from app.chat.turn_record import TurnRecord

    turn_record = getattr(getattr(request, "state", None), "turn_record", None)
    if isinstance(turn_record, TurnRecord):
        turn_record.record("smalltalk_gate", {"status": status, **data})


def _record_intent_route(request: Request, route: IntentRoute) -> None:
    from app.chat.turn_record import TurnRecord

    turn_record = getattr(getattr(request, "state", None), "turn_record", None)
    if not isinstance(turn_record, TurnRecord):
        return
    settings: Settings = request.app.state.settings
    turn_record.intent_scores = route.scores or None
    turn_record.record(
        "cohere_intent",
        {
            "status": route.status,
            "provider": "cohere" if route.model is not None else None,
            "model": route.model,
            "latency_ms": route.latency_ms,
            "top_label": route.top_label,
            "intents": list(route.labels),
            "fast_path": route.fast_path,
            "reason": route.reason,
            "method": settings.cohere_intent_method,
            "thresholds": settings.cohere_intent_thresholds,
            "minimum_margin": settings.cohere_intent_min_margin,
        },
    )
