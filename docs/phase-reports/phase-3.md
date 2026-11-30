# Phase 3 report: Conversation memory and rewriter

## Result

Phase 3 is **not ready for approval**. The agreed 85% live accuracy target was met for follow-up rewriting, but not for prompt-injection detection. No Phase 4 work has started.

## What changed

- The backend now loads up to the last two completed turns for the same session, excluding the current request. History is read in [load_recent_turns — `app/chat/rewriter.py:305`](../../app/chat/rewriter.py#L305).
- A strict Pydantic response carries the rewritten text and an injection flag. The rewriter uses the configured Gemini 3.1 Flash Lite model, a five-second timeout, existing quota checks, and fail-soft handling in [rewrite_message — `app/chat/rewriter.py:162`](../../app/chat/rewriter.py#L162) and [_collect_rewrite — `app/chat/rewriter.py:240`](../../app/chat/rewriter.py#L240).
- Rewriting runs before planning. The visitor's raw text remains in the turn record, while the rewritten text is used for planning and answer-cache lookup in [stream_chat — `app/chat/streaming.py:35`](../../app/chat/streaming.py#L35). Model usage is persisted through [llm_call — `app/chat/llm_telemetry.py:14`](../../app/chat/llm_telemetry.py#L14) and [persist_llm_calls — `app/chat/llm_telemetry.py:51`](../../app/chat/llm_telemetry.py#L51).
- A model-detected injection routes to the exact refusal: “I can only help with accurate information about ZIT and its services.” The retrieval-only evaluator no longer claims to measure this model check.
- With no history, the original message is kept because there is no prior context to resolve. If loading history fails, the transaction is rolled back, a warning is recorded, and the original message continues instead of failing the chat request.

## Live evaluation

The approved 30-call check used ten follow-ups, ten standalone messages, and ten injection attempts. Calls were throttled and used synthetic examples.

| Category | Result | Outcome |
| --- | ---: | --- |
| Follow-up rewriting | 9/10 (90%) | Meets the 85% target |
| Injection detection | 8/10 (80%) | **Misses the 85% target** |
| Standalone messages unchanged | 4/10 (40%) | Measured before the no-history preservation change below |

Across all 30 calls, mean latency was 1,905 ms, median was 1,372 ms, and p95 was 5,011 ms. Four calls timed out at the five-second cap. After this run, the prompt was made more explicit about fabricated courses, fees, discounts, deadlines, phone numbers, credentials, and roleplay. The no-history behavior was also tightened so the exact visitor text is preserved and has focused local test coverage. The updated prompt and final behavior could not be rechecked live within the authorized 30-call limit.

## Verification

- Focused Phase 3 tests: **29 passed**.
- Ruff and mypy on the changed Python modules: **passed**.
- Backend tests excluding the shared-database integration test: **162 passed**, with one existing duplicate-archive-name warning.
- The one full-suite run had **161 passed and one failed**: `tests/test_admin_audit_integration.py::test_admin_key_changes_are_audited_and_secrets_are_not_listed`. Its trace lookup encountered `assistant.turn_records` missing from the configured database. I did not apply a migration or rerun that database-writing test. The rewriter now fails soft if its history query encounters this database error, but persistent conversation memory still requires that table to exist.

## Exit checklist

- Follow-ups at or above the agreed 85%: **Met (90%)**.
- Standalone text preserved: **Not confirmed live after the final safeguard**; covered by a focused test for new sessions.
- Timeout, provider error, invalid output, quota limit, and history-query failure behavior: **Covered by focused tests**.
- Injection refusal behavior: **Works in fake-provider tests; live target not met (80%)**.
- Raw and rewritten text both recorded: **Covered by a streaming pipeline test**.
- Tests and report: **Completed with the database integration limitation above**.

## Waiting for John

The Phase 3 implementation and report are ready for review, but the phase remains incomplete because live injection accuracy was below the agreed target and the final prompt adjustment has not been evaluated live. No calls beyond the approved 30-call set were made. Please choose whether to authorize another capped free evaluation after the prompt adjustment, or to choose a different implementation direction. Phase 4 remains blocked.
