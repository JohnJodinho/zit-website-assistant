from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.search.intent import INTENT_DEFINITIONS
from app.search.intent_eval import EvaluationMessage, IntentMetrics, evaluate_intents

_DATASET = Path(__file__).with_name("intent_eval_messages.json")
_SCORES = Path(__file__).with_name("intent_eval_scores.json")
_SAMPLE_MESSAGES = {
    "How much is the data analytics course?",
    "Hello, how can I apply for Physics and what's the fee? Also what CS courses do you have?",
    "When does registration close for the next cohort?",
}


def _read_dataset(path: Path) -> tuple[EvaluationMessage, ...]:
    data: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("The evaluation dataset must be a JSON list.")
    messages: list[EvaluationMessage] = []
    texts: set[str] = set()
    for row in data:
        if (
            not isinstance(row, list)
            or len(row) != 4
            or not isinstance(row[0], str)
            or not isinstance(row[1], str)
            or not isinstance(row[2], bool)
            or not isinstance(row[3], str)
        ):
            raise ValueError("Every dataset row must contain id, label, course-match, and message.")
        if row[3] in texts:
            raise ValueError("The evaluation dataset contains a duplicate message.")
        texts.add(row[3])
        messages.append(EvaluationMessage(row[0], row[1], row[2]))
    if not 100 <= len(messages) <= 120:
        raise ValueError("The evaluation set must contain 100 to 120 messages.")
    if not _SAMPLE_MESSAGES.issubset(texts):
        raise ValueError(
            "The evaluation set must include all three owner-provided sample messages."
        )
    valid_labels = {definition.label for definition in INTENT_DEFINITIONS}
    if any(message.label not in valid_labels for message in messages):
        raise ValueError("The evaluation dataset contains an unknown intent label.")
    return tuple(messages)


def _read_scores(
    path: Path, messages: tuple[EvaluationMessage, ...]
) -> dict[str, dict[str, float]]:
    data: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("scores"), dict):
        raise ValueError("The score cache is missing its scores object.")
    raw_scores = data["scores"]
    expected_labels = {definition.label for definition in INTENT_DEFINITIONS}
    parsed: dict[str, dict[str, float]] = {}
    for message in messages:
        values = raw_scores.get(message.case_id)
        if not isinstance(values, dict) or set(values) != expected_labels:
            raise ValueError(f"Cached scores are missing or incomplete for {message.case_id}.")
        parsed_values: dict[str, float] = {}
        for label, score in values.items():
            if not isinstance(score, int | float) or isinstance(score, bool) or not 0 <= score <= 1:
                raise ValueError(f"Invalid cached score for {message.case_id}/{label}.")
            parsed_values[label] = float(score)
        parsed[message.case_id] = parsed_values
    return parsed


def _metrics_data(metrics: IntentMetrics) -> dict[str, object]:
    return {
        "wrong_fast_paths": metrics.wrong_fast_paths,
        "missed_fast_paths": metrics.missed_fast_paths,
        "correct_fast_paths": metrics.correct_fast_paths,
        "fast_path_count": metrics.fast_path_count,
        "per_intent": metrics.per_intent,
    }


def main() -> int:
    try:
        messages = _read_dataset(_DATASET)
        scores = _read_scores(_SCORES, messages)
        result = evaluate_intents(messages, scores)
    except (OSError, ValueError) as exc:
        print(f"Intent evaluation stopped: {exc}", file=sys.stderr)
        return 1
    output = {
        "dataset_size": len(messages),
        "training_size": result.training_count,
        "heldout_size": result.heldout_count,
        "chosen_strategy": result.chosen_strategy,
        "thresholds": result.thresholds,
        "minimum_margin": result.minimum_margin,
        "top_label_classification": {
            "accuracy": result.classification_accuracy,
            "per_intent": result.classification_per_intent,
        },
        "heldout_metrics": {
            strategy: _metrics_data(metrics)
            for strategy, metrics in result.strategy_metrics.items()
        },
    }
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
