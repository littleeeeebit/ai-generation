# Dialogue action roles

Status: implementation and offline preparation. Paid verification, browser operation, the
lettered example and the person's acceptance are pending. This is not a completion receipt.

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
the source and candidate: actor, recipient, action, speech act, negation and register. The
code requires those readings to agree, the source to match, and the key to occur once. It
also preserves the sequence of periods, commas, question marks, exclamation marks and
ellipses, then validates the final normalized `Line` and episode character limit before
assignment. Missing, uncertain, malformed or mismatched answers retain the original text.
The richer response is bounded against the model's token capacity before dispatch; an
oversized pass keeps the originals instead of splitting into more calls.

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

## Proposed bounded live verification

Spending approval has not been granted. Proposed provider: Google Gemini API, model
`gemini-3.5-flash-lite`, through the existing transport and repository key loader. The key
will not be read or printed. Google's standard text price checked on 2026-11-13 is $0.30
per million input tokens and $2.50 per million output tokens, including thinking.
Source: [Google's pricing table](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite).

Expected spend: $0.02–$0.10; proposed hard cap: $0.50 and 12 outgoing provider requests,
including SDK retries and failed attempts. A scratch-only transport meter must reserve the
worst-case output cost before each request, record actual usage and retain the reservation
when usage is unavailable. It must refuse requests beyond either cap. A cap reached while
work remains requires renewed approval; there is no automatic new run or provider switch.

The proposed run uses one isolated store under `artifacts/dialogue-action-roles/data`, the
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
