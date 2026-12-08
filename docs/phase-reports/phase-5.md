# Phase 5 report: Search, fallbacks and contact details

## Result

Phase 5 is ready for John's review. Search now has clearer fallbacks, official
contact buttons, guarded recovery when the active content snapshot is missing,
and a cautious rule for returning an FAQ answer word for word. The answer model
receives no more than three retrieved source chunks.

## What changed

- Search questions are whitespace-normalized before routing. The existing
  hybrid vector and BM25 search remains in place. If neither relevance score
  passes its gate, the reply names the visitor's subject and offers the approved
  contact actions.
- If the active content snapshot is missing, requests share a lock while one
  request tries to reload it. A caller waits at most 10 seconds. Failed loads
  are logged and suppressed for 10 seconds before another attempt.
- A stored FAQ is returned word for word only when it is marked `direct`, has
  an answer, is the only detected intent, clears the configured score floor,
  and beats both the best non-FAQ result and the next FAQ by the configured
  margin. Otherwise, retrieved FAQs are labelled as official answers for the
  model to use as grounding.
- When a visitor asks to apply to a category rather than a named course, the
  assistant lists matching courses and asks which course they mean.
- Replies that direct visitors to ZIT carry the official contact actions in
  response metadata. The widget renders email, call, and WhatsApp actions;
  WhatsApp opens separately. Unapproved links are removed before display.

## Measured FAQ rule

The offline tuner evaluated 130 synthetic cases. The approved starting values,
`FAQ_DIRECT_SIM=0.90` and `FAQ_DIRECT_MIN_MARGIN=0.05`, produced zero false
direct answers and zero missed direct answers in that set. The cases cover
score and margin boundaries, close competitors, non-direct FAQs, missing
answers, and multiple intents.

The existing read-only search evaluation covered 215 cases and passed. The
reported retrieval, link, and refusal rates were 1.0; the wrong-refusal rate was
0.0. Injection-only cases are excluded from retrieval-refusal scoring because
that evaluator does not measure model-based injection handling. The evaluation
read the active content snapshot and did not write to the database.

## Code and contract references

- `app/chat/retrieval.py:73` (`prepare_chat_plan`) normalizes the question,
  routes it, recovers a missing snapshot, and chooses a fast path or search.
  `app/chat/retrieval.py:145` (`_search_plan`) applies the relevance gate;
  `app/chat/retrieval.py:181` limits model context to three final search hits;
  `app/chat/retrieval.py:196` (`_direct_faq_plan`) handles eligible direct FAQs.
- `app/search/faq_direct.py:7` (`select_direct_faq`) enforces the direct flag,
  intent count, score floor, answer presence, and score margins.
  `app/chat/prompt.py:11` (`build_prompt`) labels FAQ sources as official
  answers.
- `app/content/recovery.py:18` (`recover_active_snapshot`) implements the
  lock-protected recovery, 10-second wait, and failure cooldown.
- `app/chat/response_plans.py:169` (`category_response`) handles category
  applications; `app/chat/response_plans.py:13` (`build_fast_response`) builds
  eligible fast answers.
- `app/contacts.py:31` (`load_contact_actions`) reads the approved contacts
  from `docs/contacts/contacts.json`; `app/main.py:173` loads them at startup.
  `app/chat/streaming.py:346` (`_meta`) includes contact actions in SSE
  metadata. The widget renders them in
  `widget/src/components/LinkButtons.tsx:8` (`LinkButtons`). The SSE `meta`
  contract documents the contact action list at `API_CONTRACT.md:85`.
- `scripts/tune_faq_direct.py:30` (`synthetic_cases`) defines the offline FAQ
  cases. `scripts/check_search_evaluation.py:106`
  (`_retrieval_refusal_cases`) scores retrieval refusals using only `off_topic`
  cases.

## Verification

- Safe full backend suite, excluding `tests/test_admin_audit_integration.py`:
  **263 passed**. One existing warning is emitted by the duplicate-archive-name
  test. The integration test remains excluded because its startup can update
  live ingestion-job state.
- Widget `npm run verify`: **passed**, including strict TypeScript, lint and
  accessibility checks, styles, 69 tests, secret scan, production build, and
  size checks.
- Ruff and formatting checks passed; mypy passed for 93 application files.
- The FAQ tuner selected the approved starting values on all 130 cases.
- The read-only search evaluation passed all 215 cases; no database writes were
  made.

## What John should do

Add this line to the local `.env` if it is not already present:

```env
FAQ_DIRECT_MIN_MARGIN=0.05
```

`FAQ_DIRECT_SIM` defaults to `0.90`. The `.env` file was not read or changed.

For a manual check, try a clear direct FAQ question, an ambiguous question with
two close FAQ matches, an apply-to-category question, and a question that
cannot be answered from the active sources. Confirm that close FAQ matches go
to the model, category replies ask for a specific course, and fallback/contact
replies show the appropriate buttons.

## Known limit

The FAQ tuning evidence is synthetic; it validates the decision rule and its
boundaries, not the relevance of future FAQ content. The existing search
evaluation reflects the currently active content snapshot.

## Backlog

No new backlog item was added in this phase.
