# Dialogue action roles

Status: the primary generation prompt now leads with native Korean dialogue guidance, and
the secondary Kiwi/BM25 check permits contextually recoverable personal-pronoun ellipsis.
The latest prompt completed paid app verification from story-only input, save/reopen and two
focused lettered previews on 2026-11-13. The person explicitly accepted both the newly generated
dialogue and the actual rewrite examples at implementation commit `918009c`. The receipt below
records that judgment; repository final verification remains server-owned.

## Current requirement: native Korean first, secondary keyword checks

The person clarified that repeated first/second-person subjects also create translationese.
Korean can leave a speaker, listener or possessor implicit when the scene supplies the referent;
its natural topic/focus order does not require an English-style subject at the start. The
implementation therefore changes both stages, rather than preserving those words through a
literal comparison and only shortening particles later.

The primary panel-generation system message now starts with Korean writing guidance and
role-distinct examples: a subjectless offer, a subjectless request, a refusal and a contrast
that legitimately keeps an explicit subject. It tells the writer to understand the scene's
action and help direction, omit recoverable references and use Korean topic/focus order.
Contrast, third parties, ambiguous references, register and event information remain explicit
when needed. The English image/schema instructions follow as a separate section. The
existing dialogue pass reviews the result without assuming it must be translated from English,
and does not add pronouns to an already concise line.

The primary guide is 194 estimated tokens. The existing 18-panel local-budget regression
still fits 32,768 tokens; neither context size nor runtime call/repair limits increased.
The same primary instructions reach hosted and local transports, including the no-lead case.
No persistent or HTTP model changed.

The secondary boundary receives the actual line speaker, panel cast and emotion from the
stored script. For a simple two-person helping predicate, Kiwi's two readings must support
the same speaker/listener binding. It can then compare an omitted first-person subject,
an omitted listener subject in a request, and a recoverable personal object. Named actors,
contradictory actors, contrast markers, ambiguous casts, narration viewpoint and unverified
possessors remain protected. It also handles an object before the subject; it does not require
English subject-first order. A candidate cannot add more redundant personal references than
its source. These checks use caller context and grammatical evidence, not a model certificate.

BM25 retrieves matching canonical keywords; ordered action words, helping relation, endings,
negation, tense, punctuation and valid-line constraints still decide whether a rewrite is
safe. The earlier particle and progressive reductions remain. Primary generation can naturally
omit an already established owner; the secondary rewrite keeps an explicit possessor when
its local checks cannot verify that omission. This is bounded contextual rewriting, not a
claim that keyword similarity proves arbitrary Korean semantic equivalence.

The old app fixture explicitly required pronoun-heavy draft sentences. Those directives have
been removed: the prepared app flow now supplies only events, roles and visual context, with
no sample dialogue to copy. The next paid check must inspect raw primary dialogue separately
from rewrite proposals, then save/reopen and export the result. Earlier PNGs remain historical
evidence and do not establish acceptance of this generation-first requirement.

## Previous particle/predicate repair (before the generation-first clarification)

The person clarified that redundant Korean grammatical particles and predicates must actually
be removed. The prior four-contraction restriction did not meet that naturalness requirement.
The shared guard now canonicalizes three additional grammar families before BM25 retrieval
and ordered-word comparison:

- An object-case particle may be omitted in a simple sentence with one explicit actor and
  one main predicate chain. Both ordinary subject markers and a personal-pronoun topic
  subject are recognized. Subject, possessor, recipient and contrast markers stay intact.
- The extra `가` in an ability expression such as `할 수가 없다` may disappear. The ability
  operator and its negation stay; `도`, `만` and `밖에` are not stopwords.
- The duplicated progressive frame `하고 있는 중이다` may become `하고 있다`. Eight supported
  endings preserve present/past, informal/polite/formal register and ongoing aspect. The
  main action and beneficiary auxiliaries are not removed.

Kiwi's two best readings must agree on every character-span edit. Predicate reductions run
before particle analysis, so combined edits see the same intermediate sentence. Recognized
auxiliary chains remain in the text even when Kiwi tags an auxiliary as a lexical verb in
its alternate reading. Lines containing quote/bracket tokens keep their wording during
grammatical rewriting, because changing literal spelling can change what is being quoted.
Unchanged pronoun spellings do not prevent an independent, verified predicate reduction;
changing a pronoun contraction still requires agreement in both spellings.

BM25 uses the resulting canonical keywords, then the guard requires equal ordered canonical
morphemes and wording. Keyword ties, model certificates and a general similarity threshold
cannot authorize deletion. The caller still checks source identity, punctuation/symbols,
the final normalized line and existing limits before the shared assignment. No model call,
repair limit, HTTP contract or stored-document format was added or changed. Unrecognized
paraphrases retain their original wording. This is a bounded grammar policy, not permission
to delete any predicate that sounds verbose.

## First replacement guard (superseded by the clarification above)

The person selected verifiable surface edits and specifically required keyword BM25 with
Kiwi Korean morphology. The local guard accepts four whole-word pronoun contractions
(`나는` / `난`, `너는` / `넌`, `나를` / `날`, `너를` / `널`) and whitespace-run changes.
Broader paraphrases keep their original text, even if a human might accept their meaning.
This is an intentional reduction in rewriting, not a general Korean semantic-equivalence
claim or a new dialogue editor.

The shared `script.speak` boundary first checks the exact source, unique line key, all Unicode
punctuation and symbols in order, the normalized `Line` validators and the episode character
limit. Only these final, valid candidates enter `dialogue.surface_edits`. It uses Kiwi's
CPU-only analyzer to form keywords and an in-memory BM25 Plus index of the current script's
source lines. A candidate's own source must be a highest-scoring match; ties do not authorize
acceptance. The code additionally requires identical ordered morphemes, particles, endings,
and canonical wording, including word boundaries and punctuation positions. Canonical wording
expands only the four listed contractions and normalizes whitespace runs. Both of Kiwi's two
best readings must agree on each pronoun and particle, in both spellings, before expansion.
A missing keyword set, changed word, reordered role, negation, tense, register, ending or
unverified contraction retains the source. Unchanged lines need no local analysis.

The model no longer produces semantic certificates. The old self-certificate schema and
special-case narration suffix parser are removed; they are not fallback acceptance routes.
False, equal certificates supplied as obsolete extra fields cannot authorize a rewrite.
The existing single rewrite call, one panel-schema repair and at most three prose-lengthening
passes per answer remain unchanged. No new semantic-model call or automatic retry is added.
The smaller internal response budget reflects the removed certificates. Stored scripts and
HTTP contracts are unchanged, so existing episodes remain readable and API type generation
is unnecessary.

`requirements.txt` pins `kiwipiepy==0.24.1`, `kiwipiepy_model==0.24.0` and `rank-bm25==0.2.2`.
All three installed distributions declare Apache-2.0 in their package metadata.
The linguistic model ships with the installed package; the guard downloads nothing and uses
no GPU. One lazy process-wide analyzer uses one CPU worker, retains no text cache, and serves
ephemeral per-call indexes. The final 384-line capacity probe (16 pages × 8 panels × 3 lines)
accepted all 384 verified contractions in 2.339 seconds including initialization, with
585.46 MiB peak process working set and zero GPU work. This fits the 64 GiB / eight-core host;
it is a capacity measurement, not a performance comparison with the old model check.

