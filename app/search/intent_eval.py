from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from typing import Literal

from app.search.intent import FAST_PATH_LABELS, INTENT_DEFINITIONS

Strategy = Literal["threshold_only", "top_ranked", "threshold_margin_other"]


@dataclass(frozen=True, slots=True)
class EvaluationMessage:
    case_id: str
    label: str
    course_matched: bool


@dataclass(frozen=True, slots=True)
class IntentMetrics:
    wrong_fast_paths: int
    missed_fast_paths: int
    correct_fast_paths: int
    fast_path_count: int
    per_intent: dict[str, dict[str, float | int]]


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    thresholds: dict[str, float]
    minimum_margin: float
    chosen_strategy: Strategy
    strategy_metrics: dict[Strategy, IntentMetrics]
    classification_accuracy: float
    classification_per_intent: dict[str, dict[str, float | int]]
    training_count: int
    heldout_count: int


def split_messages(
    messages: tuple[EvaluationMessage, ...],
    *,
    seed: int = 2026,
) -> tuple[tuple[EvaluationMessage, ...], tuple[EvaluationMessage, ...]]:
    grouped: dict[str, list[EvaluationMessage]] = defaultdict(list)
    for message in messages:
        grouped[message.label].append(message)
    randomizer = random.Random(seed)
    training: list[EvaluationMessage] = []
    heldout: list[EvaluationMessage] = []
    for group in grouped.values():
        shuffled = list(group)
        randomizer.shuffle(shuffled)
        heldout_count = max(1, round(len(shuffled) * 0.2))
        heldout.extend(shuffled[:heldout_count])
        training.extend(shuffled[heldout_count:])
    return tuple(training), tuple(heldout)


def evaluate_intents(
    messages: tuple[EvaluationMessage, ...],
    score_cache: dict[str, dict[str, float]],
) -> EvaluationResult:
    training, heldout = split_messages(messages)
    thresholds = _fit_thresholds(training, score_cache)
    minimum_margin = _fit_margin(training, score_cache, thresholds)
    strategies: tuple[Strategy, ...] = (
        "threshold_only",
        "top_ranked",
        "threshold_margin_other",
    )
    strategy_metrics = {
        strategy: _measure(
            heldout,
            score_cache,
            strategy,
            thresholds,
            minimum_margin,
        )
        for strategy in strategies
    }
    chosen = _choose_strategy(strategy_metrics)
    classification_accuracy, classification_per_intent = _classification_metrics(
        heldout,
        score_cache,
    )
    return EvaluationResult(
        thresholds,
        minimum_margin,
        chosen,
        strategy_metrics,
        classification_accuracy,
        classification_per_intent,
        len(training),
        len(heldout),
    )


def _choose_strategy(metrics: dict[Strategy, IntentMetrics]) -> Strategy:
    priority = {"threshold_margin_other": 0, "threshold_only": 1, "top_ranked": 2}
    return min(
        metrics,
        key=lambda strategy: (
            metrics[strategy].wrong_fast_paths,
            priority[strategy],
            -metrics[strategy].correct_fast_paths,
        ),
    )


def _fit_thresholds(
    training: tuple[EvaluationMessage, ...],
    score_cache: dict[str, dict[str, float]],
) -> dict[str, float]:
    thresholds: dict[str, float] = {}
    for label in sorted(FAST_PATH_LABELS):
        candidates = {0.0, 1.0}
        candidates.update(
            scores[label]
            for message in training
            if label in (scores := score_cache[message.case_id])
        )
        eligible = [
            message
            for message in training
            if _eligible(message, label) and _top_label(score_cache[message.case_id]) == label
        ]
        thresholds[label] = min(
            candidates,
            key=lambda threshold: _threshold_key(
                eligible,
                label,
                threshold,
                score_cache,
            ),
        )
    return thresholds


def _threshold_key(
    messages: list[EvaluationMessage],
    label: str,
    threshold: float,
    score_cache: dict[str, dict[str, float]],
) -> tuple[int, int, float]:
    wrong = 0
    correct = 0
    for message in messages:
        if score_cache[message.case_id][label] < threshold:
            continue
        if _expected_fast_path(message) and message.label == label:
            correct += 1
        else:
            wrong += 1
    return wrong, -correct, -threshold


