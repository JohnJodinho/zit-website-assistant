# CORRECTION PLAN: ZIT Website Assistant (user-facing pipeline)

**Written:** 29 November 2026
**Owner:** John (does not write or review code; confirms each phase in plain English)
**Status of other plans:** This file is the ONLY plan. Everything in `docs/archive/` is history and must not be read or followed unless John asks. Where the old plans, `API_CONTRACT.md`, `README.md` or `RUNBOOK.md` disagree with this file, this file wins, and the disagreeing document is updated in the phase that touches it.
**Baseline audit:** `RAG_ARCHITECTURE_REPORT.md` (written against commit `a323ed9`). It describes how the system behaved BEFORE these corrections. It is a reference, not an instruction.

---

## 0. Why this plan exists

The audit showed the user-facing pipeline drifted from the original plan and became over-engineered. The visible symptoms: a greeting typo ("Helllo") got the "not sure" reply, "Hi, what courses do you offer?" got only a greeting, follow-ups like "and how long is it?" are not understood, chat traces do not record what happened, and fallback replies carry no contact details. We now correct the pipeline in small phases, each fully built, tested and confirmed by John before the next starts.

**Scope:** the user-facing path (widget, public API, pipeline, storage that the pipeline needs). **Out of scope for now:** admin features (see Backlog, section 6), unless they block a user-facing phase.

**Principle:** build the simplest thing that satisfies the locked decisions. When you touch an area, remove dead code and unused settings in it. Do not add features that are not in this plan.

---

## 1. Locked decisions (the owner already decided these)

