from __future__ import annotations

from app.search.intent_eval import (
    EvaluationMessage,
    IntentMetrics,
    _choose_strategy,
    evaluate_intents,
    split_messages,
)


def test_strategy_ties_choose_the_cautious_method_before_recall() -> None:
    metrics = {
        "threshold_margin_other": IntentMetrics(1, 5, 3, 4, {}),
        "threshold_only": IntentMetrics(1, 2, 6, 7, {}),
        "top_ranked": IntentMetrics(1, 0, 8, 9, {}),
    }

    assert _choose_strategy(metrics) == "threshold_margin_other"


def test_heldout_evaluation_fits_thresholds_only_on_training_messages() -> None:
    messages = tuple(
        [EvaluationMessage(f"fee-{index}", "fee", True) for index in range(10)]
        + [EvaluationMessage(f"deadline-{index}", "other_deadline", False) for index in range(10)]
    )
    scores = {
        message.case_id: (
            {"fee": 0.8, "other_deadline": 0.1}
            if message.label == "fee"
            else {"fee": 0.1, "other_deadline": 0.9}
        )
        for message in messages
    }

    training, heldout = split_messages(messages)
    result = evaluate_intents(messages, scores)

    assert len(training) == 16
    assert len(heldout) == 4
    assert result.training_count == 16
    assert result.heldout_count == 4
    assert result.classification_accuracy == 1.0
    assert result.classification_per_intent["other_deadline"]["recall"] == 1.0
    assert result.chosen_strategy == "threshold_margin_other"
    assert result.strategy_metrics["threshold_margin_other"].wrong_fast_paths == 0
    assert result.strategy_metrics["threshold_margin_other"].missed_fast_paths == 0
    assert result.strategy_metrics["threshold_margin_other"].per_intent["fee"]["recall"] == 1.0
