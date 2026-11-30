# Phase 2 report: input safety and browser sessions

## What changed

Visitors now see an approved privacy notice on first use and a reminder beside
the message box. It says messages go to third-party AI services and are kept
for review for up to 30 days. The browser checks for common personal details
and marks matches with a red strike-through overlay; it leaves the message
unchanged. If something is detected, the visitor must confirm before sending.
Names and addresses are best-effort checks, not guarantees. The backend no
longer masks message text.

The message box limits typing and pasted text to 500 characters and displays
a character count as the visitor approaches the limit.

Sessions now expire after 30 minutes without activity and no later than four
hours after creation. Activity extends the idle deadline, but never the
four-hour maximum. The widget warns during the final two minutes. At expiry,
the open widget clears the chat and starts a replacement session; it does not
replay the visitor's last message.

The browser saves at most 10 complete message bubbles and 6,000 characters in
`localStorage`, under a key tied to the session ID. Older bubbles are dropped
first. A single bubble larger than the total limit is not saved. History is
cleared for a new chat or expired session, and expired saved history is
cleaned the next time the widget starts. If browser storage is blocked, the
widget continues without saved history and reports that limitation.

There is no IP-based tracking or rate limiting on the public chat path. The
defaults are 10 session-bound requests per minute and 30 new sessions per
minute for the app. Production settings require Turnstile; the session token
remains the way to resume a session. The public API now returns the session
ID and both expiry times needed by the widget.

## What visitors will notice

- A privacy notice appears before the first message and remains summarized by
  the composer.
- If the widget detects possible personal information, the visitor sees the
  marked text and must check a confirmation box before sending.
- Messages longer than 500 characters are capped, including pasted text.
- Near expiry, the visitor sees a countdown; expiry clears the conversation
  and prepares a fresh session.
- Recent messages can return when the widget is reopened in the same session.

## Changed code and functions

