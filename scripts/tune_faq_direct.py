from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.config import Settings
from app.search.faq_direct import select_direct_faq
from app.search.hybrid import SearchHit
from pydantic import BaseModel, ConfigDict, Field

_THRESHOLDS = (0.85, 0.88, 0.90, 0.92, 0.95)
_MARGINS = (0.02, 0.05, 0.08, 0.10)


class EvaluationCase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str
    faq_score: float = Field(ge=0, le=1)
    non_faq_score: float = Field(ge=0, le=1)
    runner_up_faq_score: float = Field(ge=0, le=1)
    direct: bool
    has_answer: bool
    intent_count: int
    embeddings_available: bool
    expected_direct: bool


def synthetic_cases() -> tuple[EvaluationCase, ...]:
    cases: list[EvaluationCase] = []
    for index in range(40):
        score = 0.91 + (index % 9) * 0.01
        rival = score - 0.06 - (index % 4) * 0.01
        cases.append(_case(index, score, rival, index % 2, expected=True))
    for index in range(20):
        score = 0.80 + (index % 10) * 0.009
        cases.append(_case(40 + index, score, score - 0.08, index % 2, expected=False))
    for index in range(20):
        score = 0.92 + (index % 9) * 0.005
        rival = score - 0.01 - (index % 8) * 0.005
        cases.append(_case(60 + index, score, rival, index % 2, expected=False))
    cases.extend(
        _case(80 + index, 0.97, 0.80, index % 2, direct=False, expected=False)
        for index in range(10)
    )
    cases.extend(
        _case(90 + index, 0.97, 0.80, index % 2, has_answer=False, expected=False)
        for index in range(10)
    )
    cases.extend(
        _case(100 + index, 0.97, 0.80, index % 2, intent_count=2, expected=False)
        for index in range(10)
    )
    cases.extend(
        _case(
            110 + index,
            0.46 + (index % 10) * 0.03,
            0.35,
            index % 2,
            embeddings_available=False,
            expected=True,
        )
        for index in range(10)
    )
    cases.extend(
        _case(
            120 + index,
            0.35 + index * 0.01,
            0.20,
            index % 2,
            embeddings_available=False,
            expected=False,
        )
        for index in range(10)
    )
    return tuple(cases)


def _case(
    index: int,
    faq_score: float,
    rival_score: float,
    rival_kind: int,
    *,
    direct: bool = True,
    has_answer: bool = True,
    intent_count: int = 1,
    embeddings_available: bool = True,
    expected: bool,
) -> EvaluationCase:
    return EvaluationCase(
        case_id=f"zzdrill-{index:03d}",
        faq_score=faq_score,
        non_faq_score=rival_score if rival_kind == 0 else 0.0,
        runner_up_faq_score=rival_score if rival_kind == 1 else 0.0,
        direct=direct,
        has_answer=has_answer,
        intent_count=intent_count,
        embeddings_available=embeddings_available,
        expected_direct=expected,
    )


def _hits(case: EvaluationCase) -> list[SearchHit]:
    faq = SearchHit(
        chunk_key=f"{case.case_id}-faq",
        doc_key=f"faq:{case.case_id}",
        score=1.0,
        text=f"Q: {case.case_id}\nA: Synthetic answer.",
        vector_score=case.faq_score,
        bm25_score=case.faq_score,
        kind="faq",
        metadata={
            "faq": {
                "direct": case.direct,
                "answer": "Synthetic answer." if case.has_answer else "",
            }
        },
    )
    hits = [faq]
    if case.non_faq_score:
        hits.append(
            SearchHit(
                chunk_key=f"{case.case_id}-course",
                doc_key=f"course:{case.case_id}",
                score=0.5,
                text="Synthetic non-FAQ result.",
                vector_score=case.non_faq_score,
                bm25_score=case.non_faq_score,
                kind="course_facts",
            )
        )
    if case.runner_up_faq_score:
        hits.append(
            SearchHit(
                chunk_key=f"{case.case_id}-rival",
                doc_key=f"faq:{case.case_id}-rival",
                score=0.4,
                text="Q: Rival question\nA: Rival answer.",
                vector_score=case.runner_up_faq_score,
                bm25_score=case.runner_up_faq_score,
                kind="faq",
                metadata={"faq": {"direct": True, "answer": "Rival answer."}},
            )
        )
    return hits


def evaluate(cases: tuple[EvaluationCase, ...], threshold: float, margin: float) -> tuple[int, int]:
    settings = Settings(
        _env_file=None,
        faq_direct_sim=threshold,
        faq_direct_min_margin=margin,
    )
    false_direct = 0
    missed_direct = 0
    for case in cases:
        intents = tuple(f"intent-{index}" for index in range(case.intent_count))
        selected = select_direct_faq(
            _hits(case),
            intents,
            settings,
            embeddings_available=case.embeddings_available,
        )
        is_direct = selected is not None
        false_direct += int(is_direct and not case.expected_direct)
        missed_direct += int(not is_direct and case.expected_direct)
    return false_direct, missed_direct


def _load_cases(path: Path) -> tuple[EvaluationCase, ...]:
    cases = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"Case on line {line_number} must be a JSON object")
        cases.append(EvaluationCase.model_validate(value))
    if not cases:
        raise ValueError("The evaluation file must contain at least one case")
    return tuple(cases)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Tune FAQ direct-answer score and margin using cached labelled cases.",
        epilog=(
            "JSONL fields: case_id, faq_score, non_faq_score, runner_up_faq_score, "
            "direct, has_answer, intent_count, embeddings_available, expected_direct."
        ),
    )
    parser.add_argument(
        "--cases",
        type=Path,
        help="Optional JSONL file of cached, labelled query-to-FAQ score cases.",
    )
    args = parser.parse_args()
    cases = _load_cases(args.cases) if args.cases else synthetic_cases()
    results = [
        (*evaluate(cases, threshold, margin), threshold, margin)
        for threshold in _THRESHOLDS
        for margin in _MARGINS
    ]
    best = min(results)
    print(f"Cases: {len(cases)}")
    print("false_direct,missed_direct,faq_direct_sim,faq_direct_min_margin")
    for result in sorted(results):
        print(f"{result[0]},{result[1]},{result[2]:.2f},{result[3]:.2f}")
    print(f"Selected: FAQ_DIRECT_SIM={best[2]:.2f}, FAQ_DIRECT_MIN_MARGIN={best[3]:.2f}")


if __name__ == "__main__":
    main()
