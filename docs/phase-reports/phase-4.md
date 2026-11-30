# Phase 4 report: The two gates and intent classification

## Result

Phase 4 is ready for John's review. The greeting gate now matches only a complete greeting, thanks, or goodbye message. Other messages are scored by Cohere. The measured routing method is cautious: a fast answer is used only when the highest intent is eligible, its score clears its measured threshold, and it beats the next score by the measured margin. Unclear messages continue to search.

## How it works

1. The message first passes through the Phase 3 rewriter and injection check.
2. The small-talk gate checks the entire rewritten message. A match gets one random reply from that category's five-reply pool; it skips Cohere and search.
3. If there is no small-talk match, one Cohere v2 rerank request scores the intent descriptions and example questions. The label score is the highest score among that label's documents.
4. The router uses the selected threshold-plus-margin method. Only contact, apply, fee, duration, and requirements can fast-path. Apply and course-field fast paths also require a matched course. Search-only labels, multiple confident fast intents, low scores, and insufficient margins all continue to search.
5. If the Cohere key is missing, Cohere fails, the quota guard refuses a call, or the shared usage counter is unavailable, the request continues to search instead of failing the chat.
6. Monthly Cohere usage is reserved atomically in the shared database. The guard enforces 10 calls per rolling minute and 1,000 per month, warns at 80%, and stops intent scoring at the monthly limit.

## Evaluation and selected settings

The labelled evaluation set has 120 unique messages across 15 labels, including John's three sample messages. It was split into 95 training messages and 25 held-out messages. The 120 Cohere scores were requested once, throttled, and cached in `scripts/experiments/intent_eval_scores.json`.

| Method | Wrong fast paths | Missed fast paths | Correct fast paths | Fast paths total |
| --- | ---: | ---: | ---: | ---: |
| Threshold plus margin plus other labels | 1 | 5 | 3 | 4 |
| Threshold only | 1 | 2 | 6 | 7 |
| Top-ranked fast label | 1 | 0 | 8 | 9 |

All three methods made one wrong fast-path decision on the held-out set. Because the approved rule prioritizes avoiding wrong canned answers and prefers the cautious method, the selected method is threshold plus margin plus other labels. This costs more missed fast paths: those messages go to search, which can still answer them. Top-label classification accuracy was 23 of 25 (92%). No separate numeric accuracy target was approved, so the remaining errors are reported rather than described as meeting an unstated target.

The chosen gate's held-out confusion table is below. “Search-only” combines labels that should not receive a fast-path answer and messages that did not have the course match required for a fast path.

| Actual category | Search | Contact | Apply | Fee | Duration | Requirements | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Search-only | 16 | 1 | 0 | 0 | 0 | 0 | 17 |
| Contact | 1 | 1 | 0 | 0 | 0 | 0 | 2 |
| Apply | 1 | 0 | 0 | 0 | 0 | 0 | 1 |
| Fee | 1 | 0 | 0 | 0 | 0 | 0 | 1 |
| Duration | 0 | 0 | 0 | 0 | 2 | 0 | 2 |
| Requirements | 2 | 0 | 0 | 0 | 0 | 0 | 2 |
| **Total** | **21** | **2** | **0** | **0** | **2** | **0** | **25** |

There is one costly error: a search-only example was routed to the contact fast path. Five expected fast paths were instead sent to search. Those misses are the deliberate safer outcome; the contact false positive remains a known limit of this evaluation set.

The measured settings are now the code defaults and appear in `.env.example`. The repository rules do not allow me to edit the private `.env` file. Add or replace these three lines in John's local `.env` so it does not override the measured defaults:

```env
COHERE_INTENT_METHOD=threshold_margin_other
COHERE_INTENT_THRESHOLDS={"contact":0.24206406,"apply":0.07748929,"fee":0.098220356,"duration":0.025803376,"requirements":0.085634165}
COHERE_INTENT_MIN_MARGIN=0.017374639
```

## Code and contract references

- `app/search/intent.py:247` (`match_smalltalk`) normalizes punctuation, case, emoji, and stretched letters, then uses whole-message matching. `app/search/intent.py:255` (`choose_smalltalk_reply`) selects from the matching category's reply pool. The only remaining intent-related regular expressions are for this approved small-talk gate.
- `app/search/intent_router.py:30` (`choose_route`) applies the selected gate. `app/search/intent_router.py:98` (`classify_message`) calls Cohere and routes provider, key, quota, and database failures to search.
- `app/search/cohere_client.py:35` (`CohereIntentClient`) implements the validated Cohere v2 request and aggregates example-document scores by label.
- `app/search/cohere_usage.py:70` (`reserve_cohere_call`) reserves the shared minute and monthly quota.
- `app/chat/retrieval.py:40` (`prepare_chat_plan`) runs the gates before retrieval. `app/chat/retrieval.py:122` (`_fast_response`) limits canned answers to eligible intents. `app/chat/retrieval.py:354` (`_record_intent_route`) records the scores, decision reason, method, thresholds, and margin in the turn trace.
- `app/config.py:34` defines the method and measured threshold settings. `app/db/models.py:161` defines the usage-counter model; migration `app/db/migrations/versions/0005_cohere_usage_monthly.py:11` creates it and `:39` provides its downgrade.
- `app/search/intent_eval.py:61` (`evaluate_intents`) compares the three methods on the held-out set. `app/search/intent_eval.py:100` (`_choose_strategy`) chooses the cautious method when wrong-fast-path counts tie.
- `API_CONTRACT.md:259` documents greeting handling, Cohere scoring, fast-path eligibility, and search fallback. The response/SSE shape did not change, so no widget code change was needed.

## Verification

- Small-talk coverage: 61 cases, including stretched spellings, punctuation, emoji, `Helllo`, `Hiii`, `thanks!!`, and compound greetings that must not hide a question. `Hello, how can I apply for Physics?` is not a small-talk match.
- Routing and provider tests cover clear, multiple, uncertain, and search-only labels; missing key; provider errors; timeout; invalid responses; quota warning and exhaustion; and an unavailable usage database.
- Ruff and formatting checks passed for all 18 touched Python files. Mypy passed for the 10 changed application modules.
- Backend suite, excluding `tests/test_admin_audit_integration.py`: **243 passed**, with one existing duplicate-archive-name warning. That integration test was excluded because its application startup can mark live ingestion jobs as interrupted.
- Widget `npm run verify`: **passed**, including strict TypeScript, lint/accessibility, styles, all 67 tests, secret scan, production build, and size checks. The first run had worker-start timeouts while the live scoring job was running; the standalone rerun after scoring completed passed.
- Migration `0005_cohere_usage_monthly` was applied and the database revision was verified as `0005`. Offline upgrade and downgrade SQL generation passed.

## What John can try

1. Add the three measured settings above to the local `.env`; do not share the API key.
2. Try `Helllo`, `Hiii`, and `thanks!!`; each should get a short reply without intent scoring.
3. Try `Hello, how can I apply for Physics?`; it must not receive only a greeting. It should continue through intent routing and search unless the course-specific fast-path conditions are met.
4. Try an uncertain or unsupported question; it should use search rather than a canned fast-path answer.

## Known limit

The held-out set is small (25 messages). It found one search-only message that was incorrectly assigned to contact. The cautious gate prevents several other uncertain messages from receiving canned replies, but sends five expected fast-path cases to search. No extra Cohere calls are needed to retune the thresholds because the scores are cached.
