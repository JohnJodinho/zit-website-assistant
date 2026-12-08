from __future__ import annotations

from app.chat.prompt import build_prompt
from app.config import Settings
from app.search.faq_direct import select_direct_faq
from app.search.hybrid import SearchHit
from scripts.tune_faq_direct import evaluate, synthetic_cases


def _hit(
    key: str,
    *,
    kind: str = "faq",
    score: float,
    direct: bool = True,
    answer: str = "Stored official answer.",
) -> SearchHit:
    metadata = {"faq": {"direct": direct, "answer": answer}} if kind == "faq" else {}
    return SearchHit(
        chunk_key=key,
        doc_key=f"{kind}:{key}",
        score=1.0,
        text=f"Q: {key}\nA: {answer}",
        vector_score=score,
        bm25_score=score,
        kind=kind,
        metadata=metadata,
    )


def _select(
    hits: list[SearchHit],
    *,
    intents: tuple[str, ...] = ("other_general",),
    embeddings_available: bool = True,
) -> SearchHit | None:
    return select_direct_faq(
        hits,
        intents,
        Settings(_env_file=None, faq_direct_sim=0.90, faq_direct_min_margin=0.05),
        embeddings_available=embeddings_available,
    )


def test_direct_faq_accepts_exact_score_and_margin_boundaries() -> None:
    faq = _hit("zzdrill-strong", score=0.90)
    rival = _hit("zzdrill-rival", kind="course_facts", score=0.85)

    assert _select([faq, rival]) is faq


def test_direct_faq_rejects_a_score_below_threshold() -> None:
    faq = _hit("zzdrill-below", score=0.899)

    assert _select([faq]) is None


def test_direct_faq_rejects_close_non_faq_and_faq_competitors() -> None:
    faq = _hit("zzdrill-candidate", score=0.96)
    non_faq = _hit("zzdrill-course", kind="course_facts", score=0.92)
    rival_faq = _hit("zzdrill-rival", score=0.92)

    assert _select([faq, non_faq]) is None
    assert _select([faq, rival_faq]) is None


def test_direct_faq_requires_direct_flag_answer_and_one_intent() -> None:
    weak_faq = _hit("zzdrill-not-direct", score=0.99, direct=False)
    missing_answer = _hit("zzdrill-no-answer", score=0.99, answer=" ")
    strong_faq = _hit("zzdrill-mixed", score=0.99)

    assert _select([weak_faq]) is None
    assert _select([missing_answer]) is None
    assert _select([strong_faq], intents=("apply", "fee")) is None


def test_direct_faq_uses_the_degraded_bm25_floor_without_embeddings() -> None:
    faq = _hit("zzdrill-degraded", score=0.45)

    assert _select([faq], embeddings_available=False) is faq
    assert (
        _select(
            [_hit("zzdrill-degraded-below", score=0.449)],
            embeddings_available=False,
        )
        is None
    )


def test_answer_prompt_labels_faqs_and_caps_sources_at_three() -> None:
    hits = [
        _hit(f"zzdrill-source-{index}", kind="faq" if index == 1 else "course_facts", score=0.9)
        for index in range(4)
    ]

    prompt = build_prompt("zzdrill question", hits, [])

    assert "[Official FAQ answer: zzdrill-source-1]" in prompt
    assert "zzdrill-source-3" not in prompt


def test_synthetic_faq_threshold_evaluation_selects_the_approved_start_values() -> None:
    false_direct, missed_direct = evaluate(synthetic_cases(), 0.90, 0.05)

    assert false_direct == 0
    assert missed_direct == 0
