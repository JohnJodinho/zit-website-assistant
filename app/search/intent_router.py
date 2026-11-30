from __future__ import annotations

from dataclasses import dataclass
from time import monotonic
from typing import Literal

from fastapi import Request

from app.config import Settings
from app.obs.logging import get_logger
from app.search.cohere_client import CohereIntentClient, CohereIntentError, IntentScorer
from app.search.cohere_usage import reserve_cohere_call
from app.search.intent import FAST_PATH_LABELS

IntentRouteMethod = Literal["threshold_only", "top_ranked", "threshold_margin_other"]


@dataclass(frozen=True, slots=True)
class IntentRoute:
    labels: tuple[str, ...]
    top_label: str | None
    scores: dict[str, float]
    fast_path: bool
    reason: str
    status: str
    model: str | None
    latency_ms: int


def choose_route(
    scores: dict[str, float],
    thresholds: dict[str, float],
    minimum_margin: float,
    method: IntentRouteMethod = "threshold_margin_other",
) -> IntentRoute:
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    if not ranked:
        return IntentRoute((), None, {}, False, "no_scores", "unavailable", None, 0)
    top_label, top_score = ranked[0]
    runner_up_score = ranked[1][1] if len(ranked) > 1 else 0.0
    labels = [top_label]
    if top_score - runner_up_score < minimum_margin and len(ranked) > 1:
        labels.append(ranked[1][0])

    if top_label not in FAST_PATH_LABELS:
        reason = "top_label_is_search_only"
    elif method == "top_ranked":
        return IntentRoute(
            tuple(labels),
            top_label,
            scores,
            True,
            "top_ranked_fast_label",
            "scored",
            None,
            0,
        )
    elif top_label not in thresholds:
        reason = "threshold_missing"
    elif top_score < thresholds[top_label]:
        reason = "below_intent_threshold"
    elif method == "threshold_only":
        return IntentRoute(
            tuple(labels),
            top_label,
            scores,
            True,
            "above_intent_threshold",
            "scored",
            None,
            0,
        )
    else:
        confident_fast_labels = [
            label
            for label in FAST_PATH_LABELS
            if label in scores and scores[label] >= thresholds.get(label, 1.0)
        ]
        if len(confident_fast_labels) != 1:
            reason = "multiple_fast_intents"
        elif top_score - runner_up_score < minimum_margin:
            reason = "insufficient_margin"
        else:
            reason = "confident_fast_intent"
            return IntentRoute(
                tuple(labels),
                top_label,
                scores,
                True,
                reason,
                "scored",
                None,
                0,
            )
    return IntentRoute(tuple(labels), top_label, scores, False, reason, "scored", None, 0)


async def classify_message(request: Request, message: str) -> IntentRoute:
    settings: Settings = request.app.state.settings
    if getattr(request.app.state, "skip_intent_classifier", False):
        return IntentRoute((), None, {}, False, "diagnostic_skip", "skipped", None, 0)
    api_key = settings.cohere_api_key
    if api_key is None or not api_key.get_secret_value().strip():
        return IntentRoute((), None, {}, False, "api_key_missing", "unavailable", None, 0)

    session_factory = getattr(request.app.state, "session_factory", None)
    reservation = await reserve_cohere_call(session_factory, settings=settings)
    if not reservation.allowed:
        get_logger("search.cohere", settings).warning(
            "cohere_intent_skipped",
            reason=reservation.status,
            calls_used=reservation.calls_used,
        )
        return IntentRoute(
            (),
            None,
            {},
            False,
            reservation.status,
            "unavailable",
            settings.cohere_rerank_model,
            0,
        )

    started = monotonic()
    client: IntentScorer = CohereIntentClient(
        api_key.get_secret_value(),
        settings.cohere_api_base_url,
        settings.cohere_rerank_model,
        settings.cohere_timeout_seconds,
    )
    try:
        scores = await client.score(message)
    except CohereIntentError as exc:
        error_code = str(exc)
        get_logger("search.cohere", settings).warning(
            "cohere_intent_failed",
            error_code=error_code,
        )
        return IntentRoute(
            (),
            None,
            {},
            False,
            error_code,
            "failed",
            settings.cohere_rerank_model,
            _elapsed_ms(started),
        )

    result = choose_route(
        scores,
        settings.cohere_intent_thresholds,
        settings.cohere_intent_min_margin,
        settings.cohere_intent_method,
    )
    return IntentRoute(
        result.labels,
        result.top_label,
        result.scores,
        result.fast_path,
        result.reason,
        result.status,
        settings.cohere_rerank_model,
        _elapsed_ms(started),
    )


def _elapsed_ms(started: float) -> int:
    return max(0, int((monotonic() - started) * 1000))
