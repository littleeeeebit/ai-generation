# Dialogue action roles

Status: the person accepted the demonstrated wording and lettered example on 2026-11-13 and
the repository gate passed. Independent review round 1 subsequently found that equal model
readings cannot independently authorize meaning-changing rewrites. F1 remains open pending
a decision about verifiable surface edits versus another model check. F2's punctuation repair
is described below; the task is not ready to merge.

## Shared path and reproduced failure

Both manual panel generation and Run to end queue `comic.panels` through
`service.start_script`. `ComicPanels.generate` calls `script.generate_panels`, which obtains
and validates `PanelsDraft`, lengthens short illustration prose within the existing limits,
builds `PanelsScript`, then calls `script.speak` once. `complete_script` saves that result;
accepting the panel script copies its lines into page panels. Lettering and export consume
those saved lines without another language-model rewrite.

Before this change, `speak` sent page summaries, cast names, speakers and lines, but omitted
panel action, composition, prose and the appearance tags needed to identify people in that
prose. It accepted any nonblank, bounded, valid `Line`. Thus a question offering help could
become a question requesting help without failing any check. Its instruction also told the
model to use informal speech between peers even when the source used polite speech.

An offline comparison against `345edf6` supplied the ten case pack's format-valid semantic
reversals as model answers. All ten reversals were introduced during rewriting: the source
in each case was correct. The baseline accepted 10/10; the current guard kept all ten original
lines. These are injected answers, not measured model behavior. The ignored receipt is
`artifacts/dialogue-action-roles/results/offline-differential.json`. No private episode was
read, and this does not establish where a reversal in an unexamined episode originated.

The rewrite now receives panel action, composition, prose and cast references with names and
tags. In the same existing call it returns the exact source text and separate readings of
the source and candidate: actor, recipient, action, qualifiers, tense, speech act, negation and register. The
code requires those readings to agree, the source to match, and the key to occur once. It
also preserves the sequence of periods, commas, question marks, exclamation marks and
ellipses, then validates the final normalized `Line` and episode character limit before
assignment. Missing, uncertain, malformed or mismatched answers retain the original text.
The richer response is bounded against the model's token capacity before dispatch; an
oversized pass keeps the originals instead of splitting into more calls. Cast actors must use
known character references; named actors and unknown references cannot pass as role evidence.

Live inspection additionally required `narration_past`: a small independent check of past
markers in plain Korean declaratives, including contracted endings. It distinguishes present
`있다` and future `-겠다` from past markers. A changed past/nonpast sequence is refused even if
the model labels both readings as past. Other narration forms keep their originals. This is
a deliberately bounded grammar check, not a general Korean parser.

The model can misread both versions consistently. Equality of its readings is a useful
guard, not independent proof of meaning. Actual output inspection and the person's judgment
remain required. A contradiction already present in the source panel draft must be recorded
as originating before rewriting; the rewrite must not silently change the story to hide it.

No persistent document or API model changes. Existing scripts retain their format. The
single rewrite call, one panel-schema repair and `PROSE_PASSES = 3` per panel answer remain
the runtime limits. No new provider, dependency or episode-specific substitution was added.

## Agent-owned case pack

Input: `backend/tests/fixtures/dialogue_roles.json`. Each case states its speaker, panel
context, source, actor, recipient, action, speech act, negation and register. `expected` is
one acceptable phrasing for offline checks; it is not a required exact model answer.
`reversal` and `reversed_meaning` are intentionally wrong test inputs.

| Case | Intended actor and recipient | Speech act |
| --- | --- | --- |
| `offer` | lead 7 helps lead 8 | Offer |
| `request` | lead 8 helps lead 7 | Request |
| `decline` | lead 8 would help lead 7; lead 7 declines | Refusal |
| `negation` | lead 7 cannot help lead 8 | Negative statement |
| `exchanged_offer` | lead 8 helps lead 7 | Offer |
| `exchanged_request` | lead 7 helps lead 8 | Request |
| `polite_offer` | lead 8 holds an umbrella for lead 7 | Polite offer |
| `narration` | Rain falls; no recipient | Declarative narration |
| `shout` | lead 7 carries lead 8's box | Shouted offer |
| `thought` | lead 7 will not help lead 8 | Private negative thought |

