# Phase 11 — Hosted layout Choice

Goal: choose a layout with hosted Jev using the deterministic shortlist and a typed Choice, while keeping manual and generated fallback paths.

Prerequisite: [Phase 10](10-layout-geometry.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Filter then typed Choice; compare Jev and Mica on identical questions later; `none fit` invokes deterministic generation; no model call for bubble shape.

## Verified facts (2026-09-27)

- [TypeSafe API reference](https://docs.typesafe.ai/api.md) documents `POST /v1/systemone`, `state`, named `questions`, choice criteria and answers with probabilities; documented choices are capped at 255.
- The repository already pins `typesafe-sdk` 0.7.1 in [requirements.txt](../../../requirements.txt). Reuse it. Hosted model aliases may change; record returned concrete model IDs.

## Scope

In: One layout question builder, Jev adapter, key configuration through existing settings, result provenance and a layout review gate.

Out: Mica runtime until phase 12; semantic judging of dialogue or bubble shapes; automatic hidden fallback between local and hosted providers.

## Repository changes

```text
backend/studio/comic/choice.py       question builder and Jev adapter
backend/studio/recipes/comic.py      comic.layout
backend/studio/settings.py           TypeSafe key/settings plumbing
backend/studio/api/app.py            existing settings schema integration
frontend/src/Settings.tsx            masked key control
frontend/src/comic/LayoutPicker.tsx  choose/review/provider status
backend/tests/test_comic_choice.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Freeze the comparable question format

Send geometry descriptions and compact page intent: shot/action, dialogue lengths, emphasis and turn hook. Include no image, full character sheet, personal note or unnecessary dialogue. Assign choices L01..L12 plus NONE, with exact layout IDs in a sidecar mapping. Stable JSON serialization and a question-version hash are shared by both adapters. Limit context to a size compatible with phase 12’s 4096-token default; if too large, reduce descriptive verbosity deterministically before sending either provider.

### 2. Call the existing SDK

Use the documented shape with one named `layout` Choice. Store requested alias, returned model ID, choice, probabilities, confidence, latency and question hash. Validate that the chosen label belongs to the sent criteria and all probabilities are finite. NONE chooses phase 10 fallback. Timeout/429/transport errors are visible retryable failures; retry only bounded transient errors, never manufacture an answer.

### 3. Gate the result

Queue `comic.layout` for a page or selected pages and attach results under revision/input-hash checks. Show the chosen geometry alongside alternatives, provenance and confidence without presenting probability as quality. Accept page layouts individually or all completed pages. A manual override is stored as manual, not a model answer. Key configuration uses the existing masked settings write path; never echo/read `.env` in development checks.

## Request, response and stored shapes

```json
{"model":"jev-latest","state":{"page_intent":{},"layout_descriptions":{}},"questions":{"layout":{"type":"choice","instructions":"Choose the best page layout; NONE if unsuitable.","criteria":{"L01":"...","NONE":"No candidate fits"}}}}
```

Expected response: `{model, answers:{layout:{type:"choice",choice,probabilities,confidence}},usage}`. Store `LayoutChoice {provider,question_version,question_hash,choice,layout_id,model,metrics}`; never persist the API key.

## Checks

### Automated

Use recorded synthetic response shapes to test NONE, unknown choice, missing answer, malformed probabilities, timeout, absent key and stale page response. Assert one builder produces stable identical state/criteria across adapters. Verify no image paths, full sheets or keys enter persisted questions.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. In the scratch app enter the provider key through Settings without recording it, request a layout for an agent-written page, inspect candidates and accept. Pick another candidate manually and verify provenance changes. Exercise missing-key UI using a clean scratch configuration. If no usable key is available, record the hosted call as unverified and keep manual selection working.

## Exit criteria

Jev can select and gate a layout through the frontend with inspectable provenance; all failures preserve manual/fallback usability. The exact comparison question format is ready for Mica.

## Risks

Provider alias drift can invalidate comparisons; phase 12 caches the concrete returned model version. Hosted calls send only the explicitly selected page intent, and no silent network fallback is allowed.

## Outcome (2026-09-28)

### As built

| Item | What it is |
| --- | --- |
| Question | `choice.question(intent, candidates, fallback, page_hash)`, `VERSION` 1. `state.page_intent` holds the side, turn hook and emphasis hint, and per panel in reading order its shot, angle, action tags, each written line's length and its emphasis. It holds no line text, prompt, sheet, note or image, and no cast list. The turn hook, emphasis hint and action tags go as written, since the plan sends the turn hook and action, so a character name written into one of them goes too. Keys with no value are left out. `state.layout_frames` gives one line per label: `n: x.06-.94 y.05-.49 square 50%; …`. The `layout` Choice offers L01…Lnn (the phase 10 shortlist in order, at most 12) plus NONE, each described by its template's description. The sidecar `mapping` (label → layout id, NONE → the `gen-` fallback) and `frames` (label → polygons) are not sent. `hash` is the digest of what is sent plus the mapping. `input_hash` covers the version, `RANK_VERSION`, the library manifest hash, the rank intent and the page intent |
| Size | `BUDGET` 3072 estimated tokens (4096 for Mica's template and answer in phase 12), `TOKENS_PER_BYTE` 0.6 of the sorted UTF-8 JSON. It is shortened in steps, the same for every provider: 1 cuts hooks, hints and action tags to 60 characters; 2 drops each frame's shape and share; 3 drops those texts; 4 sends no frames. Anything still over the budget is a `ChoiceError`. On the shipped library every count from 1 to 8 keeps its frame coordinates: 8 panels fit at level 2 without script text, and at level 3 with 200-character texts |
| Adapter | One `TypeSafeClient` per run, created in the job's thread and closed with `with`, `model="jev-latest"`, 20 s per attempt, `RetryPolicy(max_retries=2, timeout=45)`; the SDK retries only 408/429/5xx, timeouts and dropped connections. The answer is checked: the label must be offered, and the confidence and every probability must be finite values in 0–1 over offered labels. Otherwise it is a `ChoiceError` with a message that never contains the key. Stored `LayoutChoice`: provider, question_version, question_hash, input_hash, choice, layout_id, frames, model_requested, model, confidence, probabilities, seconds and input/output tokens |
| Job | `POST /comics/{id}/runs {stage:"layout", page_ids}`: 422 without the key, or when no page has a question (no library layout for that count); 409 on revision; one layout run per page at a time. `comic.layout` asks page by page and stores each answer or error as it arrives. It checks for cancel before and after each call, so an answer that arrives after Cancel is dropped. The run ends `review`, or `failed` when no page was answered. The job holds no GPU |
| Gate | `POST /comics/{id}/stages/layout/accept {expected_revision, layouts:[{page_id, question_hash}]}`. 409 when a newer answer came or the page changed since it was asked; 422 until the page is laid out as the answer. Accepting again changes nothing. `accepted {run_id, layout_id, choice, question_hash, revision}` is kept per page. A page's status is `accepted` only for the run that was accepted, so asking again puts it back in `review`. `source` is `jev` while the page carries the accepted layout and `manual` for any other layout |
| Key | `TYPESAFE_API_KEY`, a `secret` row in the existing Settings list (masked, "set · type to replace"). `.env.example` lists it. `layout_chooser {provider, model, key_set}` is on the episode. No Settings.tsx or app.py change was needed: the screen renders the `Var` list |
| Frontend | ▦ "Suggested for this page" now opens with the "Jev's choice" card: provider and model, status, the answer's thumbnail and label, "Jev's confidence in its pick N%", the returned model, seconds and input tokens, then Accept / Ask Jev (Ask again) / Ask for every page / Accept all N answered pages / Cancel. Accept applies the answer's frames through `applyLayout` (undoable), saves, then accepts. The card Jev picked is outlined and labelled "Jev's pick" among the alternatives. The page line reads "· chosen by Jev (Lxx)" or "· picked by hand". Without a key a note points to Settings, Ask is disabled and the cards stay pickable |

### Measured in the app

Backend on 8765 with a scratch data dir and the key from the repo `.env` (the user's choice; it was never read or echoed). Frontend on the running Vite at 5173, driven over CDP. The scratch episode "Scratch layout choice" was written by an agent script: page 1 has 4 panels (wide, close-up, full body, bust; 1, 2, 0 and 1 lines) and page 2 has 3 (bust, close-up, wide).

- Missing key (empty scratch env file): the card showed the Settings note, Ask was disabled, and a hand-picked card applied.
- The first question form (frames described in words) came to 2738 tokens for page 1 by Jev's count and needed shortening level 2. At 5–8 panels it did not fit at all, so the compact frame lines replaced it.
- Size estimate: the compact form at the old `bytes / 2` estimated 2091 and 1832 tokens; Jev counted 2436 and 2109, which is 0.58 tokens per byte. After the change to 0.6, the estimates were 2277 and 1991 against 2292 and 1984.
- Answers: jev-1.13.0 answered each call in 0.2–0.35 s with 132 output tokens. All five asks (three on page 1, two on page 2) chose NONE at confidence 0.18–0.40. Last round, page 1: NONE 0.26, then L01 0.15, L11 0.11, L06 0.10. Page 2: NONE 0.30, then L02 0.11, L06 0.08. Jev spreads its probability almost evenly; phase 12 compares Mica on these same questions.
- Accept on page 1 applied `gen-601fd0642448` (2 × 2, read right to left) and saved it at rev 15; the line read "chosen by Jev (NONE)".
- Asking for every page again first showed page 1's new answer as already accepted, because the status only compared question hashes. Fixed so a page is accepted only for the run that was accepted; the card now reads "To review" with "Laid out as an earlier answer (NONE), accepted at rev 15".
- "Accept all 2 answered pages" accepted both pages in one save at rev 21.
- Card 3 (`mz-bddcc83d7a96`) picked by hand on page 2 and saved at rev 22 gave `source: manual`, and the line "picked by hand". The card read "Laid out by hand since; Jev's answer stays on record", and `accepted` still named NONE at rev 21.
- Settings: the TYPESAFE_API_KEY row is a password input, empty, "set · type to replace".
- Layout: the card fits the 305 px inspector with nothing past its edge. In a 400 px same-origin iframe, `scrollWidth` is 400, the card is 353 px, and no element passes the right edge.
- Cancel could not be pressed live, since Jev answers in a third of a second. The test holds the stub's answer, cancels, then releases it.

Found in review, round 1:

- Accept applied the answer over unsaved edits and saved them before the server checked it. A
  panel added since the answer was asked would be dropped, and an edit that stales the answer
  was saved even though the accept then failed with 409. Accept now refuses while the draft is
  unsaved ("Save your edits first") and, as a card pick does, refuses when it would drop panels
  holding work. Live: a title edit and then Accept were refused with nothing saved; Save (rev 26)
  and then Accept were accepted (rev 27).
- An answer from a run still asking, or from a cancelled one, read `review` and could be accepted.
  As for renders, only a finished run's answer can be accepted now: the page reads the run's own
  status (`running`, `cancelled`, `failed`) with its answer shown, and accept is a 422.

Tests: `test_comic_choice.py`, 13 tests and 22 cases. They cover:

- one builder giving an identical question, and exactly that question sent with a Bearer key;
- no sheet tags, prompts, line text, cast names, key or image paths in the stored run;
- accept only after applying the answer, idempotent, then a hand pick reading manual, and a new answer to the same question waiting for review;
- an answer after cancel being dropped, and an answer from a running or cancelled run never accepted;
- NONE taking the generated layout;
- an unknown label, a missing answer, a probability of 1.5, an unknown probability key, NaN and missing fields, each a failure after one call;
- a timeout, 429 and connect error, each retried 3 times, 401 once, and 503 then success;
- no key giving a 422 with nothing sent, and the settings row being a secret;
- a shot edit making the answer stale (409), and a newer answer superseding an old hash (409);
- a page with nothing to ask refused alone and recorded as failed in a mixed run;
- 1–8 panels fitting the budget with coordinates;
- the shortening steps, and the error when the budget is too small.

The gate: the full backend suite gives 524 passed. Frontend `npm test` gives 46 passed, `tsc -b` is clean and oxlint adds no new warnings. `ruff check` is clean on the changed files; the 43 findings elsewhere were there before.

### Deliberate cuts

- The key is not entered through Settings in this live run. The user put it in the repo `.env`, and the Settings row was checked as masked and set. Entering a key there writes `Settings.env_path` (the same `.env`) through the screen studio phase 10 built.
- Accept sends only `question_hash`. A newer answer to the same question passes the hash check, but the page must still carry the answer's layout, so nothing unapplied is accepted.
- Status reads the accepted run, not the page's layout: a page accepted and then laid out by hand stays `accepted`, with `source: manual` saying so.
- Questions are built on the request thread from the stored page. The library manifest hash is read on the event loop (`_layout_hashes`) and is cached after the first load.
