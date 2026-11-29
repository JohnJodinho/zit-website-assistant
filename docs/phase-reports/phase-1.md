# Phase 1 report: request traces and chat-turn records

## What changed

Phase 1 adds a reliable record of each HTTP request and each chat turn. The
assistant still chooses and writes answers the same way as before; this phase
does not change answer selection.

Every HTTP request now gets a trace ID before the request reaches CORS or route
handling. The response includes that ID as `X-Request-ID`. Traces classify
requests as chat, session, config, feedback, client event, health, admin, or
other. Errors before a route runs are recorded too. The request span stores the
exact HTTP status code, while the trace stores whether it succeeded and its
error code. See [`app/api/middleware.py:22`](../../app/api/middleware.py#L22),
[`app/api/middleware.py:27`](../../app/api/middleware.py#L27), and
[`app/obs/writer.py:251`](../../app/obs/writer.py#L251).

When a valid chat request starts streaming, the backend creates one turn record
linked to the trace and session. It captures the visitor's message, the
currently prepared message, planning and search results, approved links,
provider/model usage, completion state, answer text, and pipeline stages as
they happen. Stages that are not implemented yet are clearly marked
`not_run`. The stream saves the record in a fresh database session in its
`finally` block, so closing the stream still leaves an `interrupted` record.
See [`app/chat/turn_record.py:39`](../../app/chat/turn_record.py#L39),
[`app/chat/turn_record.py:72`](../../app/chat/turn_record.py#L72),
[`app/chat/turn_record.py:144`](../../app/chat/turn_record.py#L144),
[`app/chat/turn_record.py:211`](../../app/chat/turn_record.py#L211), and
[`app/api/public/chat.py:125`](../../app/api/public/chat.py#L125).

Feedback is now attached to the same turn record as its trace. Visitors can
choose thumbs up or thumbs down, then optionally add a comment of up to 500
characters. The existing admin trace-detail response includes the turn fields.
See [`app/api/public/chat.py:216`](../../app/api/public/chat.py#L216),
[`app/api/admin/routes.py:135`](../../app/api/admin/routes.py#L135),
[`widget/src/components/FeedbackButtons.tsx:10`](../../widget/src/components/FeedbackButtons.tsx#L10),
and [`widget/src/App.tsx:322`](../../widget/src/App.tsx#L322).

Raw and prepared message text is erased after 30 days; other operational turn
details remain. Both message fields are cleared so the prepared text cannot
keep a second copy of the original message. Request traces and turn records
contain no raw or HMAC-hashed IP address. Existing session IP handling was not
changed, as agreed for Phase 1; it remains for the later privacy phase. See
[`app/ops.py:16`](../../app/ops.py#L16) and
[`tests/test_chat_turn_record.py:111`](../../tests/test_chat_turn_record.py#L111).

The database change is additive: migration `0004_chat_turn_records` creates
the new table and its indexes, and its downgrade removes only those new
objects. Upgrade and downgrade SQL were checked offline. This migration was
not applied to the live production database.

## What visitors will notice

- The assistant's answers and answer selection are unchanged.
- After rating an answer, a visitor can send an optional short comment.
- Feedback is saved with the matching chat turn.
- No IP address or IP hash is added to request traces or turn records.

## Changed code and functions

- [`app/api/middleware.py:22`](../../app/api/middleware.py#L22) —
  `RequestTraceMiddleware` wraps CORS and routing, attaches request IDs, and
  records status and errors, including pre-route failures.
- [`app/obs/writer.py:251`](../../app/obs/writer.py#L251) —
  `route_category_for_path` assigns the new trace categories.
- [`app/chat/turn_record.py:39`](../../app/chat/turn_record.py#L39) —
  `TurnRecord` collects turn data; `record_plan`, `record_generation`, and
  `observe_event` capture pipeline results.
- [`app/api/public/chat.py:125`](../../app/api/public/chat.py#L125) —
  `chat_stream` creates the turn record, observes stream events, and persists
  it even when the stream closes early. `feedback` at
  [`app/api/public/chat.py:216`](../../app/api/public/chat.py#L216) updates
  feedback on that same turn.
- [`app/chat/streaming.py:328`](../../app/chat/streaming.py#L328) and
  [`app/chat/streaming.py:382`](../../app/chat/streaming.py#L382) —
  record failed model attempts and successful/partial model usage.
- [`app/db/models.py:110`](../../app/db/models.py#L110) and
  [`app/db/migrations/versions/0004_chat_turn_records.py:11`](../../app/db/migrations/versions/0004_chat_turn_records.py#L11) —
  define the additive turn-record table and migration.
- [`app/ops.py:16`](../../app/ops.py#L16) —
  clears both message fields after the selected retention period.
- [`app/api/admin/routes.py:135`](../../app/api/admin/routes.py#L135) —
  adds turn data to the existing trace-detail response.
- [`widget/src/components/FeedbackButtons.tsx:10`](../../widget/src/components/FeedbackButtons.tsx#L10) —
  adds the optional comment form and character limit; the API client sends the
  comment to the backend.
- [`API_CONTRACT.md:91`](../../API_CONTRACT.md#L91) —
  documents the feedback comment and message-retention behavior.

## Verification

- Focused Phase 1 backend tests: **41 passed**.
- Safe backend regression suite: **141 passed**, with one warning
  about a duplicate path in `tests/test_content_archive.py`.
- The shared-database admin integration test was intentionally not run. The
  configured database is remote, and application startup in that test can
  change live ingestion-run records. John accepted this safety-based exclusion.
- Backend Ruff checks and formatting checks: **passed**.
- Backend mypy: **passed** for all 82 application source files.
- Widget `npm run verify`: **passed**. This includes strict TypeScript,
  linting, styles, 38 widget tests, secret scan, production build, size checks,
  and mock-code exclusion. ESLint printed its existing jsx-ast-utils warning
  but passed.
- Migration upgrade and downgrade SQL: **passed offline**; no database was
  written to during verification.

## Settings, limits, and known limits

- No environment settings were added or removed.
- Feedback comments are limited to 500 characters.
- Raw and prepared message text is retained for 30 days, then erased.
- The new migration still needs to be applied before the live database can
  store turn records. It was not applied here.
- The Cohere intent gate, message rewriter, and later pipeline stages remain
  marked `not_run` until their planned phases implement them.
- Existing session IP handling is outside this phase and was deliberately left
  unchanged.

## What John can try

1. After the migration is deployed to the database used by the local backend,
   start the backend and widget as usual and send a chat message.
2. Rate the completed answer with either thumb, enter a short optional comment,
   and submit it. The widget should show its confirmation.
3. If you have existing admin trace access, open the response's trace ID and
   confirm that the turn, answer, and feedback appear together.
4. Close a stream before it completes and confirm that the turn is marked
   `interrupted`, not lost.

## Exit checklist

- Request traces include route category, success/error state, and error code,
  including validation, authentication, CORS, not-found, and server failures.
- Normal and interrupted chat turns are recorded; fallback and model-failure
  results are covered by tests.
- Feedback updates the correct turn.
- Message-text retention and offline migration upgrade/downgrade are tested.
- Automated checks pass, except for the intentionally excluded live-database
  integration test described above.
- Phase report written. **Waiting for John's approval before Phase 2.**