- [`app/api/public/chat.py:59`](../../app/api/public/chat.py#L59) — `public_config`
  supplies the privacy notice. `create_session` at
  [`app/api/public/chat.py:73`](../../app/api/public/chat.py#L73) verifies
  Turnstile when enabled, applies the app-wide session-creation limit, and
  returns the session ID and expiry deadlines. `chat_stream` at
  [`app/api/public/chat.py:134`](../../app/api/public/chat.py#L134) applies a
  session-keyed limit and passes the original message to the pipeline.
  `feedback` at [`app/api/public/chat.py:214`](../../app/api/public/chat.py#L214)
  and client events use the same per-session limit.
- [`app/chat/session_store.py:28`](../../app/chat/session_store.py#L28) —
  `create_session_record` creates sessions without an IP hash.
  `find_session` at [`app/chat/session_store.py:59`](../../app/chat/session_store.py#L59)
  refreshes idle expiry up to the maximum age.
- [`app/config.py:70`](../../app/config.py#L70) — session lifetime and rate
  defaults. `validate_settings` at [`app/config.py:90`](../../app/config.py#L90)
  validates the limits, and production validation at
  [`app/config.py:99`](../../app/config.py#L99) requires Turnstile.
- [`widget/src/state/pii.ts:17`](../../widget/src/state/pii.ts#L17) —
  `getSensitiveRanges` finds best-effort matches; `limitMessageLength` at
  [`widget/src/state/pii.ts:38`](../../widget/src/state/pii.ts#L38) enforces
  the message cap. `Composer` at
  [`widget/src/components/Composer.tsx:21`](../../widget/src/components/Composer.tsx#L21)
  displays the unchanged text with the overlay and gates sending on visible
  confirmation.
- [`widget/src/state/session.ts:8`](../../widget/src/state/session.ts#L8) —
  `SessionManager` restores, renews and clears session data.
  `watchSessionExpiration` at
  [`widget/src/state/session.ts:90`](../../widget/src/state/session.ts#L90)
  drives the countdown. `useSessionLifecycle` at
  [`widget/src/state/useSessionLifecycle.ts:24`](../../widget/src/state/useSessionLifecycle.ts#L24)
  clears an expired chat and requests a replacement session.
- [`widget/src/state/history.ts:22`](../../widget/src/state/history.ts#L22) —
  `readConversation`, `saveConversation` at
  [`widget/src/state/history.ts:80`](../../widget/src/state/history.ts#L80),
  and `clearConversation` at
  [`widget/src/state/history.ts:111`](../../widget/src/state/history.ts#L111)
  restore, bound and remove session-keyed history.
- [`widget/src/state/conversation-initial-state.ts:4`](../../widget/src/state/conversation-initial-state.ts#L4) —
  `getInitialConversation` handles expired-session cleanup and its user-facing
  status. It was extracted from `App` to keep that component's complexity
  below the lint limit.
- [`widget/src/components/ChatPanel.tsx:264`](../../widget/src/components/ChatPanel.tsx#L264)
  shows the expiry warning; `PrivacyCard` at
  [`widget/src/components/ChatPanel.tsx:275`](../../widget/src/components/ChatPanel.tsx#L275)
  presents the first-use notice.
- [`API_CONTRACT.md:21`](../../API_CONTRACT.md#L21) documents the privacy
  notice; [`API_CONTRACT.md:45`](../../API_CONTRACT.md#L45) documents the session
  response and expiry fields; [`API_CONTRACT.md:222`](../../API_CONTRACT.md#L222)
  documents the rate limits and session behavior.
- `app/chat/pii.py` and its masking test were removed. The backend now keeps
  the visitor's original message, as agreed.

## Verification

- Backend regression suite, excluding the shared-database admin integration
  test: **147 passed**. It emitted one existing warning about a duplicate
  archive path in `tests/test_content_archive.py`.
- The admin integration test was excluded because it connects to the
  configured shared database. No database was written to during this phase.
- Focused backend checks: **31 passed** across public chat, session storage,
  settings and embeddings tests.
- Backend Ruff and formatting checks: **passed** for the touched Python files.
- Backend mypy: **passed**, with no issues in 81 application source files.
- Widget `npm run verify`: **passed**. This includes strict TypeScript,
  ESLint/accessibility, style checks, **67 tests**, secret scan, production
  build, gzip budgets and mock-code exclusion.
- ESLint complexity for `App` is now **9** (down from **13**); the file is
  **358 lines**, below the 500-line limit. The extracted
  `getInitialConversation` helper has complexity **7**.
- `git diff --check`: **passed** after removing a trailing blank line.
- No live provider calls, Docker, browser automation, migrations or database
  writes were used.

## Settings and known limits

- `SESSION_RATE_LIMIT_PER_MINUTE` was replaced by
  `SESSION_CREATION_RATE_LIMIT_PER_MINUTE` (default 30); the default
  `CHAT_RATE_LIMIT_PER_MINUTE` is now 10.
- `TRUSTED_PROXY_HOPS` was removed from the public-session configuration.
- Production configuration now requires `TURNSTILE_ENABLED=true`; local
  development can still run without Turnstile.
- Session expiry defaults are `SESSION_TTL_MINUTES=30` and
  `SESSION_MAX_HOURS=4`.
- Limits are in memory per application process, not shared across multiple
  server workers.
- The personal-information detector can miss details, especially names and
  addresses. The backend intentionally does not redact messages; visitors
  are warned that their messages go to AI providers and are retained for 30
  days.
- The full test run deliberately omitted the shared-database admin
  integration test. That test is outside Phase 2 and must only be run with an
  approved isolated test database.

## What John can try

1. Open the widget with an empty chat and read the privacy notice; dismiss it
   and confirm the reminder remains beside the composer.
2. Type an email or a phone number. Confirm it is marked, sending is blocked
   until the checkbox is selected, and the original text is unchanged.
3. Paste more than 500 characters and confirm the input is capped and the
   character counter appears.
4. Send a short message, close and reopen the widget in the same session, and
   confirm the recent chat is restored.
5. Leave a session open until its final two minutes and confirm the warning
   countdown appears. At expiry, confirm the chat clears and a new session is
   prepared without resending the old message.

## Exit checklist

- Backend message masking is removed; the original message reaches the chat
  pipeline unchanged.
- Privacy notice, live warning, confirmation gate and the 500-character cap
  are implemented and covered by tests.
- Session expiry, maximum age, countdown, replacement session and history
  restore/bounds/cleanup have automated coverage.
- Public session creation does not store an IP hash; public limits are
  session/app scoped and ignore forwarded client IP headers.
- Backend and widget checks pass, with the shared-database integration test
  excluded for safety as noted above.
- Phase report written. **Waiting for John's approval before Phase 3.**
