from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.config import Settings
from app.db.session import create_database_engine, create_session_factory
from app.search.cohere_client import CohereIntentClient, CohereIntentError
from app.search.cohere_usage import reserve_cohere_call
from app.search.intent import INTENT_DEFINITIONS

_DATASET = Path(__file__).with_name("intent_eval_messages.json")
_SCORES = Path(__file__).with_name("intent_eval_scores.json")
_PHASE_CALL_LIMIT = 130
_MIN_SECONDS_BETWEEN_CALLS = 6.1


def _read_dataset(path: Path) -> list[tuple[str, str, bool, str]]:
    data: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("The evaluation dataset must be a JSON list.")
    records: list[tuple[str, str, bool, str]] = []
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
        records.append((row[0], row[1], row[2], row[3]))
    if not 100 <= len(records) <= 120:
        raise ValueError("The evaluation set must contain 100 to 120 messages.")
    if len({record[0] for record in records}) != len(records):
        raise ValueError("The evaluation set contains duplicate IDs.")
    return records


def _read_cache(path: Path) -> tuple[dict[str, dict[str, float]], int]:
    if not path.exists():
        return {}, 0
    data: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("The score cache must contain an object.")
    cached = data.get("scores")
    phase_calls = data.get("phase_calls", 0)
    if not isinstance(cached, dict) or not isinstance(phase_calls, int):
        raise ValueError("The score cache has an invalid shape.")
    parsed: dict[str, dict[str, float]] = {}
    for case_id, values in cached.items():
        if not isinstance(case_id, str) or not isinstance(values, dict):
            raise ValueError("The score cache contains an invalid entry.")
        parsed_values: dict[str, float] = {}
        for label, score in values.items():
            if (
                not isinstance(label, str)
                or not isinstance(score, int | float)
                or isinstance(score, bool)
                or not 0 <= score <= 1
            ):
                raise ValueError("The score cache contains an invalid score.")
            parsed_values[label] = float(score)
        parsed[case_id] = parsed_values
    return parsed, phase_calls


def _write_cache(
    path: Path,
    scores: dict[str, dict[str, float]],
    phase_calls: int,
) -> None:
    temporary_path = path.with_suffix(".tmp")
    temporary_path.write_text(
        json.dumps({"phase_calls": phase_calls, "scores": scores}, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(path)


async def score_missing(dataset_path: Path, cache_path: Path) -> int:
    settings = Settings()
    if settings.cohere_api_key is None or not settings.cohere_api_key.get_secret_value().strip():
        raise RuntimeError("Set COHERE_API_KEY in .env before running the live evaluation.")
    records = _read_dataset(dataset_path)
    scores, phase_calls = _read_cache(cache_path)
    record_ids = {record[0] for record in records}
    if not set(scores).issubset(record_ids):
        raise ValueError("The score cache contains IDs not present in the dataset.")
    missing = [record for record in records if record[0] not in scores]
    if phase_calls + len(missing) > _PHASE_CALL_LIMIT:
        raise RuntimeError("The remaining Phase 4 call budget cannot score this dataset.")
    engine = create_database_engine(settings)
    if engine is None:
        raise RuntimeError("Set DATABASE_URL in .env to use the shared Cohere usage counter.")
    session_factory = create_session_factory(engine)
    client = CohereIntentClient(
        settings.cohere_api_key.get_secret_value(),
        settings.cohere_api_base_url,
        settings.cohere_rerank_model,
        settings.cohere_timeout_seconds,
    )
    expected_labels = {definition.label for definition in INTENT_DEFINITIONS}
    calls_made = 0
    last_call_started: float | None = None
    try:
        for case_id, _, _, message in missing:
            if last_call_started is not None:
                delay = _MIN_SECONDS_BETWEEN_CALLS - (monotonic() - last_call_started)
                if delay > 0:
                    await asyncio.sleep(delay)
            reservation = await reserve_cohere_call(session_factory, settings=settings)
            if not reservation.allowed and reservation.status == "minute_limit":
                await asyncio.sleep(61)
                reservation = await reserve_cohere_call(session_factory, settings=settings)
            if not reservation.allowed:
                raise RuntimeError(f"Shared Cohere allowance unavailable: {reservation.status}.")
            if reservation.calls_used is not None and reservation.calls_used > 1000:
                raise RuntimeError("The shared monthly Cohere allowance is exhausted.")
            if phase_calls >= _PHASE_CALL_LIMIT:
                raise RuntimeError("The Phase 4 live-call budget is exhausted.")
            if reservation.calls_used is not None and reservation.calls_used > 150:
                raise RuntimeError("The Phase 4 live-call cap would be exceeded.")
            last_call_started = monotonic()
            try:
                result = await client.score(message)
            except CohereIntentError as exc:
                raise RuntimeError(f"Cohere scoring failed for {case_id}: {exc}") from exc
            if set(result) != expected_labels:
                raise RuntimeError(f"Cohere returned an incomplete label set for {case_id}.")
            scores[case_id] = result
            phase_calls += 1
            calls_made += 1
            _write_cache(cache_path, scores, phase_calls)
        return calls_made
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Score the Phase 4 labeled intent set once.")
    parser.add_argument("--dataset", type=Path, default=_DATASET)
    parser.add_argument("--cache", type=Path, default=_SCORES)
    args = parser.parse_args()
    try:
        calls_made = asyncio.run(score_missing(args.dataset, args.cache))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Intent scoring stopped: {exc}", file=sys.stderr)
        return 1
    print(f"New Cohere calls: {calls_made}")
    print(f"Scores cached in: {args.cache}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