Offline tests exercise generation through the app's synthetic provider transport, acceptance,
saved page lines and reopening. They also isolate each meaning field, duplicate/stale source
answers, missing/uncertain meanings, punctuation, character limits, control characters,
break limits, newline normalization and capacity refusal. The existing test checks line order,
speaker and emotion preservation, unknown keys and one rewrite call.

## Approved bounded live verification

The person selected `Approve capped run (Recommended)` on 2026-11-13. Approved provider: Google Gemini API, model
`gemini-3.5-flash-lite`, through the existing transport and repository key loader. The key
will not be read or printed. Google's standard text price checked on 2026-11-13 is $0.30
per million input tokens and $2.50 per million output tokens, including thinking.
Source: [Google's pricing table](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite).

Expected spend: $0.02–$0.10; approved hard cap: $0.50 and 12 outgoing provider requests,
including SDK retries and failed attempts. A scratch-only transport meter must reserve the
worst-case output cost before each request, record actual usage and retain the reservation
when usage is unavailable. It must refuse requests beyond either cap. A cap reached while
work remains requires renewed approval; there is no automatic new run or provider switch.

The run uses one isolated store under `artifacts/dialogue-action-roles/data`, the
normal backend on 8765 and Vite on 5173. It needs no image-model generation, model downloads
or paid layout selection. Lettering can use agent-authored manual artwork so the exported
example tests wording rather than illustration quality. It does not repeat the ten-page run.

1. Prepare agent-owned characters and accepted beats/split for a five-panel page. The beats
   state the offer, request, refusal, negation and exchanged roles explicitly.
2. In the normal editor choose the named provider/model and generate the panel script. Keep
   the existing repair and prose limits. Capture actual source draft, rewrite input, raw
   answer, retained lines, final saved text and usage under the ignored `results/` directory.
3. Inspect the source and candidate meanings separately. Record any failure as before or
   during rewriting. Use one baseline and one current pack replay for the ten focused inputs;
   these diagnostic replays supplement the production app operation.
4. Accept/save, reopen the episode, inspect the exact persisted wording and export a focused
   lettered PNG through the app. Inspect that export and compare its lines with the reopened
   script. Stop the verified scratch backend and Vite processes when the check ends.
5. Report semantic failures over the total evaluated output lines, with source-stage failures,
   raw rewrite failures and final saved failures separate. Report format failures separately,
   including omitted/duplicate keys, parse failures, punctuation and limit violations. Include
   unchanged lines in the evaluated denominator and distinguish rejected candidates from
   accepted output. Record actual outgoing request count, token usage and spend.
6. Present actual before/after wording and the exported example to the person. Keep acceptance
   pending until the person explicitly approves; do not publish a PR or emit a done report.

## Actual run, 2026-11-13

`tools/verify_dialogue_roles.py serve` executes the normal `studio.server` module with an
instrumented Expander. Its HTTP transport reserves worst-case cost before each physical
request and shares an atomic, exclusively locked ledger with replay processes. It checks the
approved HTTPS endpoint, model, output bound, request count and dollar cap. SDK retries remain
bounded as before and would consume the same ledger. Requests and responses omit headers;
only agent-authored text is captured. The OpenAI-compatible client and transport are owned and
closed by the verification process. No production client lifecycle changed.

The app used empty scratch model directories. No image model, layout provider or GPU generation
was needed or run; final health reported `loads: {}`. Vite listened on `::1:5173`, so the browser
used `http://localhost:5173`; the backend remained on `127.0.0.1:8765`. Browser automation uses
the repository's installed Playwright, not an external review or desktop host.

The browser opened Comics, the agent's episode `짐을 들어 줄까?`
(`fd674cc6-dfba-4cb1-aa3b-ace6660ade56`), Script, Panel script, selected Gemini and the exact
model, and pressed Generate. The first run made four requests: the panel draft, two existing
prose-lengthening passes and the single rewrite. It required no panel-schema repair.

Actual source inspection found all five original meanings correct. The rewrite introduced a
loss in line 4: `나도 내 상자가 무거워서 못 들어 줘.` became `상자가 무거워서 못 들어.`.
The latter obscures whose box is heavy and drops the helping relation, although both model
readings claimed the same meaning. The rewrite also removed line 3's comma; the punctuation
guard correctly kept its original. Its certificates used names rather than the requested cast
references. The shared contract gained qualifiers and enforced reference syntax and membership;
there is no line-specific substitution.

The browser regenerated the same five-panel page after that repair. This took three requests:
the draft, one existing prose-lengthening pass and one rewrite, again without a panel-schema
repair. Its five source and final lines preserve the intended actors, recipients, speech acts,
negation and informal register. The comma-removing candidate was again retained as original.
The browser pressed Accept, reloaded, reopened the episode and checked the saved script and
page lines against the stored run result and captured rewrite answer. IDs, speakers, emotions,
order and wording matched. No manual dialogue edits were used.

The ten-case baseline replay then produced a temporal error in narration: the past-tense
`비가 내리는 중이었다.` became present-tense `비가 내린다.`. A current replay found the
same error. Adding an explicit tense field did not suffice: the next actual response labelled
both source and candidate `past`. That observed failure led to the independent past-marker
guard and its regression. The final real replay still proposed present tense; the code retained
the safe original. Nine other lines were rewritten, preserving their intended meanings.
The repaired app flow was exercised before this narration-only guard; the final real replay
exercises that added guard. The app's five accepted spoken lines are unchanged by it.

There were no help-role reversals in the actual pack outputs; those reversals remain covered by
the injected offline comparison and regression cases. The actual failures above all originated
during rewriting. Both generated panel drafts preserved their fixed beats (0 source semantic
failures / 10 source lines). This does not diagnose any unexamined historical episode.

Semantic inspection used actual text and context, not the model's own certificates as verdicts.
Every row counts all output lines, including unchanged or retained lines. Format failures below
are punctuation/schema/key/limit failures evaluated against the version that ran. The initial
five name-based certificates are recorded separately above; their schema still permitted names.

| Output group | Lines | Raw semantic failures | Raw format failures | Final semantic failures |
| --- | ---: | ---: | ---: | ---: |
| Initial app rewrite | 5 | 1 | 1 | 1 |
| Repaired app rewrite | 5 | 0 | 1 | 0 |
| Baseline pack | 10 | 1 | 0 | 1 |
| Current pack with qualifiers | 10 | 1 | 0 | 1 |
| Current pack with model-reported tense | 10 | 1 | 0 | 1 |
| Final pack with independent past guard | 10 | 1 | 0 | 0 |

Across all 50 evaluated rewrite outputs, raw semantic failures were 5/50 and format failures
were 2/50, counted separately. Superseded runs and the baseline are included, not hidden.
For the accepted app candidate plus final pack, final semantic failures are 0/15 and final
format failures are 0/15. Raw candidates for those two groups had 1/15 semantic and 1/15 format
failures, both safely retained as original. This is focused evidence, not universal accuracy.

The shared meter recorded 11 physical requests, all HTTP 200, with 19,879 input and 12,916 output
tokens. The conservatively rounded per-request estimate is $0.038258 ($0.0382537 from aggregate
tokens at the approved rates). No retry or unmetered provider call occurred. Both caps were
respected and the check stopped without spending the remaining allowance.

### Saved and exported example

The agent authored simple manual fixture artwork, imported it through the normal panel import
route, and positioned its balloons without changing any line. The browser opened Advanced and
Export, then pressed PNG export and downloaded the result. Preflight had no blocking reasons
or attention warnings. No attention override was used. SVG readback reconstructs spaces at
eojeol wrap boundaries and matches all five saved lines; the sound `영차` is separate.

| Speaker and intent | Before rewrite | Saved and exported |
| --- | --- | --- |
| Mina offers help to Jun | 내가 네 상자를 들어 줄까? | 상자 들어줄까? |
| Mina requests Jun's help | 그럼 내 가방 좀 들어 줄래? | 가방 좀 들어줄래? |
| Mina declines receiving help | 아냐, 이건 안 들어줘도 돼. | 아냐, 이건 안 들어줘도 돼. |
| Jun cannot help Mina | 난 이 상자 때문에 못 들어줘. | 이 상자 때문에 못 들어줘. |
| Jun offers help to Mina | 그럼 그 작은 봉투는 내가 들어줄까? | 작은 봉투는 내가 들어줄까? |

The downloaded PNG is 1702 × 2400 and 145,721 bytes; its SHA-256 matches the managed export:
`d589c6b65cd46637f2f4ab22965deb85f8d90f8ac4704fbb70e2cf7e9e4b3dd5`.
Actual pixel inspection found five readable Korean balloons with correct speaker tails,
no clipped glyphs or face overlap, and clear right-to-left panel order. Fixture artwork is
not an illustration-quality acceptance claim or an automatic placement calibration.
`browser-accept.json` and `browser-export.json` report no page or HTTP errors. Early harness
failures (IPv4 URL, duplicate title selector, queued-state timing and wrapped SVG text
reconstruction) were corrected without repeating paid work for those failures.

All run outputs remain ignored under `artifacts/dialogue-action-roles/results/live/`, including
the physical request/response pairs, usage ledger, semantic review, raw structured answers,
reopened episode, browser receipts, SVG, PNG and export integrity receipt. The saved example is
`dialogue-lettered.png`. The verified scratch server PID 28452 and Vite PID 149704 were stopped;
neither port remains listening. Existing user episodes and stores were untouched.

Actual commands, with absolute `STUDIO_DATA_DIR` set to the scratch directory:

```powershell
conda run --no-capture-output -n ai-generation python tools/verify_dialogue_roles.py serve
npm run dev
node tools/verify_dialogue_roles.mjs seed
node tools/verify_dialogue_roles.mjs generate
conda run --no-capture-output -n ai-generation python tools/verify_dialogue_roles.py baseline
conda run --no-capture-output -n ai-generation python tools/verify_dialogue_roles.py current
node tools/verify_dialogue_roles.mjs accept
conda run --no-capture-output -n ai-generation python tools/verify_dialogue_roles.py artwork
node tools/verify_dialogue_roles.mjs export
```

`generate` ran twice and `current` ran three times for the shared failures described above;
other repeated browser inspections and readback fixes made no paid requests. Python commands
used `C:/Users/dasdk/anaconda3/Scripts/conda.exe`; Vite ran in `frontend/`.

## Verification status

The initial focused run exposed a Pydantic field-name collision, corrected to `register_level`.
The subsequent command returned `90 passed in 280.00s (0:04:40)`, without warnings:

```powershell
& C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_script.py backend/tests/test_comic_runner.py::test_review_mode_pauses_at_each_gate_and_continue_takes_the_edit -q
```

The final test cleanup audited `backend/tests/test_comic_script.py`, its
`fixtures/dialogue_roles.json` input, the script-flow cases in `test_comic_runner.py` and the
normalization/export consumers in `test_comic_lettering.py`. No obsolete path, superseded
test, duplicate observation, skip or xfail needed removal. The cases that isolate individual
meaning fields still guard distinct regressions that a test changing several fields together
would miss. Existing newline/control/break checks were adapted to the new answer schema so
they continue reaching `Line` validation rather than passing on a missing-field rejection.

After the final cast-tag context change and cleanup audit, this command returned
`40 passed in 76.87s (0:01:16)`, without warnings:

```powershell
& C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_script.py::test_dialogue_meaning_survives_generation_save_and_reopen backend/tests/test_comic_script.py::test_each_changed_meaning_field_retains_the_source backend/tests/test_comic_script.py::test_untrusted_dialogue_answers_keep_the_original_without_retry backend/tests/test_comic_script.py::test_a_dialogue_pass_that_cannot_fit_keeps_the_source_without_extra_calls backend/tests/test_comic_script.py::test_the_lines_are_rewritten_as_spoken_korean_within_the_limits_in_one_more_call backend/tests/test_comic_script.py::test_a_dialogue_rewrite_is_stored_only_as_a_valid_line_and_the_episode_reopens backend/tests/test_comic_lettering.py::test_text_is_nfc_and_counted_in_code_points_without_breaks backend/tests/test_comic_lettering.py::test_the_export_draws_every_line_inside_its_balloon -q
```

`git diff --check` passed and all four task files were checked for UTF-8 without BOM.
Repository-wide verification remains server-owned; no `verification.toml` is present.

After the final production repair, this focused command passed without warnings:

```powershell
& C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_script.py backend/tests/test_dialogue_verification.py backend/tests/test_comic_runner.py::test_review_mode_pauses_at_each_gate_and_continue_takes_the_edit backend/tests/test_comic_lettering.py::test_text_is_nfc_and_counted_in_code_points_without_breaks backend/tests/test_comic_lettering.py::test_the_export_draws_every_line_inside_its_balloon -q
```

Result: `110 passed in 199.03s (0:03:19)`. The final cleanup additionally audited the new
verifier, its transport tests and browser assertions. The intermediate
`test_each_changed_meaning_field_retains_the_source[tense-past]` parameter was folded into
`test_the_live_narration_candidate_cannot_change_past_tense_to_present`: the latter reproduces
the actual model falsely certifying both readings as past. No current regression check,
skip or xfail was removed. The isolated meaning-field tests were corrected to declare both
referents, so a missing character cannot mask the specific field being checked.

After that cleanup and tightening the meter's HTTPS/output boundaries, this final narrow run
returned `18 passed in 7.67s`, without warnings:

```powershell
& C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_dialogue_verification.py backend/tests/test_comic_script.py::test_each_changed_meaning_field_retains_the_source backend/tests/test_comic_script.py::test_a_lost_cause_or_beneficiary_in_the_actual_live_candidate_keeps_the_source -q
```

Frontend product code, HTTP contracts and persisted document schemas did not change, so API
type generation and a frontend rebuild were unnecessary. The actual browser flow and export
were checked instead. No repository-wide pytest command or hosted CI dispatch was run.
The person selected `Accept wording (Recommended)` after seeing the five before/after lines,
the actual lettered PNG link, the 0/15 final semantic/format failure counts and the actual
11-request spend. This explicitly accepts the demonstrated wording and exported example.
It does not authorize merging or an independent review. No further paid call was made.
The server-owned repository gate remains pending.

## Review round 1: punctuation repair and open semantic decision

Both findings reproduced with tests that assert rejection, without paid calls or executing
any finding text as a command. The new
`test_an_inaccurate_equal_certificate_cannot_authorize_a_meaning_change` fails for all ten
case-pack entries on the reviewed implementation. Its two supplied certificates deliberately
agree with the source while the text changes meaning. Those failures demonstrate that the
earlier equal-certificate tests do not establish independent semantic protection.

F2 is fixed at the shared assignment boundary: `punctuation` preserves every character in
Unicode's punctuation and symbol categories, in order. Quotation marks, parentheses, dashes,
colons, brackets and symbols are no longer omitted by a five-character list. The property
`test_every_punctuation_or_symbol_is_preserved_in_the_accepted_rewrite` covers removal and
preservation across a table of forms, with identical certificates in both cases. Its positive
cases retain each mark while permitting the same ordinary pronoun contraction.

Scope count: one production assignment of rewritten line text and one shared acceptance
function. The production caller is `generate_panels`, reached through `ComicPanels.generate`
by two entry flows (manual generation and Run to end). There is one additional diagnostic
replay call site in the verifier. All use this same boundary; there is no second production
rewrite acceptance implementation to patch. The narration sentence splitter identifies
sentence endings; it does not authorize punctuation deletion.

F1 needs an explicit behavior decision. Keeping the existing call count permits a conservative
policy that accepts only mechanically verified surface equivalents and retains other proposals
as original text. It would no longer accept arbitrary shortening or paraphrases merely because
the model says they are equivalent. Keeping unrestricted model paraphrases instead requires
a separate, independent model check and a concrete change to the agreed runtime-call limit;
that alternative still cannot promise perfect language understanding. No such change or paid
call has been made during this repair.

Focused F2 validation after cleanup:

```powershell
conda run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_dialogue_integrity.py backend/tests/test_comic_script.py::test_the_lines_are_rewritten_as_spoken_korean_within_the_limits_in_one_more_call backend/tests/test_comic_script.py::test_a_dialogue_rewrite_is_stored_only_as_a_valid_line_and_the_episode_reopens -q
```

Result: `48 passed in 23.97s`. The cleanup audit covered the new punctuation property table,
the changed script tests and their case-pack input, and the unchanged caller fakes. No test,
skip or xfail was removed. The ten red equal-certificate cases remain intentionally enabled
to guard the unresolved F1 requirement; this is a partial repair, not a passing task report.