def _fit_margin(
    training: tuple[EvaluationMessage, ...],
    score_cache: dict[str, dict[str, float]],
    thresholds: dict[str, float],
) -> float:
    candidates = {0.0, 1.0}
    for message in training:
        scores = score_cache[message.case_id]
        ranked = _rank(scores)
        if ranked and ranked[0][0] in FAST_PATH_LABELS:
            second = ranked[1][1] if len(ranked) > 1 else 0.0
            candidates.add(ranked[0][1] - second)
    return min(
        candidates,
        key=lambda margin: (
            (
                metrics := _measure(
                    training,
                    score_cache,
                    "threshold_margin_other",
                    thresholds,
                    margin,
                )
            ).wrong_fast_paths,
            -metrics.correct_fast_paths,
            -margin,
        ),
    )


def _measure(
    messages: tuple[EvaluationMessage, ...],
    score_cache: dict[str, dict[str, float]],
    strategy: Strategy,
    thresholds: dict[str, float],
    minimum_margin: float,
) -> IntentMetrics:
    true_positives = {label: 0 for label in FAST_PATH_LABELS}
    false_positives = {label: 0 for label in FAST_PATH_LABELS}
    false_negatives = {label: 0 for label in FAST_PATH_LABELS}
    wrong = 0
    missed = 0
    correct = 0
    fast_count = 0
    for message in messages:
        scores = score_cache[message.case_id]
        predicted = _predict(scores, message, strategy, thresholds, minimum_margin)
        expected = _expected_fast_path(message)
        if predicted is not None:
            fast_count += 1
            if not expected or predicted != message.label:
                wrong += 1
                false_positives[predicted] += 1
            else:
                correct += 1
                true_positives[predicted] += 1
        if expected and predicted != message.label:
            missed += 1
            false_negatives[message.label] += 1
    per_intent: dict[str, dict[str, float | int]] = {}
    for label in sorted(FAST_PATH_LABELS):
        tp = true_positives[label]
        fp = false_positives[label]
        fn = false_negatives[label]
        per_intent[label] = {
            "precision": tp / (tp + fp) if tp + fp else 0.0,
            "recall": tp / (tp + fn) if tp + fn else 0.0,
            "true_positive": tp,
            "false_positive": fp,
            "false_negative": fn,
        }
    return IntentMetrics(wrong, missed, correct, fast_count, per_intent)


def _predict(
    scores: dict[str, float],
    message: EvaluationMessage,
    strategy: Strategy,
    thresholds: dict[str, float],
    minimum_margin: float,
) -> str | None:
    ranked = _rank(scores)
    if not ranked:
        return None
    top_label, top_score = ranked[0]
    if top_label not in FAST_PATH_LABELS or not _eligible(message, top_label):
        return None
    if strategy == "top_ranked":
        return top_label
    if top_score < thresholds[top_label]:
        return None
    if strategy == "threshold_only":
        return top_label
    confident_fast_labels = [
        label
        for label in FAST_PATH_LABELS
        if label in scores and scores[label] >= thresholds[label]
    ]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0
    if len(confident_fast_labels) != 1 or top_score - second_score < minimum_margin:
        return None
    return top_label


def _eligible(message: EvaluationMessage, label: str) -> bool:
    return label == "contact" or message.course_matched


def _expected_fast_path(message: EvaluationMessage) -> bool:
    return message.label in FAST_PATH_LABELS and _eligible(message, message.label)


def _top_label(scores: dict[str, float]) -> str | None:
    ranked = _rank(scores)
    return ranked[0][0] if ranked else None


def _classification_metrics(
    messages: tuple[EvaluationMessage, ...],
    score_cache: dict[str, dict[str, float]],
) -> tuple[float, dict[str, dict[str, float | int]]]:
    labels = tuple(definition.label for definition in INTENT_DEFINITIONS)
    true_positives = {label: 0 for label in labels}
    false_positives = {label: 0 for label in labels}
    false_negatives = {label: 0 for label in labels}
    correct = 0
    for message in messages:
        predicted = _top_label(score_cache[message.case_id])
        if predicted == message.label:
            true_positives[message.label] += 1
            correct += 1
        else:
            false_negatives[message.label] += 1
            if predicted in false_positives:
                false_positives[predicted] += 1
    per_intent: dict[str, dict[str, float | int]] = {}
    for label in labels:
        tp = true_positives[label]
        fp = false_positives[label]
        fn = false_negatives[label]
        per_intent[label] = {
            "precision": tp / (tp + fp) if tp + fp else 0.0,
            "recall": tp / (tp + fn) if tp + fn else 0.0,
            "true_positive": tp,
            "false_positive": fp,
            "false_negative": fn,
        }
    accuracy = correct / len(messages) if messages else 0.0
    return accuracy, per_intent


def _rank(scores: dict[str, float]) -> list[tuple[str, float]]:
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))
