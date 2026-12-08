from __future__ import annotations

from app.config import Settings
from app.search.hybrid import SearchHit


def select_direct_faq(
    hits: list[SearchHit],
    intents: tuple[str, ...],
    settings: Settings,
    *,
    embeddings_available: bool,
) -> SearchHit | None:
    if len(intents) != 1:
        return None

    faq_hits = [hit for hit in hits if hit.kind == "faq"]
    if not faq_hits:
        return None
    faq_hits.sort(key=lambda hit: _score(hit, embeddings_available), reverse=True)
    candidate = faq_hits[0]
    score = _score(candidate, embeddings_available)
    faq_metadata = _faq_metadata(candidate)
    if faq_metadata.get("direct") is not True or not _has_answer(faq_metadata):
        return None

    minimum_score = (
        settings.faq_direct_sim if embeddings_available else settings.gate_bm25_min_degraded
    )
    if score < minimum_score:
        return None

    non_faq_scores = [_score(hit, embeddings_available) for hit in hits if hit.kind != "faq"]
    faq_scores = [_score(hit, embeddings_available) for hit in faq_hits[1:]]
    for rival_score in (max(non_faq_scores, default=0.0), max(faq_scores, default=0.0)):
        if score - rival_score < settings.faq_direct_min_margin:
            return None
    return candidate


def faq_answer(hit: SearchHit) -> str | None:
    value = _faq_metadata(hit).get("answer")
    return value.strip() if isinstance(value, str) and value.strip() else None


def _score(hit: SearchHit, embeddings_available: bool) -> float:
    return hit.vector_score if embeddings_available else hit.bm25_score


def _faq_metadata(hit: SearchHit) -> dict[str, object]:
    metadata = hit.metadata
    faq = metadata.get("faq") if metadata is not None else None
    return faq if isinstance(faq, dict) else {}


def _has_answer(metadata: dict[str, object]) -> bool:
    answer = metadata.get("answer")
    return isinstance(answer, str) and bool(answer.strip())