- **D1. Intent classification uses Cohere Rerank, no regex for intents.** The only regex in the pipeline is the whole-message greeting and thanks/bye matcher (D3) and anything John approves later. Labels and sample scores are in `scripts/experiments/cohere_reranker.py` (John's experiment; move it there in Phase 1 if it sits elsewhere). Model: `rerank-v5.0-fast` unless John changes it.
- **D2. Plug-and-play intent provider.** One small interface, one REST implementation. The request and auth shape is exactly Cohere's v2 rerank (`POST` with bearer key; body has `model`, `query`, `documents`, `top_n`; response has `results[].index` and `results[].relevance_score`). The base URL, model name and key come from environment settings, so John can later point it at his own Hugging Face Space or a paid Cohere plan with no code change. No other provider code.
- **D3. First gate (regex):** matches the WHOLE message only (never a substring) against a vocabulary of greetings, thanks and goodbyes, tolerant of stretched letters and repeats (`Hiiiiiiii`, `Heelllloooo`, `Goooood Mooorning`, `byyyyeee`), punctuation, case, and emoji. A match returns a randomly chosen reply from a pool, without calling the classifier, search or any model. "Hello, how can I apply for Physics?" must NOT match.
- **D4. Second gate (Cohere intent scores):** the classifier only decides "fast path or search". Search plus generation can already answer every kind of question, so a wrong "go to search" costs little, while a wrong fast path gives the visitor a wrong canned answer. So the gate must lean toward search. A fast path fires only when ALL of these hold: the top label is a fast-path intent and not an "other" label (see D1b); its score passes that intent's threshold; it clearly beats the next label (margin rule); and for apply and field questions a course name was matched. Otherwise the message goes to search. This keeps John's rule (one confident intent means fast path; several or none means search). Nothing is guessed: the exact method and every number come from a labelled test run in Phase 4, which compares candidate methods on the same cached scores.
- **D1b. Labels are richer than one sentence.** Each intent gets its description plus 3 to 5 short example questions (all sent as documents in the same single rerank call; the score for an intent is the highest of its documents). Add "other" labels for things that look like intents but are not (for example registration dates and deadlines, class schedule, results, general facts about ZIT, facilities). A message whose top label is an "other" label never takes a fast path. This is what stops "When does registration close for the next cohort?" from being treated as a clear apply question (apply scored 0.084 in John's test, close to a clear fee question at 0.088, so a plain score cutoff cannot tell them apart).
- **D5. Dev limits for Cohere:** 10 requests per minute, 1000 per month, about 20 already used. The client must throttle itself to the per-minute limit, count monthly use, and never loop. Test runs must record scores to a cache file so thresholds can be re-tuned without spending more calls. The trial key is for development only. If Cohere fails or is rate limited, fail soft: skip intent routing and go to search.
- **D6. Prompt rewriter:** a small, fast model rewrites follow-ups into standalone questions using the last few turns ("and how long is it?" becomes "What is the duration of the data analysis course?"). **It runs on EVERY message, including the first message of a chat and greetings.** It returns the original message unchanged when no rewriting is needed, always fails soft to the raw message on timeout or error, and uses at most `n` previous turns (John is unsure of the best number; see Phase 3 questions). It runs after input validation and before both gates. A greeting with no history stays a greeting. The rewriter also performs the prompt-injection check on every message (John prefers this over regex). Injection match returns: `I can only help with accurate information about ZIT and its services.`
- **D7. Privacy UX replaces backend masking (firm decision).** Remove backend PII rewriting of messages. The backend does no PII detection, masking or redaction at all. Add a big, clear disclaimer never to share private information, and a live client-side check in the composer that marks detected personal information with a red strike and a warning, keeping the user's words intact.
- **D8. Composer hard cap of 500 characters** in the widget (typing, paste, counter), plus the existing backend limit.
- **D9. Session and history in the browser:** the widget shows a countdown and a short helpful message about 2 minutes before the session expires. When the countdown ends, a NEW session is created and the chat is cleared, exactly like New chat. A new session is never created silently in the middle of an ongoing chat. Recent messages are kept in `localStorage` under a key that includes the session ID, bounded in count and length, restored when the widget reopens in the same session, and wiped when the session expires, rotates, or the user clicks New chat.
- **D10. Every turn is stored in Postgres** as one record tied to `trace_id` and `session_id`: raw (or client-warned) message, rewritten message, final answer text with completion status (complete, truncated, degraded, interrupted), path, detected intents and scores, search degraded flag, gate scores, retrieved chunk and document keys with ranks and scores, approved links used, provider, model, token counts, latency, and feedback (rating and optional comment). The pipeline builds the record in memory as it goes and writes it in a `finally` block using a fresh database session that cannot be cancelled by a client disconnect, so an abandoned stream still saves. `POST /feedback` updates the same record.
- **D11. Every request is traced from the first moment,** including ones that fail before the route handler runs (CORS rejection, 401, 403, 404, 422, 500).
- **D12. Contact details travel with every response that mentions contacting ZIT.** The not-sure reply, the capacity fallback, the no-snapshot reply, and every fast path that points to admissions send the contact details alongside the text so the widget can render them. Email links use `mailto:`. Contact actions follow the supplied contact record: ZIT's phone number is a normal call link, while Mr. Ernest's phone number opens WhatsApp through a WhatsApp redirect link.
- **D13. No bare "not available in my knowledge base" replies.** When a thoughtful question has no good match, send a soft reply that names the main subject of the question and invites the visitor to ask ZIT through the contact links.
- **D14. Snapshot availability:** if the content snapshot is missing, try a guarded on-demand load from Postgres (a lock so parallel requests do not stampede, and a short cooldown after a failed load). Only if that fails, send the availability reply with contact details.
- **D15. Approved links only.** Links in any answer must come from the retrieved chunks or approved records (plus official ZIT contacts). Anything else is stripped.
- **D17. Explicit direct-FAQ rule (proposed; John confirms the numbers in Phase 5).** A stored FAQ answer is sent word for word ONLY when every condition holds: (1) the FAQ is marked `direct`; (2) the FAQ's OWN match is strong, measured on the FAQ question and its variants (not its answer text), by `FAQ_DIRECT_SIM` on the vector score, or a BM25 floor when embeddings are down; (3) it beats the best non-FAQ result and the runner-up FAQ by a margin; (4) the message is a single question (the second gate did not find several intents) and the rewritten standalone message is used; (5) the relevance gate passed. Only ONE FAQ is ever sent directly, never several. If any condition fails, nothing canned is sent: all retrieved chunks, FAQs included and labelled as official answers, go to the model as grounding context. If the model is unavailable, the capacity reply with contacts is sent. Thresholds are tuned with a synthetic FAQ test set now and re-tuned with John's real 20 FAQs once they exist.
- **D18. No IP tracking at all (firm decision).** On the user-facing path our code never reads, hashes, stores or logs client IP addresses, and does not look at `X-Forwarded-For`. (The admin IP allowlist is an admin feature and stays in the Backlog.) Remove every existing IP-keyed rate limit or session key. Sessions are found only through the token the browser holds. Abuse protection instead comes from per-session limits, one app-wide cap on new sessions per minute, the provider quota guard, and Turnstile when John turns it on at deployment.
- **D16. Search stays hybrid** (query embedding with BM25 only when embeddings fail, rank fusion, relevance gate with the existing threshold names). Keep tuned values unless a test proves they are wrong.

---

## 2. Target pipeline (the order after all phases)

1. Widget input: 500-character cap, live PII warning, disclaimer, session and history handling.
2. Request arrives: traced immediately; CORS, session, rate limits, one request at a time per session.
3. Input validation (length 1 to 500, rollout, kill switch).
4. Rewriter on every message: follow-up resolution plus injection check (returns the message unchanged when nothing needs rewriting; fails soft).
5. First gate: whole-message greeting / thanks / bye, random reply.
6. Second gate: Cohere intent scores against thresholds (one intent: fast path; several or none: search).
7. Snapshot check with guarded on-demand recovery.
8. Query preparation, embedding (BM25-only if it fails), hybrid search, rank fusion.
9. Relevance gate. Fail: soft fallback with contact details.
10. Direct FAQ (explicit contract) or grounded generation with approved links.
11. Model chain, streaming, validation of the answer, capacity fallback with contact details.
12. Turn record written in `finally`; feedback attaches to it.

```mermaid
flowchart TD
  A["Widget input checks"] --> B["API request traced"]
  B --> C["Validation, rollout, kill switch"]
  C --> D["Rewriter and injection check"]
  D -->|injection| X["Refusal"]
  D --> E{"First gate: whole-message greeting or thanks?"}
  E -->|yes| F["Random canned reply"]
  E -->|no| G{"Second gate: Cohere intents"}
  G -->|one intent| H["Fast path reply"]
  G -->|several or none| I{"Snapshot ready?"}
  I -->|no| J["Recover or availability reply with contacts"]
  I -->|yes| K["Embed and hybrid search"]
  K --> L{"Relevance gate"}
  L -->|fail| M["Soft fallback with contacts"]
  L -->|pass| N{"Direct FAQ?"}
  N -->|yes| O["Stored FAQ answer"]
  N -->|no| P["Generate from chunks and approved links"]
  P -->|all models fail| Q["Capacity reply with contacts"]
```

---

## 3. How every phase runs (mandatory loop)

**Step 1. Read.** Read this file (especially the Decisions log in section 7), the phase section below, and only the code you need. Do not re-audit the whole project.

**Step 2. Ask questions first.** Before changing anything, ask John the questions for this phase. Rules for questions:

- Plain English, detailed, one decision per question, numbered. For each: what it is about, why it matters, the options with what each means for visitors, and your recommended option.
- Include every "Questions to ask" item listed for the phase, plus any others you find that the code cannot answer. Never ask what the code or this plan already answers.
- Ask them all in ONE message, then wait. Do not build anything until John answers. If he says "use your recommendations", do that.
- Record each answer as one line in section 7 (Decisions log). Answers become locked.

**Step 3. Build and correct** exactly the items listed for the phase, nothing else. If you find a problem outside the phase, add one line to the Backlog (section 6) and carry on. Only fix it now if it blocks the phase, and say so.

**Step 4. Test everything in the phase.** Every build item needs automated tests (the phase lists the minimum). Run the checks for the areas touched: backend ruff, ruff format check, mypy, pytest; widget `npm run verify`. Run the full backend suite once at the end of the phase. Use fakes for providers. Live calls only within the phase budget. Database tests follow the shared-database safety rules in section 5.

**Step 5. Exit check.** Go through the phase's exit checklist and give evidence for each item (test names, counts, command output summaries). A phase is not complete while any item is open. If an item cannot be done, say so plainly and ask; do not quietly drop it.

**Step 6. Phase report.** Write `docs/phase-reports/phase-N.md` and show it to John in the chat. Plain, simple English, detailed: what changed and why, how it now works step by step, what visitors will see differently, which files and functions changed (with `path:line` and function names), tests written and results, settings added or removed, anything John should try himself (a short numbered checklist for the playground or the local API), known limits, and Backlog items found. Commit and push.

**Step 7. Stop.** Do not start the next phase until John writes that the phase is approved. If he asks for changes, fix them inside the same phase, re-run the tests, update the report and stop again.

Update the Status table (section 8) at the end of Step 6 and again after approval.

---

## 4. The phases

### Phase 1. Eyes first: complete request and turn records

**Goal:** Every request, including failed ones, leaves a trustworthy trace, and every chat turn leaves a full turn record, so every later phase can be checked by reading data instead of guessing.

**Questions to ask:**

1. Should the turn record store the raw message text, and for how many days before it is deleted? (Recommend: store it, delete after 30 days, because it is needed for audits and thumbs-down review.)
2. Should the feedback comment be a free-text field or only up and down ratings? (Recommend: rating plus optional short comment.)

**Build:**

- Trace middleware that starts before routing and CORS handling so failures before the handler are recorded (CORS rejection, 401, 403, 404, 422, 500) with status, route category and error code.
- Route categories (chat, session, config, feedback, client event, health, admin, other) replacing the single `client` kind.
- `TurnRecord` object built in memory through the pipeline with a simple `record(stage, data)` helper. Stages not built yet record `not_run`.
- Persist the turn in a `finally` block with a fresh async session, protected from cancellation, so a client disconnect mid-stream still saves (status `interrupted`).
- Fields exactly as in D10. Additive migration with a working downgrade; additive only.
- `POST /feedback` updates the turn by `trace_id`.
- Existing admin trace detail returns the new data (no new admin screens).
- Move `cohere_reranker.py` to `scripts/experiments/` and make sure no secret is in it.

**Tests (minimum):** unit tests for `TurnRecord`; integration tests for a normal stream, a client disconnect mid-stream, 422, 401, 403, CORS rejection, 500, a fallback answer and a model-failure answer, each checking the stored fields; feedback linkage test; retention test for message text; offline migration up and down SQL; a check that no secret and no IP address (raw or hashed) is written anywhere by our code.

**Exit checklist:** all requests above produce a trace; chat turns produce a complete turn record; a disconnect still saves; feedback updates the right turn; tests green; report written.

**Not in this phase:** changing how answers are chosen.

---

### Phase 2. Input safety and sessions in the widget

**Goal:** The visitor is clearly told not to share private information and is warned live if they do; sessions behave predictably; recent messages survive a widget reopen within the same session.

**Questions to ask:**

1. **Abuse limits without IP (D18).** With no IP tracking, nobody can be limited per person on the server. Explain this plainly and offer two options. Option A (recommended): no IP at all; limits are messages per minute per session, one app-wide cap on new sessions per minute (recommend 30), the provider quota guard, and Turnstile switched ON before public launch. Option B: no IP is ever stored or logged, but a keyed hash of the IP (HMAC with a secret that changes daily) is kept only in memory for a few minutes to count requests per client, so one bot cannot use up everyone's shared cap; this needs careful handling of the proxy address header and generous limits because many people share one IP. Either way sessions are resumed only by the browser token. Ask John to choose and give the numbers.
2. When the widget finds personal information, should sending be blocked until the person edits the message, or only warned? (Recommend: warn strongly, allow sending after a visible confirm.)
3. Consequences of no backend PII handling (D7), stated once and plainly: whatever a visitor types is sent to the third-party AI providers (the rewriter now sees every message) and is stored in turn records for the retention period. Free-tier provider terms may allow them to use that data. Ask John to confirm, and to approve disclaimer wording that tells visitors their messages are processed by third-party AI services and stored for review for a set number of days.
4. Which things must be detected live in the composer? (Recommend: emails, phone numbers in common Nigerian and international formats including spaces and +234, 11-digit NIN or BVN style numbers, dates of birth, and a best-effort check for "my name is ..." and street addresses, stating honestly that names and addresses cannot be caught reliably.)
5. Session numbers: idle expiry (currently 30 minutes) and maximum age (currently 4 hours), and which of the two the 2-minute countdown follows. (Recommend: countdown before whichever expires first; activity resets the idle timer.)
6. How many recent messages to keep in `localStorage` (count and total characters)? (Recommend: last 10 messages, about 6000 characters.)
7. Disclaimer wording and where it appears. (Propose text and placement; John approves.)

**Build:**

- Backend: remove PII rewriting from the message path; apply the confirmed disclaimer wording from question 3; remove all IP reading, hashing, storage and IP-keyed limits (D18) and apply the limits confirmed in question 1; make sure the session response exposes the expiry times the widget needs and update `API_CONTRACT.md`.
- Widget: first-use and persistent disclaimer; live PII detector in the composer with red strike marking (a mirrored overlay so the visitor's text is not altered) and a warning; hard 500-character cap for typing and paste with the counter; countdown and message before expiry; new session plus cleared chat when it elapses; `localStorage` history keyed by session ID with bounds, restore on reopen, and wipe on expiry, rotation and New chat.
- All widget code follows the stack rules in section 5.

**Tests (minimum):** PII detector tests with a table of positive and negative cases (including `0803 123 4567`, `+234 803 123 4567`, plain 11-digit numbers, emails, dates, ordinary numbers like fees that must not be flagged); composer tests for overlay, paste, cap and counter; fake-timer tests for the countdown, expiry and new session; `localStorage` tests for restore, bounds, wipe on each trigger and storage-blocked fallback; backend tests proving no IP address is read, stored or logged anywhere, the replacement limits (per-session and app-wide session creation), and the expiry fields; widget `npm run verify`.

**Exit checklist:** masking gone from the backend path; disclaimer and live warning working; cap enforced everywhere; countdown and new-session behavior verified; history restore and wipe verified; IP tracking fully removed and the replacement limits working; tests green; report written with a playground checklist for John.

---

### Phase 3. Conversation memory and the rewriter

**Goal:** Follow-up questions work, and prompt injection is checked, without breaking standalone messages.

**Questions to ask:**

1. **How much history.** John is unsure about `N` and `n`. Explain in plain words: the rewriter sees the last few turns, and more turns cost more tokens and can confuse it. Recommend the last 2 turns (4 messages). Confirm.
2. **Where the history comes from.** Option A: the widget sends recent turns with each request. Option B: the backend reads the last turns from its own turn records by session. Recommend B: it cannot be forged by the client, keeps requests small, and the data already exists from Phase 1. Confirm.
3. **Cost and failure of running the rewriter on every message (D6).** Every visitor message now costs one extra small-model call before anything else, which uses free quota and adds delay (state the expected extra seconds after measuring). Ask John which small fast model to dedicate to it, and what should happen when the rewriter fails or times out: the message continues unchecked for injection (recommend this, because answers are still grounded in retrieved facts and links are approved-only), or the visitor gets a retry message.
4. Which small fast model to use (from the free models listed in `misc/groq_llms_rate_limits.md` and `misc/gemini_api_rate_limits_free_tier.md`), the time limit (recommend 1.5 seconds), and what happens at the limit (fail soft to the raw message).

**Build:** rewriter module with a strict prompt and a structured output (rewritten message plus an injection flag); history assembly per the answers; unchanged-message and fail-soft rules (runs on every message); injection refusal text per D6; rewriter calls counted by the existing quota manager; rewritten message recorded in the turn record; the rewritten message is what later stages use, while the visitor still sees their own words.

**Tests (minimum):** fake-model tests for every rule (no history returns the message unchanged, self-contained, follow-up, greeting stays a greeting, timeout, error, malformed output, injection on the first message and on later messages, history window size, expired or new session means no history); quota tests; a small live check of at most 30 calls on a labelled set (follow-ups, self-contained, tricky pronouns, injection attempts) reporting accuracy; confirm a rewritten message never invents a course name that was not in history.

**Exit checklist:** follow-ups resolved on the labelled set at the agreed accuracy (agree the target with John after the first run); self-contained messages unchanged; fail-soft proven; injection behavior as confirmed; turn record shows both messages; tests green; report written.

---

### Phase 4. The two gates and intent classification

**Goal:** Greetings are handled reliably, other messages are routed by intent using Cohere, with thresholds measured, not guessed.

**Questions to ask:**

1. Approve the greeting, thanks and goodbye vocabulary and the reply pools (propose them; 5 to 8 varied replies each).
2. Which intents get a fast path and which always go to search? (Recommend: contact, apply, and field questions like fee, duration, requirements keep fast paths; compare, scholarship, list_courses and anything uncertain go to search unless the fast path is clearly correct. Ask John to confirm per intent.)
3. How to decide a fast path. Explain in plain words: Cohere gives every label a score, scores are small and relative (fee 0.088 on a clear fee question), so top-n alone always picks something, even for messages that match nothing. Candidate methods: (a) per-intent score threshold only, (b) top-n, (c) threshold plus margin over the next label plus "other" labels (D1b). Recommend (c) with a bias toward search, and say Phase 4 will compare all three on real scores before anything is locked.
4. Target accuracy for the routing test (propose after seeing the first results, not before).
5. What to do if the monthly Cohere budget is nearly used up. (Recommend: log a warning at 80 percent, fail soft to search at 100 percent.)
6. Confirm the replacement plan: the same request and response shape, only environment settings change.

**Build:** whole-message greeting matcher (D3) with random reply pools; Cohere intent client behind the D2 interface with a per-minute limiter, monthly counter, timeout, fail-soft and a score cache for test runs; label documents with example questions and "other" labels (D1b; keep the number of documents per call at or below 100); second-gate router (D4) that returns fast path or search plus the reason; fast-path responses reworked so they carry contact details where relevant (D12); removal of the old regex intent patterns and the old greeting-first ordering; a threshold-tuning script that reads the cached scores.

**Tests (minimum):** a table of about 60 greeting cases (stretched letters, case, punctuation, emoji, "Good morning", "thanks a lot!!", and compound messages that must NOT match); client tests with a fake HTTP server (success, 429, timeout, bad payload, key missing); limiter and monthly counter tests; routing tests for one, several and no intents; the threshold experiment on a labelled set of about 100 to 120 messages (single intent, multi intent, no intent, out-of-scope questions like deadlines and schedules, greeting-plus-question, typos, Nigerian English), scored once, cached in a fixture file, then used offline with a held-out split to compare (a) per-intent threshold, (b) top-n and (c) threshold plus margin plus "other" labels, reporting for each method: wrong fast paths (the costly error), missed fast paths (cheap error) and per-intent precision and recall. Choose the method by wrong fast paths first. John's three sample messages in `scripts/experiments/cohere_reranker.py` must be in the set. Cohere calls for the whole phase: at most 150, throttled to 10 per minute.

**Exit checklist:** `Helllo`, `Hiii`, `thanks!!` and "Hello, how can I apply for Physics?" all route correctly; method and thresholds chosen from the comparison and recorded in the decisions log and settings, with wrong fast paths as the headline number; accuracy target met or the gap explained; fail-soft proven; no intent regex left; tests green; report written including the confusion table in plain words.

---

### Phase 5. Search, fallbacks and contact details

**Goal:** Search is dependable, fallbacks are helpful, and every reply that refers the visitor to ZIT carries working contact links.

**Questions to ask:**

1. **Contact details:** the list of official contacts (department or person, WhatsApp number, email, hours if any), which one is primary, and the WhatsApp message prefilled text if any. The widget will show them as buttons.
2. Approve the soft-fallback wording (propose one that names the visitor's subject, for example "I don't have the details on {subject} right now. You can ask ZIT directly:") and the no-snapshot and capacity wording.
3. The audit says the plan's search boosts, per-document caps and entity gate bypass are not implemented and the live search uses rank fusion only. Keep it simple (recommended) or add them back? Ask John, with the audit's evidence in plain words.
4. Direct FAQ rule (D17). Today: after the gate passes, if the top-ranked result is any FAQ, its stored text is returned word for word. Never several FAQs, but also no check of a `direct` flag, no similarity threshold of its own, and the ranking is by rank fusion, which does not measure quality. So a weak FAQ can win just by ranking first, and a message that mixes an FAQ topic with another question gets only the FAQ. Explain this in plain words. Recommend the D17 rule and confirm: the `direct` flag, the margin idea, what happens when two FAQs are close (recommend: no canned answer, model answers from both), and whether a direct FAQ answer also shows its approved links and contacts.
5. Snapshot recovery numbers: lock wait and failure cooldown (recommend 10 seconds cooldown).
6. How should an "apply for a category" question be answered, for example "apply for multimedia"? (Recommend: show the courses in that category and ask which one.)

**Build:** guarded on-demand snapshot load with an in-process lock, 10-second wait and 10-second failure cooldown (D14); query preparation (trim and collapse whitespace only); embedding and BM25-only degraded mode kept; relevance gate kept with its settings; soft fallback (D13); direct FAQ per D17 and John's answers, with FAQs embedded and matched on question plus variants, and FAQ chunks labelled in the prompt as official answers; approved links enforcement (D15); a `contact` block added to the response metadata (update `API_CONTRACT.md`) and rendered in the widget as email, phone-call and WhatsApp buttons; category-aware apply handling; send no more than the top three final source documents to the answer model; removal of dead search settings.

**Tests (minimum):** the existing 215 search cases still pass; gate boundary tests; degraded mode tests; concurrency test for snapshot recovery (many parallel requests, one load, cooldown honored); contact block shape tests for every response type that mentions contacting ZIT; link tests (WhatsApp redirect format, mailto, and phone-call URL); approved-links tests (an unapproved URL is stripped); FAQ rule tests (large, carefully curated synthetic set, marked `zzdrill-`): direct FAQ strong and alone is sent verbatim; FAQ plus non-FAQ result with a close margin goes to the model; two close FAQs go to the model and never both verbatim; non-direct FAQ never verbatim; FAQ topic inside a multi-intent message goes to search; boundary values of `FAQ_DIRECT_SIM` and the margin; no more than three final source documents reach the answer model; a tuning script that reruns on John's real FAQs later; widget tests rendering the contact block; `npm run verify`.

**Exit checklist:** every fallback and fast path that mentions ZIT carries contacts; recovery proven under load; FAQ rule implemented as confirmed; no more than three final source documents reach the answer model; search regression passes; turn records show gate scores and chunks; tests green; report written.

---

### Phase 6. Answer generation and streaming

**Goal:** Grounded, safe answers stream correctly, and failures end with a clean reply.

**Questions to ask:**

1. Model order and which models to use (from the two `misc/` limit files). Recommend keeping the current chain unless the Phase 3 and 4 quota usage shows a problem, since the rewriter now uses free quota too.
2. Answer style: length, tone, whether to end with a pointer to contact links. (Propose a style guide for John to approve.)
3. When the validator finds an invented link or phone number, should it strip it silently or replace the answer with the soft fallback? (Recommend: strip the item; replace the whole answer if the claim depends on it.)
4. Should the prompt include the last turns, or only the rewritten question? (Recommend: only the rewritten question plus retrieved facts, to keep answers grounded.)

**Build:** prompt assembly per the answers; model failover; streaming events (update `API_CONTRACT.md` and the widget if any event changes); answer validation; capacity reply with contacts (D12); full turn record for every path; remove dead code.

**Tests (minimum):** fake-provider matrix (failure before first word, failure mid-stream, all models down, timeout, malformed output, client disconnect); validator tests (invented URL, invented phone, approved link kept); SSE contract tests; turn record completeness for every path; a live check of at most 20 calls on 25 real questions checking that facts come from the retrieved chunks and every link is approved.

**Exit checklist:** each failure path ends with a clean reply and contacts; no unapproved link can reach the visitor; contract and widget agree; trace shows the model, tokens and latency; tests green; report written.

---

### Phase 7. Widget experience fixes

**Goal:** The widget looks and feels right, according to John's own testing.

**Questions to ask:** First ask John to list everything he finds subpar (screens, wording, spacing, behavior, phone issues). Then ask the follow-up questions needed to be sure what "good" looks like for each item, with options and a recommendation.

**Build:** a short plain-English change list for John to approve (with a static preview page if the change is visual), then the implementation. Stack rules in section 5 apply. The earlier iframe sandbox console error is investigated here only if John can reproduce it.

**Tests (minimum):** component tests for each changed component; `npm run verify`; a local playground checklist for John in the report.

**Exit checklist:** every approved change implemented; verify passes; John's checklist confirmed; report written.

---

### Phase 8. Release readiness (user-facing)

**Goal:** Everything user-facing works together and is ready for John to deploy.

**Questions to ask:**

1. The exact school website origins for the widget's `frame-ancestors` setting (the audit found placeholders).
2. How many server processes will run in production? (The in-memory limits are per process.)
3. Final values for rollout percent and the kill switch at launch.

**Build:** real `frame-ancestors` origins; readiness check fixed to compare with the real latest migration; multi-process limit decision applied; end-to-end conversation set run through the full pipeline (about 40 scripted conversations with follow-ups, greetings, injections, fee questions, apply questions, unknown questions); refreshed `API_CONTRACT.md`, `README.md`, `RUNBOOK.md`, `deploy/ENV_PRODUCTION.md` (including the Cohere settings) and a deployment handover for Render and Vercel in plain English.

**Tests (minimum):** all earlier phase tests; the 215 search cases; the end-to-end conversation set with fake providers and a live check of at most 20 calls; readiness test after the latest migration; header check for `frame-ancestors`.

**Exit checklist:** full regression green; docs accurate; handover written; John confirms.

---

## 5. Rules that apply to every phase

- **Stack:** the widget is TypeScript (strict) and Tailwind. CSS variables live only in `src/styles/tokens.css`. No hardcoded colors, pixel values or `style` props in TS or TSX. No `any`, no `@ts-ignore`. No Playwright or any browser automation. Never start Docker. The owner runs the backend with `python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000`.
- **Secrets:** never print, log or commit secrets or `.env` values. Do not edit `.env`; tell John the exact line to add. Keys by name only: `COHERE_API_KEY`, `GOOGLE_AI_API_KEY`, `GROQ_API_KEY`.
- **Free limits only:** no paid calls. Gemini and Groq limits are in the two `misc/` files. Cohere dev limits are in D5. Count live calls per phase and cache results.
- **Shared database:** there is one Supabase project and it is production. Migrations are additive with a working downgrade (check offline SQL, never run a downgrade on the live project). Mark test data `zzdrill-` and clean it up. Never delete real content, releases, chunks or audit rows. Never take the database down on purpose.
- **Scope discipline:** only the current phase. Never start the next phase without approval. Anything else goes in the Backlog.
- **Contract:** any change to API behavior updates `API_CONTRACT.md` and the widget in the same phase.
- **Credits:** do not re-audit finished work, print project trees or write status essays. Reproduce a problem first, fix, confirm. If a fix fails 3 times, change approach; after 3 failed approaches stop and ask John one clear question.
- **Never report as unfinished:** Docker, Render and Vercel deployment, real Turnstile keys, the 20 FAQs, key rotation, admin features in the Backlog.

---

## 6. Backlog (deferred, not part of any phase unless John says so)

Admin and operations items from the audit: admin settings writes are not live overrides; trace review and promote-to-eval, metrics and per-stage spans from the original plan; `OTLP_ENDPOINT` unused; admin IP allowlist empty locally; replacing the Cohere trial key and hosting the open-source alternative (John); the earlier iframe sandbox console message (Phase 7 if reproducible). The agent appends new items here as one line each, with date and phase found.

---

## 7. Decisions log (the agent appends one line per answer)

Format: `P<phase> Q<n>: <question in 5 words> -> <John's answer> (date)`

P1 Q1: Raw message retention period -> Store raw messages for 30 days (2026-11-29)
P1 Q2: Feedback comment format -> Up/down rating plus optional short, length-limited comment (2026-11-29)
P1 Q3: Phase 1 IP test scope -> Limit the test to request traces and turn records; leave existing session IP handling for Phase 2 (2026-11-29)
P2 Q1: Abuse limits and IP privacy -> No IP tracking; 10 messages per minute per session; 30 new sessions per minute app-wide; Turnstile required before public launch (2026-11-29)
P2 Q2: PII warning behavior -> Strong warning and allow sending only after visible confirmation (2026-11-29)
P2 Q3: Third-party processing and retention -> Confirmed: original messages go to third-party AI services and remain in turn records for 30 days; free-tier provider terms may allow use (2026-11-29)
P2 Q4: Live PII checks -> Emails, Nigerian and international phones, 11-digit ID-style numbers, dates of birth, best-effort name phrases, and best-effort street addresses (2026-11-29)
P2 Q5: Session expiry timing -> 30 minutes idle, 4 hours maximum age, warn 2 minutes before the first expiry (2026-11-29)
P2 Q6: Browser history limits -> Keep 10 message entries and 6,000 total characters (2026-11-29)
P2 Q7: Privacy notice wording and placement -> Approve proposed copy; show on first use and keep a reminder by the composer (2026-11-29)
P2 Q8: History overflow behavior -> Use a rolling window: remove oldest whole messages to retain the newest within both limits; oversized single messages are not saved for reopening (2026-11-29)
P2 Q9: Turnstile launch requirement -> Require Turnstile before public launch (2026-11-29)
P3 Q1: Rewriter history window -> Use the last 2 completed turns (up to 4 messages) (2026-11-30)
P3 Q2: Rewriter history source -> Backend loads history from prior turn records for the same session (2026-11-30)
P3 Q3: Rewriter model and errors -> Use Gemini 3.1 Flash Lite; on provider errors continue with the original message (2026-11-30)
P3 Q4: Rewriter timeout behavior -> Use a 3-second timeout; on timeout continue with the original message (2026-11-30)
P3 Q5: Live evaluation follow-up -> Increase timeout to 5 seconds; require at least 85% accuracy in follow-up and injection categories, and run a fresh labelled set capped at 30 free calls (2026-11-30)
P3 Q6: Accuracy target revision -> Set both follow-up and injection minimum accuracy to 80%; keep the 5-second timeout (2026-11-30)
P3 Approval -> Approved; proceed to Phase 4 (2026-11-30)
P4 Q1: Gate vocabulary and replies -> Approve the proposed whole-message greeting, thanks and goodbye vocabulary and reply pools (2026-11-30)
P4 Q2: Fast-path intents -> Contact, apply, fee, duration and requirements are fast-path candidates; scholarship, list_courses, compare and uncertain/other questions go to search (2026-11-30)
P4 Q3: Fast-path confidence rule -> Compare threshold-only, top-ranked and threshold plus margin plus other labels; prefer the cautious method based on wrong fast paths (2026-11-30)
P4 Q4: Routing accuracy target -> Run the planned labelled tests, select the optimal approach from measured results, and report the target/results without asking John for a numeric target (2026-11-30)
P4 Q5: Cohere budget warning and stop -> Warn at 80% of the monthly allowance and fail soft to search at 100%; throttle at 10 requests/minute (2026-11-30)
P4 Q6: Compatible rerank API shape -> Keep the Cohere v2 rerank request and response shape; only environment settings change (2026-11-30)
P4 Q7: Monthly usage counter persistence -> Use a shared persistent counter that coordinates processes and survives restarts (2026-11-30)
P4 Evaluation: Held-out Cohere routing -> Select threshold plus margin plus other labels: each candidate had 1 wrong fast path, so prefer the cautious gate; selected method has 3 correct fast paths and 5 missed on 25 held-out cases; top-label accuracy was 92%. Thresholds: contact 0.24206406, apply 0.07748929, fee 0.098220356, duration 0.025803376, requirements 0.085634165; minimum margin 0.017374639 (2026-11-30)
P4 Approval -> Approved; proceed to Phase 5 (2026-12-02)
P5 Q1: Contact button targets -> Use the two records in `docs/contacts/contacts.json`: `info@zibeh.ng` for email, the ZIT phone number for calls, and Mr. Ernest's number for WhatsApp; no departments, hours or prefilled message (2026-12-02)
P5 Q2: Fallback reply wording -> Approve proposed search, snapshot-unavailable and capacity wording (2026-12-02)
P5 Q3: Search scope and model context -> Keep the simpler hybrid search; send at most the top three final source documents to the answer model to reduce tokens (2026-12-02)
P5 Q4: Direct FAQ rules -> Require `direct`; start `FAQ_DIRECT_SIM` at 0.90 and validate/tune on a large carefully curated synthetic set; require a measured margin; send close FAQs to the model as official sources; include approved FAQ links and relevant contacts with direct answers (2026-12-02)
P5 Q5: Snapshot recovery coordination -> In-process `asyncio.Lock`; wait up to 10 seconds; use a 10-second cooldown after failure (2026-12-02)
P5 Q6: Category application behavior -> List matching courses in the category and ask which specific course the visitor wants (2026-12-02)
P5 D12 clarification: Contact link actions -> Amend the prior phone-link rule: ZIT's phone is a call link; Mr. Ernest's phone is a WhatsApp link (2026-12-02)

---

## 8. Status

| Phase | Name                                    | State       |
| ----- | --------------------------------------- | ----------- |
| 1     | Eyes first: request and turn records    | Approved |
| 2     | Input safety and sessions in the widget | Approved |
| 3     | Conversation memory and the rewriter    | Approved |
| 4     | The two gates and intent classification | Approved |
| 5     | Search, fallbacks and contact details   | Report ready (waiting for John) |
| 6     | Answer generation and streaming         | Not started |
| 7     | Widget experience fixes                 | Not started |
| 8     | Release readiness                       | Not started |

States: Not started, Questions asked, Building, Testing, Report ready (waiting for John), Approved.
**Current phase:** 5 (report ready; waiting for John's approval).