Primary references used for the integration are the
[Kiwi API documentation](https://bab2min.github.io/kiwipiepy/) and the
[BM25 implementation](https://github.com/dorianbrown/rank_bm25/blob/master/rank_bm25.py).
The identical-keyword regression proves why retrieval alone is insufficient: two exchanged
roles get equal, positive BM25 scores but the independent ordered/surface check rejects the
candidate. Quoted contractions and a verb/pronoun homograph also retain their originals when
Kiwi's readings disagree. The finite edit rules do not promise unrestricted language
understanding; a broader future policy needs independent verification, not a similarity
threshold or another certificate from the same writer.

Scope count remains one shared production assignment and one production caller
(`generate_panels` through `ComicPanels.generate`), reached by two user flows: manual panel
generation and Run to end. One additional diagnostic replay call site invokes the same guard.
There are zero other production rewrite acceptance implementations to patch for either rule.
Existing saved episodes are not rewritten automatically.

## Initial implementation and reproduced failure (superseded)

This section and the first live receipts describe the implementation reviewed in round 1.
The current acceptance policy above supersedes its model-certificate checks.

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

## Review round 1: initial reproduction and partial punctuation repair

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

At this partial-repair checkpoint, F1 needed an explicit behavior decision. Keeping the existing call count permits a conservative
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

## Review round 1: approved bounded verification of the replacement guard

The person selected the conservative option with Kiwi and keyword BM25, then approved Google
Gemini API model `gemini-3.5-flash-lite`, an estimated $0.02–$0.10, and a fresh hard cap of
$0.50 and 12 physical requests including retries. This approval covers verification, not
acceptance of the resulting wording. A separate data directory and ledger under
`artifacts/dialogue-action-roles/review-r1/` preserve the original eleven-request ledger.
The wrapper loads credentials through the app without printing them, then points Settings
at an empty, agent-owned environment file. Its existing HTTPS/model/output/request/spend
guards remain tested; no SDK retry bypasses the physical-request meter.

The backend used `review-r1/data`, an empty owned model directory, `STUDIO_COMPILE=0` and port
8765. Vite used 5173. No private store, LoRA metadata, GPU generation or paid script/layout
provider other than the specifically approved panel/rewrite calls was inspected or invoked.
The agent authored and accepted manual beats and a five-panel split, then operated a visible
browser: Comics → owned episode → Script → Panel script → Gemini → approved model → Generate.
The real queue reached review. The three requests were one panel draft, one prose-lengthening
pass and one dialogue pass; no schema repair or additional semantic call occurred.

The actual five source lines already expressed the intended roles. The rewrite proposed no
change to them. Clicking Accept, reloading and reopening preserved the complete script and
the lines copied into page panels. The isolated episode is
`22ad1aa0-1d35-4133-adb1-6bfe3baf9156`.

| Speaker / intent | Before rewrite | Saved and exported |
| --- | --- | --- |
| Mina offers to help Jun | 내가 네 상자를 들어 줄까? | 내가 네 상자를 들어 줄까? |
| Mina asks Jun for help | 내 가방 좀 들어 줄래? | 내 가방 좀 들어 줄래? |
| Mina declines help | 아니, 이건 안 들어 줘도 돼. | 아니, 이건 안 들어 줘도 돼. |
| Jun cannot help Mina | 나도 이건 못 들어 주겠는데. | 나도 이건 못 들어 주겠는데. |
| Jun offers to help Mina | 그럼 그 봉투는 내가 들어 줄까? | 그럼 그 봉투는 내가 들어 줄까? |

One further approved request replayed the tracked ten-case pack through the same production
rewrite function. It accepted `나는 네 짐을 들어 줄 수 없어.` → `난 네 짐을 들어 줄 수 없어.`
and left the other nine final lines unchanged. The thought-line answer copied its source
incorrectly; the source-identity guard retained the safe original. Its proposed text itself
matched the original, so this is a format/identity failure, not a semantic reversal. All ten
actual outputs were inspected against the pack's actor, recipient, act, negation and register.

| Evaluated output | Lines evaluated | Semantic failures | Format/identity failures |
| --- | ---: | ---: | ---: |
| App's raw panel draft | 5 | 0 | 0 |
| App's raw rewrite proposals | 5 | 0 | 0 |
| Pack's raw rewrite proposals | 10 | 0 | 1 |
| Final app + pack lines | 15 | 0 | 0 |

Thus raw evaluated text has 0/20 semantic failures, separately from 1/20 format/identity
failures; the rewrite-only denominator is 15. Final output has 0/15 of either failure kind.
Unchanged source lines are not counted again as new model output. The prose-lengthening
response contains no dialogue and is excluded. These bounded observations do not establish
general Korean semantic accuracy or automatic visual quality for a whole episode.

Simple agent-authored fixture artwork was imported through the app's existing route and
lettered without changing dialogue. Through Advanced → Export PNG, the browser downloaded a
1702 × 2400 image. Export preflight returned no blocking items or attention items. Readback
of the canonical page SVG matched all five saved lines and the separate sound effect. Visual
inspection found readable fitted Korean text, right-to-left tiers, a dominant final panel,
tails toward the correct speakers and no head intersections. This is a dialogue/export
fixture, not a claim of generated comic-art quality or automatic placement acceptance.

The actual PNG is `review-r1/results/live/dialogue-lettered.png`, SHA-256
`8e90b9898273de1d7d219be2a85966910152da72860a63d0333cddeeb4b38162`.
The three browser action receipts (`generate`, `accept`, `export`) record zero page or HTTP
errors. Generated/reopened episode JSON, model messages and raw answers, current-pack results,
meter entries, screenshots, canonical SVG and export readback stay ignored alongside it.

Actual use stopped at four successful physical requests: 6,756 input tokens, 2,658 output
tokens, rounded ledger cost $0.008675. No verification call was made after the evidence was
complete; the unused cap is not permission for another acceptance run. The original ledger
was neither reset nor reused. Acceptance of the new five-line example and retained-wording
policy remains pending and no new completion report is issued yet.

## Final repair test cleanup and focused checks

After the production code was final, the cleanup audit covered
`backend/tests/test_comic_script.py`, `backend/tests/test_comic_dialogue_integrity.py`,
`backend/tests/test_dialogue_verification.py`, their tracked case-pack fixture, the provider
fakes, and the one-page situation-to-export caller in `backend/tests/test_comic_runner.py`.
The pack's `expected` strings remain broader proposed paraphrases from the initial policy;
current persistence tests require their original wording to survive, rather than silently
allowing them under the new policy. Separate positive tests and the actual ten-case model
output demonstrate permitted contractions. Obsolete certificate mapping in the API fake was
folded into a current-schema response. The actual lost-beneficiary regression now supplies
identical inaccurate certificates, matching the review's stronger failure condition.

Removed obsolete tests:

- `test_each_changed_meaning_field_retains_the_source`: seven comparisons of model-authored
  certificate fields. That schema and acceptance path no longer exist. Ten inaccurate-equal
  certificate regressions, independent role/grammar properties and save/reopen tests remain.
- `test_narration_past_markers_include_contractions_and_exclude_lexical_itda`: seven tests of
  the removed suffix parser. Past/present/future changes, narration fragments and the actual
  misleading model answer remain covered at the current acceptance boundary.
- Four rows of `test_untrusted_dialogue_answers_keep_the_original_without_retry`
  (`uncertain`, `missing_meaning`, `unknown_actor`, `named_actor`): formats belonging to the
  removed certificate schema. Duplicate keys, source mismatch, punctuation, blank text,
  length/break/control limits and false equal certificates remain tested.

No active regression was skipped or weakened, and no skip or xfail was added or removed.
The final command was `conda run --no-capture-output -n ai-generation python -m pytest`
with the following affected nodes and `-q`:

```text
backend/tests/test_comic_dialogue_integrity.py
backend/tests/test_dialogue_verification.py
backend/tests/test_comic_script.py::test_an_inaccurate_equal_certificate_cannot_authorize_a_meaning_change
backend/tests/test_comic_script.py::test_dialogue_meaning_survives_generation_save_and_reopen
backend/tests/test_comic_script.py::test_a_lost_cause_or_beneficiary_in_the_actual_live_candidate_keeps_the_source
backend/tests/test_comic_script.py::test_the_live_narration_candidate_cannot_change_past_tense_to_present
backend/tests/test_comic_script.py::test_untrusted_dialogue_answers_keep_the_original_without_retry
backend/tests/test_comic_script.py::test_a_dialogue_pass_that_cannot_fit_keeps_the_source_without_extra_calls
backend/tests/test_comic_script.py::test_the_lines_are_rewritten_as_spoken_korean_within_the_limits_in_one_more_call
backend/tests/test_comic_script.py::test_a_dialogue_rewrite_is_stored_only_as_a_valid_line_and_the_episode_reopens
backend/tests/test_comic_runner.py::test_run_to_end_goes_from_the_situation_through_every_export[1]
```

Result: `118 passed in 117.77s (0:01:57)`. This includes ten false-equal-certificate cases,
44 punctuation/symbol cases, independent contraction/grammar/BM25 properties, current
response formats, persisted-script readback and the Run to end caller. An earlier whole-file
focused run returned `93 passed in 233.32s` for `test_comic_script.py`, before the final
contraction-ambiguity refinement and cleanup. It is not presented as a final-code full run.

`ruff check` passes for the new dialogue module and integrity tests. Across the five affected
Python files it still reports two existing findings outside this repair: an unused craft
tuple binding and the verifier's explicitly pinned baseline-source execution. Import cleanup
introduced no new lint finding. `git diff --check` passes. No `verification.toml` is present;
no whole-directory pytest, repository gate or CI dispatch was run. Server-owned final
verification remains pending, as does the person's new wording acceptance.

## Actual particle and predicate reductions, 2026-11-13

The continuation used the same approved Gemini model and the same durable review-round
ledger, with four requests already recorded. It did not reset the 12-request / $0.50 cap.
New records live under `review-r1/results/grammar/`, the new owned store is
`review-r1/grammar-data`, and Settings uses `review-r1/grammar-provider.env`. Previous data,
requests, examples and the original task's separate ledger remain intact.

The agent-authored beats specify five raw lines so the normal panel-generation flow can
demonstrate actual reductions rather than accepting already-short dialogue. The first app
attempt generated correct sources and valid shortened candidates, but retained the last two:
the guard handled ordinary subject markers and missed the explicit topic subject in `나는`.
Two correct-outcome regressions reproduced those refusals before the shared repair. The
repair recognizes the topic subject and retained auxiliary/modal chain; it does not substitute
episode text. The first attempt's generated script and browser receipt/screenshot are retained
under `grammar/attempt1/`, and its three raw calls remain in the ledger and call capture.

After restarting the backend, the agent used the same visible app controls to generate again.
Both app attempts used one draft call, one prose-lengthening call and one rewrite call, with
no schema repair or additional semantic-model stage. The second attempt accepted all four
shortenings and kept the refusal line unchanged:

| Intent / speaker | Actual source | Saved and exported |
| --- | --- | --- |
| Mina offers Jun help | 내가 네 상자를 들어 줄까? | 내가 네 상자 들어 줄까? |
| Mina asks Jun for help | 네가 내 가방을 들어 줄래? | 네가 내 가방 들어 줄래? |
| Mina declines help | 아냐, 괜찮아. | 아냐, 괜찮아. |
| Jun cannot help Mina | 나는 네 상자를 들어 줄 수가 없어. | 난 네 상자 들어 줄 수 없어. |
| Jun recalls helping Mina | 나는 네 짐을 들어 주고 있는 중이었어. | 난 네 짐 들어 주고 있었어. |

The final line is a past-progressive thought, matching its generated speaker/emotion metadata;
neither the rewrite nor the export turns it into a present action or an offer. The owned
episode is `705fa351-dde6-4643-b67a-1ecc01c4fb4f`. Accept, reload and reopen preserved the
entire script and the page-panel lines. Fixture art shows Jun holding the carried box in the
recollection. Advanced → Export PNG produced a 1702 × 2400 page. Canonical SVG readback matches
the five shortened lines plus the separate sound effect, and preflight has no blocking or
attention items. Visual inspection found fitted text and the correct speech/thought anchors
without head intersections. This remains a manual dialogue/export fixture, not automatic
art-generation or placement evidence.

The new PNG is `review-r1/results/grammar/dialogue-lettered.png`, SHA-256
`b5865c651be17ea177049179ea28a45eb05a9ca19eaee0223a88636ef440c14f`.
Generate, accept/reopen and export browser receipts record no page or HTTP errors.

The tracked pack now contains fourteen cases, adding successful object-particle offer/request,
ability-particle and past-progressive reductions with explicit intended roles and acts.
One further real rewrite call accepted ten shortened lines, left three unchanged, and retained
one otherwise valid but unsupported narration paraphrase. That retained source keeps its
past/progressive meaning. Unsupported grammar is a coverage limitation, not a semantic or
format failure. All fourteen actual proposals and final lines were inspected individually.

| Output evaluated in this continuation | Lines | Semantic failures | Format failures |
| --- | ---: | ---: | ---: |
| Two app drafts | 10 | 0 | 0 |
| Two app rewrite answers | 10 | 0 | 0 |
| Fourteen-case rewrite answer | 14 | 0 | 0 |
| Final saved app + pack lines | 19 | 0 | 0 |

Raw evaluated dialogue is 0/34 semantic failures and separately 0/34 format failures.
Rewrite-only raw dialogue is 0/24 for each; final saved/evaluated dialogue is 0/19 for each.
The first attempt's two safe but overly conservative refusals are recorded separately above.
Together with the earlier replacement-guard run, this approval's raw denominator is 54 lines,
with zero semantic failures and one previously recorded source-copy format failure. These
bounded observations do not establish unrestricted Korean semantic accuracy.

Seven additional physical requests spent $0.015984, using 12,853 input and 4,850 output tokens.
The shared approved ledger now contains eleven successful requests, 19,609 input and 7,508
output tokens, and rounded cost $0.024659. It contains no unknown usage. Verification stopped
with the evidence complete; there was no new cap or retry-limit increase.

The final capacity probe accepted 384 combined pronoun/particle/predicate reductions in
2.623 seconds including initialization, at 585.63 MiB peak process working set with no GPU
work. The input is longer than the earlier probe, so these numbers are not a controlled
performance comparison.

After code was final, cleanup folded four intermediate positive removal cases into the
stronger generation/save/reopen parameter table. The formal/polite and actual-model-chain
regressions remain. The eight unfamiliar-action tense/register cases, quoted-literal guard,
required-meaning refusals, fourteen false-certificate cases, Unicode punctuation table,
spending guard and one-page Run to end caller remain enabled. No skip or xfail was changed.
The focused node list above, with the expanded fixtures and integrity file, returned
`157 passed in 118.32s (0:01:58)`. `ruff check` passes for the changed dialogue module and
integrity tests. The pre-existing whole-file lint findings described above remain outside
this repair. No repository gate, full-directory pytest, new paid provider or CI dispatch ran.
The latest wording and exported example still require the person's acceptance before a
completion report; the earlier unchanged-wording example does not satisfy that checkpoint.

## Generation-first implementation checkpoint (live verification pending)

Both requested layers are implemented. The primary system text starts with native Korean
writing guidance instead of an English story-writing introduction. Its examples distinguish
an offer from a request without explicit first/second-person subjects, while retaining an
explicit subject for contrast. The review pass no longer labels every source as translated
English. Caller context reaches the secondary guard through the actual speaker, cast and
emotion, with no model-authored semantic certificate.

Offline cases now accept `내가 너를 도와줄까?` → `도와줄까?` and
`네가 나를 도와줄래?` → `도와줄래?`, including exchanged speakers. Object-before-subject
order, first-person inability and past-progressive self-report are also accepted when the
context supports them. Missing/ambiguous listeners, named third parties, contrasts, meaningful
possessors and narration remain protected. A concise source cannot acquire extra redundant
personal references merely because they would be semantically compatible.

During the audit, ordinary questions exposed a separate ambiguity: removing a first-person
subject can make a question address the listener. Correct-outcome tests reproduced this before
the guard was tightened. Only recognized offer/request question endings or supported
declarative endings now permit contextual role omission. Fullwidth question punctuation,
interrogative endings without a question mark and reported speech are covered separately;
they do not silently become first-person statements.

The first expanded prompt exceeded the existing synthetic 18-panel local-context budget.
The guide and redundant English introduction were compacted instead of raising the context
limit or weakening the test. The 194-token Korean guide retains its native-order, implicit
reference, contrasting-subject, offer/request, register and event-preservation instructions.
The budget test and hosted/local caller contracts remain enabled.

The pack has nineteen entries, including native subjectless source dialogue and contextual
offer/request/past ellipsis. Generation/save/reopen tests check that the primary transport
actually receives Korean guidance first. All nineteen inaccurate-equal-certificate cases
remain, including role reversals whose source has no explicit actor words. The property tables
exercise successful ellipsis, rejected role/meaning changes, exchanged speakers, incomplete
context, quoted literals, Unicode punctuation and the unchanged line limits.

The test cleanup audit retained the current property tables and API persistence checks;
they cover local canonicalization and the production transport/storage boundary respectively.
No test, skip or xfail was removed or weakened. The affected node list from the earlier repair
was extended with `test_a_null_speaker_is_narration_and_no_lead_means_no_character_keys`,
`test_panel_budget_is_checked_before_anything_is_sent` and
`test_a_local_panel_call_asks_for_the_configured_context` from `test_comic_script.py`.
The final invocation returned `205 passed in 158.56s (0:02:38)` after code and cleanup were
final. `ruff check` passes for the dialogue module and integrity tests. This is focused
evidence, not a repository gate or final verification run.

The final 384-line contextual-ellipsis probe accepted all 384 reductions in 2.908 seconds
including initialization, with a 585.70 MiB peak process working set and no GPU work. It uses
the same one-worker lazy CPU analyzer and temporary per-call keyword index; no text cache or
new runtime model call was added.

The prepared visible-browser flow uses `review-r1/korean-first-data` and writes new results
under `review-r1/results/korean-first/`. It supplies descriptive story beats only; the former
instructions to copy pronoun-heavy draft sentences are removed. It will capture raw primary
dialogue separately from rewrite proposals and inspect the reopened script and lettered export.
Old images and receipts remain unchanged and cannot substitute for this check.

No paid request has been made for this implementation checkpoint. The approved cumulative
ledger remains at eleven requests and $0.024659 against limits of twelve requests and $0.50.
Only one physical request remains, whereas a normal app run needs at least a draft and rewrite
request, before any prose-lengthening or repair work. The verifier's request limit remains
twelve. Increasing that limit requires the person's decision; no ledger reset, automatic
provider fallback, additional runtime semantic-model stage or increased repair limit is used.
The new primary output, export and wording acceptance remain pending.

## Native Korean app verification and final review repair, 2026-11-13

The person selected `Raise total to 20 (Recommended)`: Google Gemini API,
`gemini-3.5-flash-lite`, an estimated additional $0.02–$0.08, twenty cumulative physical
requests including SDK retries, and the unchanged cumulative $0.50 cap. The existing ledger
was retained with its eleven requests; it was neither reset nor copied into a fresh budget.
Only the scratch verifier's request cap changed. Runtime generation and repair limits did not.

### Actual primary output, then the secondary check

The visible editor opened episode `c6f979e1-8c3f-48a7-b45b-a05423822f6c` from the separate
`review-r1/korean-first-data` store. The browser selected Script, Panel script, Gemini and
the approved model, then clicked Generate. Its input contained descriptive events, help
directions and visual context, without dialogue to copy or a forced pronoun-heavy draft.
The raw primary response already used these five lines:

| Speaker and scene intent | Primary dialogue | Saved dialogue |
| --- | --- | --- |
| Mina offers to share Jun's load | 짐 나눠 들까? | 짐 나눠 들까? |
| Mina asks Jun to hold her visible bag | 이거 좀 들어 줄래? | 이거 좀 들어 줄래? |
| Mina declines receiving Jun's help | 안 들어 줘도 돼. | 안 들어 줘도 돼. |
| Jun cannot help because his hands are full | 손이 꽉 차서 못 들어. | 손이 꽉 차서 못 들어. |
| Jun privately recalls ongoing carrying in the past | 계속 나르고 있었잖아. | 계속 나르고 있었잖아. |

The app made one primary request, one existing prose-lengthening request and one dialogue
request. There was no schema repair, extra semantic-model stage or additional dialogue call.
The dialogue pass kept all five lines unchanged. The browser clicked Accept, reloaded and
reopened the script; all speaker references, emotions and saved page lines agreed with the
run result. The first browser attempt timed out before submitting a provider request; its
failure screenshot was retained. The completed attempt recorded no page or HTTP errors.

### A local ambiguity found and closed

The contextual omission guard previously treated a bare present ending as sufficient evidence
of a first-person statement. Removing its personal subject and object can instead produce a
command asking the listener for help. The denial property
`test_keyword_filter_keeps_role_and_meaning_changes_out_after_ellipsis` reproduced three
failures for informal, polite and progressive forms before the fix. It now passes all
nineteen cases. The guard requires a verified offer/request ending, a clear declarative
ending, or past/ability evidence for the otherwise ambiguous endings. An ordinary question,
reported speech or potentially imperative omission keeps the original wording.

This change is in the one shared local acceptance helper. The production audit found one
candidate-text assignment in `script.speak`, one caller in `generate_panels` and one recipe
caller of that generator. The two user entry points, manual script generation and Run to end,
therefore share the same boundary; there is no second rewrite assignment to repair. The
Unicode punctuation check is also at that boundary. Its twenty-two punctuation/symbol forms
remain covered in both removal-denied and preservation-accepted cases (forty-four cases).
Nineteen inaccurate equal-certificate cases still deny changed meanings, and thirty-eight
generation/save/reopen cases cover accepted reductions and rejected reversals.

The primary app run preceded this final local tightening. After restarting the backend on
the same isolated store, an offline replay passed its captured actual response through the
final production dialogue function. All five texts and the complete script remained identical
to saved readback, with zero network calls. Primary instructions were unchanged. This is an
explicit reuse of unchanged model output, not a second claimed paid generation run.

### Actual secondary output and lettered examples

After that repair, one approved request exercised the production dialogue function with the
nineteen-case pack. Twelve lines changed. The following are actual source and saved results:

| Source | Saved result |
| --- | --- |
| 내가 너를 도와줄까? | 도와줄까? |
| 네가 나를 도와줄래? | 도와줄래? |
| 나는 네 짐을 들어 줄 수가 없어. | 네 짐 들어 줄 수 없어. |
| 나는 네 짐을 들어 주고 있는 중이었어. | 네 짐 들어 주고 있었어. |
| 나는 짐을 들어 주고 있는 중이었어. | 짐 들어 주고 있었어. |

The source's offer, request, inability, past tense, ongoing aspect and register survived.
The alternate narration proposal `비가 내리고 있었다.` was semantically safe, but outside
the verified reduction rules for its source `비가 내리는 중이었다.`, so the source stayed.
This is one conservative retention, not a semantic or format failure.

The first preview exported the unprimed five-panel app result. A second, explicitly manual
preview saved five actual secondary-pass outputs through the normal panel-script API in
episode `f90ed423-87b5-4781-b827-bed9af7bb688`. Its first acceptance attempt was refused
because newly assigned panel IDs did not match the existing frames. The fixture was corrected
to use the split's frame IDs; the production check stayed intact. Save, acceptance and GET
readback then agreed with the actual paid response. No model call or text edit was used to
prepare this second preview, and it is not claimed as another primary-generation result.

Both previews use agent-authored simple fixture artwork and manual balloon positions. The
visible editor opened each episode and clicked Advanced, Export PNG. Both export preflights
had no blocking or attention entries; both exports were ready and current. Canonical SVG
text matched every saved line. Visual inspection of both actual 1702 × 2400 PNGs found
readable fitted text and tails to the intended speakers; the final private thought retained
its thought style. Artwork, page layout and automatic balloon placement are not acceptance
claims of this dialogue task.

Results remain ignored under `artifacts/dialogue-action-roles/review-r1/results/korean-first/`:

- `serve-calls.json`, `episode-generated.json`, `episode-reopened.json`, browser receipts,
  `export-readback.json`, the PNG/SVG and `final-guard-replay.json` retain the primary flow.
- `current-calls.json` and `current-final.json` retain all nineteen raw secondary proposals,
  final lines and usage. `rewrite-preview/` holds its separate manual preview and receipts.
- Primary PNG SHA-256: `3b998a46dc8fcfdf84b6af5885c627f3a9769102e640267c9b19790054e77504`.
- Secondary preview PNG SHA-256: `f64215c8b63d54d07b1fe968298d43f6e1b6b662a806471dfe0c08272672a4a3`.

### Counts and checks after the final code change

| Evaluated output | Lines | Semantic failures | Format failures |
| --- | ---: | ---: | ---: |
| Raw primary app draft | 5 | 0 | 0 |
| Raw app dialogue proposals | 5 | 0 | 0 |
| Raw nineteen-case dialogue proposals | 19 | 0 | 0 |
| Final app and case-pack lines | 24 | 0 | 0 |

Raw output observations total 29: semantic failures 0/29 and separately format failures 0/29.
Final evaluated lines total 24, with 0/24 for each. The manual preview repeats five of those
lines and does not inflate the denominator. One safe unsupported narration proposal was
retained separately as described above. These focused observations do not establish general
Korean semantic equivalence.

Four new physical requests used 9,281 input and 2,962 output tokens, at rounded cost $0.010190.
The shared ledger now records fifteen successful requests, 28,890 input and 10,470 output
tokens, and $0.034849 cumulative cost; no usage is unknown. Five approved physical requests
remain, but verification stopped because the required observations were obtained.

The test cleanup audit covered both dialogue test files, the dialogue/prompt/persistence
checks in `test_comic_script.py`, its nineteen-case fixture and the existing one-page
Run to end caller. The hardcoded twelve-request test was folded into the stronger configured
cap table for one, twelve and twenty requests, reopening the transport on every request to
prove the ledger survives client lifetimes. All original twelve-request coverage remains.
Current grammar properties, live-failure regressions, Unicode punctuation, false certificates,
API persistence, line limits and runtime-budget checks remain enabled. No skip or xfail was
removed or weakened.

The final production code and audit were followed by the same focused node list from the
generation-first checkpoint, including both full affected dialogue files, the nineteen
false-certificate cases, generation/readback, actual lost-cause/narration regressions,
untrusted answers, token-budget refusal, line validation, no-lead prompts, hosted/local
prompt budgets and the one-page Run to end export caller:

```powershell
& C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_dialogue_integrity.py backend/tests/test_dialogue_verification.py backend/tests/test_comic_script.py::test_an_inaccurate_equal_certificate_cannot_authorize_a_meaning_change backend/tests/test_comic_script.py::test_dialogue_meaning_survives_generation_save_and_reopen backend/tests/test_comic_script.py::test_a_lost_cause_or_beneficiary_in_the_actual_live_candidate_keeps_the_source backend/tests/test_comic_script.py::test_the_live_narration_candidate_cannot_change_past_tense_to_present backend/tests/test_comic_script.py::test_untrusted_dialogue_answers_keep_the_original_without_retry backend/tests/test_comic_script.py::test_a_dialogue_pass_that_cannot_fit_keeps_the_source_without_extra_calls backend/tests/test_comic_script.py::test_the_lines_are_rewritten_as_spoken_korean_within_the_limits_in_one_more_call backend/tests/test_comic_script.py::test_a_dialogue_rewrite_is_stored_only_as_a_valid_line_and_the_episode_reopens backend/tests/test_comic_script.py::test_a_null_speaker_is_narration_and_no_lead_means_no_character_keys backend/tests/test_comic_script.py::test_panel_budget_is_checked_before_anything_is_sent backend/tests/test_comic_script.py::test_a_local_panel_call_asks_for_the_configured_context 'backend/tests/test_comic_runner.py::test_run_to_end_goes_from_the_situation_through_every_export[1]' -q
```

Result: `210 passed in 298.09s (0:04:58)`. Cleanup then combined nested resource contexts in
the spending tests without changing their assertions. Their affected rerun,
`python -m pytest backend/tests/test_dialogue_verification.py -q` in the same conda environment,
returned `12 passed in 1.58s`. An earlier concurrent conda invocation failed during environment
activation because its temporary file was locked, before tests ran; the sequential rerun
above resolved that transport issue. `python -m ruff check backend/studio/comic/dialogue.py
backend/tests/test_comic_dialogue_integrity.py backend/tests/test_dialogue_verification.py`
returned `All checks passed!`. The older unrelated lint findings recorded above remain.

No HTTP contract changed, so API type regeneration was unnecessary. No repository gate,
full-directory test run, CI dispatch or independent review was started. The server owns
final verification. The latest before/after wording and both exported examples still need
the person's explicit judgment before completion; no done report or new PR publication is
claimed here.
The backend and Vite listeners were stopped by their verified process IDs after both exports;
the scratch evidence and cumulative ledger remain available for inspection.

## Acceptance of the native Korean wording, 2026-11-13

After receiving links to both actual lettered PNGs and the before/after table, the person
selected `Accept wording (Recommended)`. The question explicitly covered both the primary
generation and the actual pronoun, particle and predicate reductions at implementation
commit `918009c404682ab159da5da25bfc40c882b6e848`. This is the acceptance for the generation-first
requirement, rather than reuse of an earlier wording judgment.

The accepted primary preview has SHA-256
`3b998a46dc8fcfdf84b6af5885c627f3a9769102e640267c9b19790054e77504`; the accepted secondary
preview has SHA-256 `f64215c8b63d54d07b1fe968298d43f6e1b6b662a806471dfe0c08272672a4a3`.
Both remain in the ignored evidence directory named above. No wording, production code,
fixture, export or spending limit changed after this acceptance. The ledger remains at
fifteen physical requests and $0.034849, with no further paid verification.

This acceptance receipt changes documentation only. The final implementation's 210 passing
focused tests, the twelve spending-guard tests after cleanup, lint and actual app/export
evidence remain applicable. The cleanup audit and superseded cap-test consolidation are
recorded above. Unrelated pre-existing wiki metadata changes remain untouched. No repository
gate, CI dispatch, independent review or merge was initiated; final verification belongs
to the server.

## Formatting gate repair, 2026-11-13

The server's round at `e62fd69` exited with code 2 before running tests. Its recorded command
was the base-to-HEAD whitespace check; its sole diagnostic was
`backend/tests/test_comic_dialogue_integrity.py:211: new blank line at EOF.` The earlier local
`git diff --check` inspected only uncommitted changes and therefore missed a blank line
already committed by this branch. This was a verification-scope mistake, not a pytest result.

The repair removes that one trailing blank line. A scoped whitespace check of the affected
test file against base `345edf6a4f2056dd4ca0350d78792f4bf9b6d398` reproduced the diagnostic
before the edit and returned code 0 afterward. The test cleanup audit retains every current
test and assertion; only the file-ending blank line is removed. An AST comparison confirms
that the test program is identical to the accepted implementation. No production behavior,
accepted dialogue, export, provider call or runtime limit changed.

Subsequent repair checks compare affected files with the branch base, including already
committed changes; a clean working diff alone is not evidence that the branch has clean
formatting. The server-owned round and final verification remain pending. The acceptance
and focused runtime checks above remain valid for this formatting-only repair.

The repair check was `git -c core.whitespace=cr-at-eol diff --check
345edf6a4f2056dd4ca0350d78792f4bf9b6d398 -- backend/tests/test_comic_dialogue_integrity.py
docs/verification/dialogue-action-roles.md`; it returned code 0 with no whitespace diagnostic.
A standard-library check through `conda run --no-capture-output -n ai-generation python -`
compared the test's AST with HEAD and checked every task-branch file's encoding and ending:
`PASS: identical test AST; 10 branch files are UTF-8 without BOM and have one final newline`.
No runtime test was removed, renamed, skipped or weakened, and no full-suite retry was run.

## Review repair: object boundaries before later noun phrases, 2026-11-13

The independent review found that an object-case particle could be deleted before another
noun phrase. The remaining adjacent nouns could be read as a possessor and its noun rather
than the original action's object. Canonicalizing both strings the same way then admitted
the uncertain rewrite. This repair agrees with the finding and tightens the shared rule.

The denial property is
`test_object_particle_deletion_cannot_join_an_object_to_a_later_noun_phrase`: a later nominal
phrase keeps the object's case boundary. Its seven neutral case IDs cover different objects,
destinations, an intervening adverb, a modified destination, a separate recipient and a
personal object. Each runs both without dialogue context and with a bound two-person context.
All fourteen denial cases failed before the fix. The two
`test_object_boundaries_survive_generation_save_and_reopen` cases also failed before the fix,
demonstrating that the unsafe candidate reached the stored script, not only an internal helper.

The object-particle rule now permits only adverbs between the object and the main predicate.
An explicitly verified personal subject may occur there too, preserving the existing
object-before-subject case. A noun, determiner, case-marked destination, foreign word or other
unverified intervening material keeps the particle. The same rule still needs agreement
between Kiwi's two readings and applies to source and candidate canonicalization alike.
The new direct/adverbial positive cases prevent the repair from disabling ordinary safe
particle reductions.

The audit found one object-particle deletion site in `grammar_edits`. One additional deletion
path, `ellipsis_edits`, can remove an entire contextually bound personal-object reference.
It does not leave a bare noun to join the following phrase, so that path remains unchanged;
its positive coverage now includes a following location phrase for both speakers. The
personal-object denial cases cover marker-only removal in that same context. The four
existing pronoun contractions preserve the case marker rather than deleting it. There is
one canonicalization helper, called on both source and candidate, and one production
candidate-text assignment in `script.speak`; no parallel rewrite path requires a second fix.

### Isolated editor check without provider spending

A separate store under `artifacts/dialogue-action-roles/review-r2/data` used a synthetic
provider placeholder and an offline reply adapter. It reused the earlier agent-owned draft
structure and injected the nominal-boundary regression into the first draft line and its
rewrite response. External provider access was disabled. This is a deterministic production
editor/persistence check, not a new paid-model quality observation.

The visible browser opened the agent episode, selected Script, Panel script, the provider
and model controls, and clicked Generate. The production rewrite boundary recorded one
surface refusal and zero rewrites. Accept, reload and reopen preserved the full original
line and its metadata. A separate inspection scrolled to the actual text field and asserted
its value; all three browser receipts recorded no page or HTTP errors. Image models were
absent in this text-only store; no rendering, model download or paid request was attempted.

Commands: `node artifacts/dialogue-action-roles/review-r2/browser.mjs seed`, then `generate`,
`accept` and `inspect` with the same script. Its isolated backend was launched through the
required conda environment on 8765; Vite used 5173. Both listeners were stopped by their
verified process IDs afterward. The inspection screenshot SHA-256 is
`d1b95954d512e8df57a8870560ff6a8d192ea5264805bf8687af021eaaabcfd6`.
Browser receipts, source/candidate answers and reopened documents remain ignored under
`artifacts/dialogue-action-roles/review-r2/results/`.

The accepted nineteen-line paid case pack was replayed through the repaired production
dialogue function without making a provider request:

```powershell
& C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python artifacts/dialogue-action-roles/review-r2/check_accepted.py
```

Result: `19 accepted case-pack lines unchanged; 12 verified reductions retained; 0 provider requests`.
The previously accepted wording and lettered examples therefore remain unchanged. The paid
ledger remains at fifteen requests and $0.034849; this repair used no additional budget.

The test cleanup audit retained the new noun-boundary property, its direct/adverbial positive
controls, the existing context/grammar/punctuation properties, the two new API persistence
cases, the existing nineteen semantic fixtures and the Run to end caller. Local grammar and
API persistence assert different boundaries. No test, assertion, skip or xfail was removed
or weakened. No request/response schema, prompt, dependency or runtime retry limit changed.

After production code and the cleanup audit were final, the affected checks were:

```powershell
& C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_dialogue_integrity.py backend/tests/test_comic_script.py::test_object_boundaries_survive_generation_save_and_reopen backend/tests/test_comic_script.py::test_dialogue_meaning_survives_generation_save_and_reopen backend/tests/test_comic_script.py::test_an_inaccurate_equal_certificate_cannot_authorize_a_meaning_change 'backend/tests/test_comic_runner.py::test_run_to_end_goes_from_the_situation_through_every_export[1]' -q
```

Result: `203 passed in 135.42s (0:02:15)`. This includes fourteen noun-boundary denials,
two new save/reopen cases, twelve contextual-ellipsis positives, the retained punctuation
and grammar properties, nineteen inaccurate-certificate cases, thirty-eight semantic
generation/readback cases and the existing one-page Run to end export caller.

`python -m ruff check backend/studio/comic/dialogue.py backend/tests/test_comic_dialogue_integrity.py
backend/tests/test_comic_script.py` through the same conda environment returned
`All checks passed!`. Formatting checks compare the four changed files against the original
branch base, including previously committed changes. No full-directory pytest, repository
round command, CI dispatch or independent review was started by the implementation session;
the server owns subsequent review and final verification.

## Registered API/browser verification preparation, 2026-11-13

The review stopped because the repository had no `verification.json` catalog. Historical
browser screenshots and test results were not registered executable flows, so neither the
required API evidence nor browser evidence had a selectable flow. This was a missing
verification contract, not a new dialogue failure.

`verification.json` now registers `comic-dialogue-editor` with six assertions and impact paths
covering the dialogue implementation, its HTTP/queue callers, frontend, fonts and supporting
scripts. One browser flow supplies both evidence kinds because it measures actual production
HTTP requests as well as visible browser actions; the host explicitly accepts browser flows
for its API floor. `docs/verification/dialogue-local-contract.md` defines the API/data scope,
required tools, lifecycle, fixture limits and receipt format. It does not claim coverage of
unrelated studio features.

The registered command is:

```powershell
& C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python tools/verify_dialogue_local.py
```

The host provides the requested commit, environment/scope/browser labels and an artifact
directory outside the checkout. The command builds the clean frontend into that directory,
records the measured source commit in the generated HTML and checks the marker actually
loaded by each browser stage. It starts the production backend and Vite on their fixed
loopback ports with a new disposable data store. Provider replies are explicit offline
fixtures; the adapter forbids external provider access. Four safe reductions and one unsafe
recipient-boundary edit exercise production generation, acceptance, reload/reopen and
lettered PNG export. The existing browser helper now records actual HTTP responses and the
served build marker, and accepts a runner-owned output directory. Its earlier default
directory and paid-verification entry points remain unchanged.

Each receipt names the actual assertions by stable ID, the observed request methods/URLs/
statuses, browser actions and loaded build. It is printed only after assertions and owned
process cleanup succeed. Artifacts, command logs, scratch records and screenshots remain
outside Git. Both successful and failed attempts close their owned servers; occupied ports
are refused rather than cleared. No public API, saved document, dialogue prompt or generation
limit changed.

The first development run stopped because its synthetic drawing description was 421
characters, below the production minimum of 500. The saved backend traceback showed the
existing prose-lengthening stage requesting another fixture reply; production limits stayed
unchanged. The fixture description was corrected, and command output is now retained beside
the attempt. That failed run cleaned up both servers. A subsequent full development run
passed all six assertions, recorded 91 actual API responses and three browser stages, and
verified the served frontend commit. Its artifact directory is
`C:/Users/dasdk/AppData/Local/Temp/dialogue-registration-20261113-b/`.

Read-only validation with the host's actual `manifest` and `receipt` parsers returned
`PASS: host manifest and receipt validation; 6 assertions; 91 API responses; 3 browser stages`.
This validates the contract and receipt structure; it is not an independent review verdict.

Project-local settings were saved through wiki-agent's official verification configuration
API, scoped explicitly to `ai-generation`. The environment is `agent-dialogue-isolated`,
the dataset scope is `Agent-owned disposable dialogue fixtures only`, the browser tool is
`playwright-chromium`, and the permitted test API origin is `http://127.0.0.1:8765`.
The saved manifest digest is
`5d7ddc833ab1c3b732aadcfd3381adad01075440c28d6eabbf1172180735e398`.
The local configuration is Git-ignored. A configuration readback returned an empty problem,
one registered browser flow and matching current/saved manifest digests. No raw task state,
review result, GitHub protection or review-loop dispatch was edited or invoked.

After the final code change, test cleanup audited the five new fixture/isolation checks and
the existing twelve spending-guard checks. No obsolete tests, duplicate assertions, skips or
xfails required removal. The focused command
`python -m pytest backend/tests/test_dialogue_local_verification.py backend/tests/test_dialogue_verification.py -q`
through the required conda environment returned `17 passed in 5.35s`.
`python -m ruff check tools/verify_dialogue_local.py backend/tests/test_dialogue_local_verification.py`
returned `All checks passed!`; `node --check tools/verify_dialogue_roles.mjs` returned code 0.
The accepted wording and all earlier production-code checks remain applicable. The server
still owns current-head collection, receipt judgment, independent review and final verification.

## Review round 3: bind runtime receipts to the reviewed checkout

Finding F2 identified a real gap: the registered command checked the requested commit and
frontend changes, but could import modified backend code and label its receipt with that
commit. The denial property `test_dirty_tracked_inputs_cannot_start_or_certify_a_run`
reproduced the missing early guard in all 21 table cases before the repair. It uses temporary
Git repositories and refuses runtime-resource creation; no production file was modified to
perform the reproduction.

The shared guard now compares the requested commit and every tracked file outside `.wiki/`
with the checkout, including staged edits and deletions. In addition to backend code, the
table covers six other input groups: frontend code, verification helpers, fixtures, the
manifest, dependencies and the verification contract. Unrelated local wiki metadata remains
untouched and does not block the flow. The guard runs before production imports, after the
frontend build, in the backend child before imports, and at the sole receipt exit before
either its file or console block is written. Backend import paths are pinned to this checkout
and checked against the loaded modules, preventing an editable installation elsewhere from
supplying the backend.

The exit audit found one receipt-file write and one console block, now both inside the
guarded emitter. The browser helper records subordinate observations; it does not emit a
registered receipt. The separate paid-verification helper does not claim current-head
registered evidence. No production dialogue behavior, provider call budget or accepted
wording changed in this repair.

After the final code change, test cleanup audited every case in
`backend/tests/test_dialogue_local_verification.py` and read the existing spending-guard tests
in `backend/tests/test_dialogue_verification.py`. The original fixture/isolation cases remain
necessary. The new table checks both startup refusal and receipt refusal; additional cases
check a changed commit, a foreign backend import and allowed unrelated wiki metadata.
No obsolete tests, duplicates, skips or xfails required removal.

The focused command, through the required conda environment,
`python -m pytest backend/tests/test_dialogue_local_verification.py -q --tb=short`, returned
`29 passed in 14.27s`. The same environment's
`python -m ruff check tools/verify_dialogue_local.py backend/tests/test_dialogue_local_verification.py`
returned `All checks passed!`. The registered API/browser flow must run after committing
these inputs: the repaired guard deliberately refuses this uncommitted implementation.
Its current-commit receipt remains outside Git. The server owns receipt judgment and final
repository verification.

The first committed repair run withheld its receipt: generation, save/reopen and export
completed, but the export browser stage recorded a null build marker. The generated HTML
contained the correct commit and the other two stages read it successfully; the helper had
silently converted any marker-read error after one second into null. Registered runs now
require that read to succeed using the normal browser timeout, retaining the actual error
if it fails. The optional marker behavior for earlier standalone checks remains unchanged.
This failed attempt is retained under
`C:/Users/dasdk/AppData/Local/Temp/dialogue-binding-20261113-a/`; no passing receipt was emitted.
After this helper adjustment, the focused tests above passed again and
`node --check tools/verify_dialogue_roles.mjs` returned code 0. The test cleanup audit still
requires no removals.

## Review round 4: reject untracked runtime inputs

Finding F2 exposed an incomplete input inventory in the previous repair. Comparing tracked
files with a commit cannot establish that all local import candidates belong to it: new
modules can shadow installed dependencies without changing a tracked diff. Re-analysis
therefore followed the actual Python import roots, the frontend build inputs and the receipt
exit, rather than adding more selected-module path assertions.

The property `test_untracked_runtime_inputs_cannot_start_or_certify_a_run` failed all 18 table
cases before the fix, with an unchanged tracked diff in every temporary repository. The
table covers ordinary and ignored additions, module/package source, loose bytecode, native
Python modules, nested backend modules, tool imports, frontend source/configuration and
asset data. Its fixture files contain inert text and are never imported. After the fix,
each case refuses the shared guard, runner startup, backend-child startup and both receipt
outputs. It does not reproduce the finding by installing or executing a shadow dependency.

The shared guard now inventories all untracked paths, including ignored paths, under the
four runtime source roots before the existing lifecycle boundaries. In addition to backend
inputs, the audit counts three other affected source areas: tools, frontend and assets.
Installed dependencies and generated caches/build outputs remain environment artifacts;
the command neither removes nor stages them. Python's cache directory is instead created
fresh outside the checkout and passed to the backend child before imports. Child startup
refuses the default cache or a foreign cache, so excluding checkout bytecode caches does not
allow them to supply the registered runtime. The existing tracked-file and source-origin
checks remain in place. The single guarded emitter still owns both receipt outputs.

Test cleanup audited every case in `backend/tests/test_dialogue_local_verification.py` and
the unchanged spending guards in `backend/tests/test_dialogue_verification.py`. The earlier
tracked-change table and the new untracked-input table guard distinct regressions; the
positive generated-output case and cache-boundary cases remain necessary. No obsolete tests,
duplicates, skips or xfails required removal. Through the required conda environment,
`python -m pytest backend/tests/test_dialogue_local_verification.py -q --tb=short` returned
`51 passed in 60.98s (0:01:00)`. The same environment's
`python -m ruff check tools/verify_dialogue_local.py backend/tests/test_dialogue_local_verification.py`
returned `All checks passed!`. Production dialogue rules, accepted wording and paid-call
limits are unchanged. The registered API/browser command runs after committing these inputs;
its current-commit receipt remains outside Git. Final repository verification and receipt
judgment remain server-owned.

The first committed run of this repair stopped without a receipt during browser generation.
The saved backend trace ended at the editor's preflight request; its fresh cache showed
dependency compilation continuing past the browser's 30-second response deadline. The
generation form was busy, and no generation response had reached the browser. The helper now
waits for the response within its existing three-minute operation bound and observes that
wait together with the click. It does not add a provider call, change a generation retry
limit, or suppress a failed response. The failed attempt remains under
`C:/Users/dasdk/AppData/Local/Temp/dialogue-untracked-20261113-a/`. The helper's syntax check and
the subsequent committed runtime check cover this wait change; test cleanup found no test
to remove.

## Review round 5: isolate the checker before its imports

Finding F2 identified a bootstrap trust problem left by the inventory repair. The process
loaded its checker dependencies from a path that still included local files, then used those
dependencies to decide whether the same files were reviewed. No later inventory can repair
an already replaced measurement mechanism. Re-analysis therefore starts at interpreter
launch, before the verifier's first path-resolved import.

`test_registered_startup_denies_unreviewed_inputs_without_importing_shadow_modules` starts
fresh interpreter processes from the catalog's actual Python arguments. Before the repair,
11 of its 12 cases failed the required denial outcome. It covers six early imports in the
script directory and in an inherited import path. Benign replacement fixtures only raise a
recognizable exception if imported; the correct outcome is inventory refusal with none of
those fixtures loaded, no attempt directory and no receipt. The earlier tests still cover
runtime additions after verifier import; these new cases cover interpreter startup itself.

The registered command now uses Python's `-I` isolation before any verifier code runs.
A non-isolated direct invocation stops using only the built-in `sys` module, before the
remaining imports. This closes the startup-path gap rather than trusting a custom path
filter or another selected-module assertion. Five early import families beyond the reported
measurement dependency are covered by the table. Two other launch/loading sites were audited
separately: the backend child now also uses `-I` with an explicit attempt-owned cache flag,
and the artwork helper loads by its checked file path without restoring the tools directory
to the import path. Inherited Python import/cache variables are removed from child environments.
The installed conda environment remains the trusted source of standard and third-party
libraries; this repair does not reinstall or change those dependencies.

The same single registered flow, six assertions, scratch-data scope and offline provider
fixtures remain. The catalog command changes its manifest digest to
`62c3cccc5f1243a23ebeec488b2ad5c5c182759b357925d36a1bd4cbb753e650`.
The host's local configuration must acknowledge that catalog through its configuration API;
no local record or review result is edited directly. Paid-call limits and accepted production
wording remain unchanged.

Test cleanup audited every case in `backend/tests/test_dialogue_local_verification.py` and
the existing spending guards in `backend/tests/test_dialogue_verification.py`. The startup
property, direct-entry denials, tracked/untracked input properties and cache checks protect
different boundaries. No obsolete tests, duplicates, skips or xfails require removal.

After the final code change, the required conda environment's
`python -m pytest backend/tests/test_dialogue_local_verification.py -q --tb=short` returned
`67 passed in 93.42s (0:01:33)`. This includes all 12 fresh-process startup cases and four
non-isolated direct-entry denials. The same environment's
`python -m ruff check tools/verify_dialogue_local.py backend/tests/test_dialogue_local_verification.py`
returned `All checks passed!`. The app's official configuration API acknowledged the new
catalog digest while retaining the existing environment and scratch-data scope; readback
showed matching current/saved digests and no catalog problem. No raw configuration file,
task record or review result was edited. The committed registered command still needs its
current-head runtime receipt, kept outside Git; final verification remains server-owned.

## Review round 6: declare the complete child environment

The required recurrence research draft was read before implementation. Its positive controls
and pre-fix registered-flow experiment ran against `a068801792a62dfacbea5a9d41aea3f9aabadbc3`
with clean application sources. Installed Node was `C:/Program Files/nodejs/node.exe`,
version `v24.18.0`. Both proposed preload mechanisms executed the harmless external fixture,
including paths containing spaces; both exit variants stopped before their requested entry.
The marker-only full flow emitted a receipt reporting six passes while the external fixture
ran seven times. That is an invalid negative control and supplies no acceptance evidence.
Its transcript and explicit invalidity record remain outside Git under
`C:/Users/dasdk/AppData/Local/Temp/dialogue-node-inputs-20261114/`.

The execution boundary now distinguishes reviewed sources, trusted installed tooling and
caller-controlled launch inputs. One runtime owner constructs the environment for both
synchronous commands and long-lived children. Only named platform settings and five host
verification fields are inherited; scratch paths, fixture model and compile-off settings are
added explicitly. Runtime hooks, import/search overrides, browser/build overrides, credentials,
proxies and unrelated values are excluded by default. Tool lookup uses declared absolute
Node/Git paths, and the search path is constructed from the approved installation. The same
platform policy applies to all four Git measurement call sites.

The launch audit covers six synchronous invocations and two long-lived children: seven Node
processes and one isolated Python backend. In addition to the browser/API helper's four
stages, three other Node purposes use the policy: TypeScript, the Vite build and the Vite
server. The Python backend and Git measurements were counted separately. The existing
command logs, failure propagation and process cleanup remain; the runtime owner closes logs
even when child creation or process cleanup fails. No new provider call, model selection,
dialogue acceptance rule or generation retry was introduced.

Removing inherited Git configuration initially exposed a real platform dependency: a clean
CRLF fixture passed with installed Git settings, failed with isolated settings, and passed
again with explicit newline conversion. Windows Git reads now pin the existing conversion;
system/global configuration, filesystem monitor callbacks, external diff and text conversion
do not supply execution inputs. The regression retains the earlier source-denial assertions.

After the final code change, test cleanup audited
`backend/tests/test_dialogue_runtime_environment.py`,
`backend/tests/test_dialogue_local_verification.py` and the unchanged spending guards in
`backend/tests/test_dialogue_verification.py`. The eight real launch-path cases and nineteen
undeclared-variable cases cover distinct properties. Failure/log/active-child cleanup and
the platform newline regression remain necessary. No obsolete tests, duplicates, skips or
xfails required removal. Through the required conda environment,
`python -m pytest backend/tests/test_dialogue_runtime_environment.py backend/tests/test_dialogue_local_verification.py -q --tb=short`
returned `99 passed in 93.68s (0:01:33)`. The affected three-file Ruff check returned
`All checks passed!`; branch-base formatting checks passed. The research Result records
these observations but remains a draft. The complete post-commit registered flow and final
repository verification are left to the server, as the prescribed experiment requires.

The fix and updated research draft were committed together as
`eaeef93ab7a43a62c956278f136ea9566512af16`. This follow-up records that exact source identity;
it changes only documentation and does not turn the draft into a verified conclusion.

## Review round 7: measure current contents independently of index flags

The cycle-two research draft was read before the experiment and correction. On
`f6f8e0c66da48117e7a058e76ffb3f06635ce587`, installed Git 2.41.0.windows.1 reproduced all six
flag/edit and flag/deletion controls in the existing disposable fixture. Assume-unchanged,
skip-worktree and combined flags produced tags `h`, `S` and `s`. Each exact production diff
returned 0 while fresh reads showed changed or missing data, and the old guard and unit
emitter accepted each case. Those emitter outputs are invalid unit controls, not runtime
acceptance. The record remains outside Git under
`C:/Users/dasdk/AppData/Local/Temp/dialogue-index-inputs-20261114/`.

The guard now obtains paths, file modes and object identities from the requested committed
tree, with object replacement disabled. Raw blobs are retrieved in one batch, and each
regular worktree file is freshly read and compared. Index entries enforce the separate
no-staged-changes contract; neither their flags nor cached timestamps decide content equality.
A filesystem walk checks unexpected runtime inputs independently of the index and refuses
unreadable directories. No index flags are cleared and no source files or metadata are
rewritten. The shared check still protects all five lifecycle points: runner startup, backend
startup, after the frontend build, before helper loading and before both receipt outputs.

The declared conversion permits only ordinary UTF-8 LF text to use CRLF in a Windows
checkout. The four pinned asset groups compare exactly. Unexpected local/nested attributes,
filter drivers, unsupported modes, redirected files and unreadable inputs stop verification;
no conversion helper executes. Local wiki metadata and declared installed/generated outputs
retain their existing exclusions. The baseline payload was 518 blobs totaling about 64 MB;
batching avoids one Git process per file and fits comfortably within the declared RAM budget.
The installed-toolchain and concurrent-modification limits remain unchanged.

After the final production-code change, the two affected test files completed with
`136 passed in 514.38s (0:08:34)`. The diagnostic invocation was:

```powershell
& C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -c "import faulthandler, pytest; faulthandler.dump_traceback_later(90); raise SystemExit(pytest.main(['backend/tests/test_dialogue_local_verification.py', 'backend/tests/test_dialogue_runtime_environment.py', '-q', '--tb=short', '--basetemp=C:/Users/dasdk/AppData/Local/Temp/dialogue-content-checks-20261114-a']))"
```

Two preliminary selected runs stalled after case output and were interrupted; they supply no
completed verdict. The fresh explicit temporary base above completed normally. Test cleanup
audited both affected files and folded the four intermediate unchanged-flag cases into the
stronger two-case `test_content_verdict_is_independent_of_index_flag_changes`. It preserves
their clean flagged-file observations and additionally holds HEAD and current bytes fixed
while changing all four flag states. Its post-cleanup command was:

```powershell
& C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_dialogue_local_verification.py::test_content_verdict_is_independent_of_index_flag_changes -q --tb=short --basetemp=C:/Users/dasdk/AppData/Local/Temp/dialogue-content-cleanup-20261114-a
```

Result: `2 passed in 3.74s`. The other test cases and production code were unchanged by that
fold. No current regression, skip or xfail was discarded. The three-file affected Ruff check
returned `All checks passed!`. The research Result records these observations and remains a
draft. The server owns post-commit affected checks, the complete registered API/browser flow
and final repository verification; none is claimed passed by this implementation report.

The implementation and updated draft were committed together as
`d6f292356d418034d1e98d3c224c14ca06872ecd`. A read-only check of that actual committed
checkout passed in 11.095 seconds. This follow-up records its source identity and timing;
it changes only documentation and does not provide the server's pending runtime verdict.

## Registered startup timeout: allow the measured cold import

The registered attempt against `3039966b7e3014e4143a7f891d15b8007ef38fc5` failed while waiting
for the backend's pipelines endpoint. The missing evidence block was a consequence of that
failure. Its supplied artifact directory was empty when inspected, so no retained backend
output could establish a crash or its cause.

A new agent-owned startup probe used that same committed verifier, its constructed child
environment, a fresh external bytecode cache and disposable data directory. It observed the
child still alive beyond 45 seconds while cache files progressed through installed provider
and tensor-library imports. The actual production endpoint returned HTTP 200 after
146.891 seconds; the probe then stopped its own child. Its record is outside Git at
`C:/Users/Public/Documents/ESTsoft/CreatorTemp/dialogue-startup-diagnosis-stvsb9bb/`.
This establishes a healthy cold start that the previous 45-second limit would interrupt;
it does not recover the unavailable log of the original attempt.

Only backend readiness now allows 180 seconds. Frontend readiness keeps 45 seconds, and
process exits still stop waiting immediately. No startup retry, provider call, source-check
exception or bytecode-cache reuse was added. A shared testable readiness wait retains the
HTTP client's context manager and reports the URL, timeout or exit code on failure.

After production code was final, test cleanup audited both runtime verification test files.
The new table covers immediate and delayed HTTP success, persistent connection failures,
non-ready HTTP replies and exited processes at both existing frontend and revised backend
limits. Those observations complement the real-process environment and cleanup tests; no
obsolete test, duplicate observation, skip or xfail required removal.

```powershell
& C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_dialogue_runtime_environment.py backend/tests/test_dialogue_local_verification.py::test_runtime_uses_a_fresh_external_bytecode_cache -q --tb=short --basetemp=C:/Users/dasdk/AppData/Local/Temp/dialogue-readiness-tests-20261114-b
```

Result: `42 passed in 2.49s`. The affected three-file Ruff check returned
`All checks passed!`; `git diff --check` found no whitespace errors. The source-content guard,
model behavior and complete repository gate were not changed or rerun by these focused checks.

One post-commit diagnostic run of the registered command against
`e029d4216fbba4124e8c559d5cd53f1134909e23` exited 0. With the declared isolated environment,
scope and browser labels, it used a new artifact root at
`C:/Users/dasdk/AppData/Local/Temp/dialogue-readiness-flow-20261114-a/`.
The output contained exactly one evidence block, all six observations passed, and source and
served-build identities matched that commit. The browser recorded 92 HTTP requests and
three action groups covering generation, acceptance/reopening and lettered PNG export.
Both owned processes and their logs closed; neither fixed port retained a listener. Its
error output was empty. The run used offline provider fixtures and no paid requests.
This diagnostic result does not replace the server's official verification or authorize review.

## Review round 8: load the checker from the requested commit

The fresh-process regression `test_registered_entry_never_executes_changed_worktree_verifier`
failed against the previous direct-file command: its first case exited 73 from the altered
fixture entry instead of reporting a content mismatch. The process had therefore executed
unreviewed entry bytes before any trusted measurement. The prior imported-checker tests
still cover guard behavior, but did not establish the provenance of the checker itself.

The registered command now carries an isolated inline bootstrap. It validates the requested
commit identity and current checkout identity using the absolute installed Git executable,
then compiles the raw committed verifier blob in memory. The committed verifier retains all
fresh-content, inventory, environment, import-origin and final-output checks. A changed,
missing or malformed worktree verifier cannot replace those checks or the receipt writer.
No separate worktree launcher was introduced, which would recreate the same trust problem.

The entry audit found one other executable entry: the backend child. It now reuses the same
bootstrap from the already measured manifest, with its fresh bytecode cache. There is still
one receipt-file write and one console evidence block, both inside the committed guarded
emitter. The host-approved command, installed toolchain and absence of concurrent host
modification remain the explicit trust boundary. Production dialogue, provider calls and
retry budgets are unchanged.

The registered manifest command changed, so its new digest needs host approval before the
server can run the official flow. Existing environment, scope, browser labels and six
assertions remain unchanged. No local approval record is edited by this repair.

Test cleanup audited `backend/tests/test_dialogue_local_verification.py` and
`backend/tests/test_dialogue_runtime_environment.py` after production code was final. The
startup fixtures now share their committed-runner preparation, and the existing fresh-cache
test additionally checks the backend's exact committed bootstrap arguments. The 14-case
entry table covers both executable boundaries, altered/missing/malformed entries and index
flags; two clean controls establish that committed code reaches its own preflight. Five
identity cases reject nonliteral or noncurrent commit requests before loading verifier code.
The prior inventory, import, environment, timeout and output-boundary regressions still cover
distinct current behavior. No test, skip or xfail required removal.

```powershell
& C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_dialogue_local_verification.py backend/tests/test_dialogue_runtime_environment.py -q --tb=short --basetemp=C:/Users/dasdk/AppData/Local/Temp/dialogue-entry-final-20261114-a
```

Result: `165 passed in 143.20s (0:02:23)`. The same environment's three-file Ruff check
returned `All checks passed!`; `git diff --check` found no whitespace errors. These are
focused repair checks, not the server-owned repository gate or official runtime verdict.

One diagnostic execution of the complete new manifest command, including its conda wrapper
and inline bootstrap, ran against `8aa9e7ce45f22f9e2feaab38e587d6be49a5cd5e` and exited 0
in 90.39 seconds. Its new disposable store and artifacts are outside Git under
`C:/Users/dasdk/AppData/Local/Temp/dialogue-committed-entry-flow-20261114-a/`.
The output contained exactly one evidence block, all six assertions passed, and both receipt
and served-build identities matched that commit. The browser generated, accepted/reopened
and exported the fixture dialogue, recording 90 HTTP requests and three action groups.
Both owned servers and their logs closed; neither fixed port retained a listener. Error
output was empty. No paid request or GPU generation occurred.

The observed manifest digest is
`1640bf92f4d04a38df9f3363274f2b2fc8811bb8a50627d8e7b97d2dda29749d`.
This diagnostic result is not a host approval, an official runtime verdict or a review
dispatch. The server still owns official verification after approving the new manifest.

## Final gate repair: document host metadata without making it editable

The server's final pytest run reported 1623 passes and one failure in the environment-name
inventory. Five real verification-host names were absent from the example; the scanner also
mistook a dynamically constructed name's prefix for a complete environment key. The shell's
following debt check did not run because pytest failed. No final-gate pass is claimed here.

The example now documents the five host-supplied names as commented empty declarations.
They are not user-editable installation settings or values loaded from the example. The
inventory still requires all literal reads to be documented, requires editable declarations
to equal the existing settings catalog, and permits exactly those five additional commented
host names. Complete literal keys are recognized through indexing and both getter forms;
dynamic prefixes are no longer counted as nonexistent standalone variables.

After the final test-code change, test cleanup audited `backend/tests/test_expand.py`.
The 12-case scanner table covers literal keys, quotes/spacing, defaults and dynamic forms;
the existing repository inventory, dotenv precedence and API tests remain necessary.
No obsolete tests, duplicates, skips or xfails required removal.

```powershell
& C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_expand.py -q --tb=short --basetemp=C:/Users/dasdk/AppData/Local/Temp/dialogue-env-contract-20261114-b
```

Result: `59 passed in 50.90s`. Ruff's existing import-order finding in the touched test file
was corrected by consolidating its settings imports; the final file check returned
`All checks passed!`. Application code, the registered command and its manifest
digest are unchanged; no browser/provider run or full-suite retry is needed for this repair.
The server retains ownership of final pytest and debt verification.
