# Comic clothing continuity

Status: implementation and isolated verification have produced three current exported pages.
On 2026-11-15 the person explicitly accepted their clothing continuity and approved two baseline
exports plus the safely refused third checkpoint as comparison evidence. Final repository
verification remains server-owned. Prompt readback, synthetic transport checks and character
assignment alone do not establish visual acceptance.
The person selected optional scoped outfit tags on 2026-11-14, retaining the production goal,
exclusions, runtime limits, paid-run approval and visual-acceptance requirements.

## Trace and shared repair

| Boundary | Previous behaviour | Current contract |
| --- | --- | --- |
| Character candidates and sheets | `cast_stage.Groups.outfit` and saved sheet tags describe clothing. `cast.appearance` retains the tagger's likeliest garment colour when thresholded tags omit it. | Keep this existing reference and tagging path. Do not infer a permanent wardrobe from a picture. |
| Panel script | Clothing and colours exist in prose, independently of the sheet's garment tags. | The existing panel-script call also supplies complete `outfits` tags per cast member. Missing sheet colours are chosen once; deliberate story changes replace the wardrobe. The prose-lengthening call receives these same tags. |
| Saved script and accepted panels | Prose reaches the panel but has no scoped garment input for correction. | Draft keys such as `c1` become `lead:<id>` or `extra:<uuid>`. Acceptance copies the map into the panel. Optional empty maps on historical or hand-authored panels retain sheet defaults. |
| MOSS composition | A global cast description requests the sheet's clothing while prose can request another outfit. | Global cast descriptions carry identity; each frame carries its own complete, named appearance and wardrobe precedence. |
| MOSS frame redraw and assembly | Redraw receives sheet clothes and prose; assembled fallback uses that same redraw function. | Both routes consume the same scoped frame description as composition. No first-lead reference is restored to frame redraws. |
| Anima correction and preview | Correction always reapplies sheet clothes and does not receive scoped prose garments. | Replace only the assigned person's wardrobe tags, retaining identity, composed expression tags, actions and lighting. A scoped correction excludes unscoped clothing from shared action tags. The editor preview uses the same correction compiler. |
| Assignment and final output | Assignment can pass on hair and eyes despite clothing drift. | Assignment uses the intended current wardrobe rather than penalizing an intentional change. Its passing result still makes no clothing-quality claim. Existing masks, compositing, lettering and exports remain the output path. |

`Panel.outfits` and `PanelScript.outfits` are optional maps from cast references to complete
garment/accessory tags, at most 200 characters per person. Bindings to absent cast members,
blank values, non-wardrobe tags, body traits and malformed weighted syntax are refused.
Replacing wardrobe inside a weighted sheet group retains its non-clothing traits and weights.
No wardrobe-management screen or new dependency is added; the existing script JSON editor can
edit these fields.

The extension uses independent versioned stage metadata so base page and script JSON
remain readable by the prior schema and a base writer preserves the wardrobe. Explicit `{}` restores sheet defaults. An older page
client omitting `outfits` retains the saved entries for people it still draws. The editor
prunes entries when their cast member is removed. Empty maps preserve historical document
hashes. Populated maps enter the shared hybrid page hash; compiler version 5 prevents a resume
from reusing incompatible earlier clothing prompts or corrections. Saved originals are retained.
Layered exports omit empty maps and retain version 1 when no wardrobe fields are present.
Populated outfit fields declare version 2 in both archive documents. The frozen version-1
reader refuses that version before storing anything; the current reader accepts both versions.

The model stack, correction strength/stages, `PAGE_REDRAWS`, `FRAME_REDRAWS = 4` and reference
adapter settings are unchanged. Complete outfit tags count against the existing script token
budget. At worst-case field bounds the 18-panel local example exceeds its 32,768-token context,
and the 40-panel Gemini example exceeds its 65,536-token output bound; both are refused before
submission. Smaller scripts and shorter line limits remain available. No context or retry limit
was increased to accommodate the new field.

## Development evidence

The initial unchanged hybrid unit baseline passed 94 tests in 163.02 seconds.
Focused new checks cover scoped outfit propagation, deliberate replacement, absent-character
refusal, weighted identity preservation, monochrome finalization, correction isolation,
script key translation, saved readback, clearing, hashing and all three rendering routes.
Existing mask isolation, reference cleanup and interruption/recovery checks remain applicable.
GPU/provider outputs in these tests are synthetic; none is real-art acceptance.

The production backend runs against `artifacts/clothing-continuity/data`, with an empty
provider environment file. The development editor check opened Comics, opened the agent's
`Clothing contract preview`, selected its second panel, expanded the boy's Anima correction
prompt, changed its lighting tags, saved, reopened and reselected the panel. The prompt retained
`red jacket, white shirt, black pants`, excluded the sheet's blue sweater and the other person's
yellow dress, and retained the scoped maps after saving. There were nine recorded clicks, zero
browser/HTTP errors and zero paid calls. This check has no rendered artwork or export claim.

The first scratch setup used a whole-model-directory junction, which also exposed the normal
LoRA folder to the app's catalogue request. The agent did not inspect that response. The setup
was stopped and replaced with per-category model junctions and an empty physical scratch
`models/loras` directory before further checks. The pinned public CharRef weight was then
hard-linked there after checking its catalogue SHA256; it is the only LoRA in that scratch
folder. All hybrid dependencies report ready. Model weights are shared; the database, gallery,
provider file and LoRA catalogue are isolated. Subsequent evidence must use that corrected setup.

Scripts, screenshots and receipts remain under `artifacts/clothing-continuity/`; run outputs
are in its ignored `results/` directory. No private gallery, saved user episode or original image
is changed. Final repository verification remains server-owned.

The final focused command was:

```text
C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_outfits.py backend/tests/test_comic_hybrid.py backend/tests/test_comic_hybrid_api.py backend/tests/test_comic_script.py backend/tests/test_comic_runner.py::test_current_outfits_reach_every_rendering_route_and_each_characters_correction backend/tests/test_comic_runner.py::test_repeated_resume_keeps_validated_masks_and_never_repeats_reference_corrections backend/tests/test_comic_runner.py::test_cancel_after_saved_frame_redraw_and_resume_reuses_it backend/tests/test_image_editing.py::test_composite_keeps_every_pixel_outside_the_mask backend/tests/test_image_editing.py::test_inpainting_uses_its_reference_and_clears_it_before_the_next_job -q --tb=short
306 passed in 646.37s (0:10:46)
```

After the final export change, these affected checks passed:

```text
C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_export.py::test_layered_round_trip_preserves_scoped_outfits_and_sheet_defaults backend/tests/test_comic_export.py::test_layered_crops_import_in_the_frozen_v1_reader_without_source_markings backend/tests/test_comic_rollback.py::test_a_panel_scripts_settled_record_is_held_from_the_base_and_comes_back -q --tb=short
6 passed in 71.09s (0:01:11)
```

`npm run gen:api` regenerated the API schema against the scratch backend on 8765.
`npm run build` passed; Vite retains its existing native-config and bundle-size warnings.
`node --test src/comic/doc.test.ts` in `frontend/` passed all 45 checks.
After aligning the prose instructions with deliberate outfit changes, the final narrow check
of `test_generated_outfits_are_bound_to_cast_ids_and_missing_or_foreign_bindings_are_refused`,
`test_panel_budget_is_checked_before_anything_is_sent` and
`test_short_proses_are_lengthened_by_appended_sentences_before_the_answer_is_judged` in
`backend/tests/test_comic_script.py` passed: `3 passed in 0.51s`.
The test-cleanup audit retained the changed outfit, script, hybrid, runner, export and frontend
checks, plus the existing mask/reference and frozen-reader checks they exercise. Each covers
current behaviour or a still-possible regression; no obsolete tests, duplicate observations,
skips or expected failures were added or removed.

## Remaining acceptance

### Approved bounded run, 2026-11-15

The person selected **Approve $0.50 cap** for Google Gemini API `gemini-3.5-flash-lite`,
estimated at $0.03–$0.15, capped at $0.50 and 20 physical requests including retries. Local work
is capped at two reference jobs and six page jobs with the existing internal retry limits;
the proposal estimated one to three hours and approximately 3 GiB of scratch evidence.
`tools/verify_comic_clothing.py` applies the durable paid transport ledger and a separate
pre-enqueue job ledger across both scratch backends. Its assert-based `self-check` passed:
`PASS: paid/model/endpoint/unknown-usage and shared GPU-job caps refuse before work`.
Unknown provider usage retains the full cost reservation. No cap is reset between phases.

The production Characters screen generated Min's blue hoodie, black trousers and white shoes,
and Ara's green cardigan, white shirt, blue jeans and brown shoes: two jobs, no rerolls.
The production Comics panel-script form generated and accepted a three-page bookshop/rain
story. Four physical Gemini requests returned 8,614 input and 5,069 output tokens, recorded at
$0.015259 using $0.30/M input and $2.50/M output with per-request upward rounding. There were
no physical request retries. The stored script changes Min to a red jacket over a white shirt
on page 3 and keeps Ara's clothes throughout. Some bust/close-up maps omit invisible shoes or
trousers; hidden garments are not visual evidence.

The baseline backend is the complete backend and pinned comic assets from `52d22d7`, loaded
in a separate process against `artifacts/clothing-continuity/before-data`. It receives the same
accepted script, requested layout and identical reference pixels, with only the new unsupported
`outfits` fields removed. Both versions retain the script's prose about the deliberate change.
The current backend uses `artifacts/clothing-continuity/data`. Both model roots resolve to the
isolated category links and public CharRef described above. Credentials load normally inside
the app; the agent does not read their bytes, and scratch settings writes target an empty
agent-owned provider file.

Baseline page 1 was submitted by selecting it, selecting its first panel and clicking Draw in
the normal editor. Job 3 took 450.549 seconds, using ordinary composition and four actual
Anima corrections. The saved composite retains the garment types and visible base colours in
four of four appearances (zero observed drift); this is a provisional unexported observation.
Independent image readback found zero changed pixels outside each of the four correction
masks and zero outside their page-space union. Expression, reaching/holding actions and
scene composition remain recognizable, although fine hand/hair details change.
The page pauses before cuts because perimeter artwork is unclassified, as the existing guard
requires. Its corrected image has enclosing raster frames. It is not a finished acceptance
page, and no saved-stage submission or export is inferred from queue status `done`.

The remaining baseline pages reached the same perimeter guard. Page 2 (job 4) took 604.560
seconds: its first drawing had two frames for three requested, while the second composition
passed and received four corrections. Page 3 (job 5) took 1,506.885 seconds: the third
whole-page drawing passed frame detection, followed by one redraw of frame 1, three redraws
of frame 3, one redraw of frame 4 and six corrections. These are frame redraws, not assembled
fallback. Actual redraw artifact 40 records `reference: null`, MOSS Base and 50 steps.
Every baseline browser receipt records five clicks and zero page/HTTP errors.

Page 3 supplies actual failure evidence at both model boundaries. Drawing 37 has a blue top
above and a red top below, and was rejected for its unreadable/crossed frame layout. Frame
redraw 40 draws a red jacket with a blue hood. Correction 75 changes chest pockets into a
hoodie-style front while retaining blue at the hood/cuffs; its actual request contains both
the sheet's `blue hoodie` and the description's red-jacket clause. The other two Min
appearances also retain blue hood/collar clothing. The provisional baseline count is three
clear drifted appearances out of 14 evaluated appearances. Ara's lower-frame jeans on page 3
are additionally borderline: nearly grey in the warm doorway light. This uncertainty stays
visible rather than being credited as a certain continuity success. All counts still refer
to pre-lettering composites, not final exports.

Independent downloaded-image checks found zero changed pixels outside all 14 baseline
correction masks and outside each page's combined masks. Frame redraw changes are compared
separately: page 3's correction source is the actual frame-composited artifact 70, not raw
drawing 39. Mask isolation is not proof of a semantically perfect person mask: the baseline
Min close-up's mask includes background, and its correction changes background inside it.
The contact sheets retain that visible limitation. Peaks on baseline pages 1 and 2 were
7.59 and 7.49 GiB allocated VRAM. The existing SnapRef budget fallback actually used 0.5 MP
when the requested 1 MP reference keys/values did not fit.

Current page 1 (job 4 in the separate current store) took 541.328 seconds. Its first
composition passed and received four corrections. All four visible appearances retain their
intended garment types/base colours; independent readback found zero outside-mask changes
per correction and for the page. It pauses on unclassified perimeter artwork. Its framing
differs from the baseline: these are independent real draws with fresh seeds, not a paired
causal experiment.

All six page jobs have now finished at perimeter review:

| Version | Page | Job | Seconds | Peak allocated GiB | Actual route |
| --- | --- | --- | --- | --- | --- |
| Before | 1 | 3 | 450.549 | 7.59 | Composition |
| Before | 2 | 4 | 604.560 | 7.49 | Second whole-page composition |
| Before | 3 | 5 | 1506.885 | 7.50 | Third composition and five frame redraws across three frames |
| After | 1 | 4 | 541.328 | 7.59 | Composition |
| After | 2 | 5 | 455.331 | 7.50 | Composition |
| After | 3 | 6 | 882.819 | 7.51 | Composition and two redraws of frame 1 |

The current page 3 source was refused at 10.3 heads tall, and its first frame redraw at 8.5;
the second frame redraw passed the unchanged 8.0-head limit. Frame redraw 42 has a red jacket
over white. All three actual Min corrections (57, 59, 61) retain that outfit despite consuming
the original blue-hoodie reference. The final six-person composite is artifact 63. Ara retains
the green outer layer and white shirt with visible blue jeans. Minor hair/hand changes remain;
this is not a claim of identical identity, pose or expression pixels inside the masks.

Current page 2 retains a source-art concern: Ara overlaps interior raster divider lines. Its
accepted detection cuts her head away from the torso and leaves a headless green torso piece
above Min in the final detected frame. The four corrections preserve the composed poses and
do not repaint that torso piece as Min. This is not an accepted layout. Final perimeter/crop
checks have not run, so it is not yet evidence of a defect in those checks or a valid export.
Of the 14 intended current appearances, 13 have judgeable visible clothes and show no clear
garment/base-colour drift. The remaining Ara head crop has insufficient clothing evidence;
the additional torso piece is also unjudgeable as an independent appearance. Neither receives
credit as a clothing success. Exported appearances must be counted again after actual cuts.

Independent readback passed for all 28 actual corrections: zero changed pixels outside each
mask and each page's combined masks. The current page 3 comparison starts from frame-composited
source 44, preserving the separate provenance of whole-frame redraws. Each of the six browser
receipts records five clicks and zero errors. All six page-job reservations and both reference
reservations are used. No saved-stage job or export has been submitted; no assembled fallback
has executed. No paid request beyond the four script requests was made.

`saved-composite-comparison.png` in the ignored results directory shows both references and
all six composites, explicitly labelled before export. Per-page `*-corrections.png` sheets
retain sources, magenta masks, references, outputs and actual prompts. The independent
`*-pixels.json`, queue/browser receipts, provider usage and original failed drawings remain
alongside them. These images are presented as interim evidence; explicit acceptance remains
pending.

Renewed approval is required before exceeding any approved cap. All subsequent actual usage,
blocked pages, route coverage and visual drift counts must be retained here.

### Approved local continuation

The person selected **Extend local run** on 2026-11-15: up to two further page draws and six
saved-stage jobs, with no further paid calls or reference jobs and no change to internal
retry limits. The durable counters now allow eight page jobs in total plus six processing
jobs. `--saved-only` refuses uncached artwork-generation steps before execution; it does not
pretend a missing generated result exists. The continuation uses the empty scratch provider
file and refuses further provider calls. The updated helper self-check passed:
`PASS: paid/model/endpoint/unknown-usage, extended job caps and saved-stage generation guard`.

The first saved-stage submission, current job 7, retained composite 19 and made zero artifacts
or generation steps in 19.637 seconds. It correctly refused cleanup that would cut protected
artwork. Readback isolated two causes in the shared outline calculation: a dark doorway was
treated as a 62-pixel stroke, which would remove 1,041 protected hoodie pixels, and a shaded
blue garment edge was included in the lower frame's stroke, threatening another 15 pixels.
`outline` now measures the dark stroke's local tone rather than treating every pixel under
the broad line-art threshold as the stroke. The protected-artwork refusal remains unchanged.
Twelve rotated dark-wall/shaded-clothes cases and the existing protection checks passed:
`273 passed in 139.37s`. After the final docstring cleanup, the redraw-crop check and those
twelve cases passed again: `13 passed in 3.76s`.

Through the editor, job 8 reused the same page 1 composite, made only three managed cuts and
completed automatic lettering in 26.700 seconds. Job 9 similarly retained page 3 composite 63,
made four cuts and completed in 33.518 seconds. Actual PNG export buttons downloaded both
pages, and their clothing, fitted text and visible tails were inspected. Uniform fitting can
leave whitespace in the requested frame when MOSS's detected aspect differs; it remains visible.

The retained current page 2 additionally exposed a shared validation gap: its head and garment
were joined across raster divisions but accepted in separate correction crops. The rectangular
frame validator now refuses substantial artwork bridges across a white gutter, including a
small inspection halo when shared-border splitting puts the gutter just inside a crop. Partial
intrusions and unbroken shared ink borders remain supported. Resumes recheck immutable source
frame geometry before reusing segmentation; they still reuse validated masks/detections for
valid sources. This adds no model or correction stage and changes neither retry limit.
The first focused run passed `109 passed in 318.27s`; actual saved-image readback then exposed
the missing gutter-halo case. The strengthened check now rejects retained source 21 and keeps
sources 4 and 36 valid. Its rotated regression includes both halo and ordinary detections.
The final geometry/resume checks passed `112 passed in 114.69s`, and the affected production
recipe API checks passed `62 passed in 680.63s`. The test cleanup audit retains these cases:
they cover current crop protection, valid shared borders, partial intrusions, substantial
cross-frame silhouettes and source revalidation after a saved segmentation receipt. None
duplicates the existing clothing propagation or outside-mask regressions.

Current job 10 is the first additionally approved drawing job. The editor's saved-stage
action reused source 21, which the repaired validator refused, then drew sources 71 and 72.
Those contained one and two readable frames respectively instead of three. With the existing
composition attempts exhausted, the production recipe entered assembled fallback from its
retained scaffold 20 and drew the three frames independently. This was not a forced fallback,
a fabricated model result or an increase in retry limits. The actual frame drawings and
character corrections remain in progress; entering the route alone is not acceptance.

Job 10 subsequently completed in 1,515.711 seconds, with 7.49 GiB allocated peak. It made six
MOSS drawings (two remaining page attempts and four frame drawings), then four real Anima
corrections (99–102). The first solo-Ara frame drawing was refused for extra comparable foreground
people and replaced within the existing frame retry budget; its retained inputs remain available.
Its assembled source is artifact 96 and
the corrected composite is 103. All three panels reached `done`, automatic lettering completed,
and the editor's PNG export button downloaded the finished page. The browser receipt records
eight processing clicks, six export clicks and zero browser/HTTP errors. No generation response
was mocked and no frame/reference/correction setting changed.

Independent readback of those four additional corrections found zero changed pixels outside
each correction mask and zero outside the page's combined masks. Together with the original
28 corrections, all 32 evaluated corrections pass that isolation check. The original failed
current page 2 and its four corrections remain separate evidence, not hidden successful art.
The final current pages cover composition (page 1), assembled fallback (page 2) and frame redraw
(page 3). All 14 final appearances have judgeable clothing and show zero clear garment/base-colour
drift: four blue-hoodie/green-cardigan appearances on each of pages 1 and 2, and six appearances
with Min's deliberate red jacket/white shirt and Ara's unchanged wardrobe on page 3. Cool rain
light desaturates the page 2 clothes; warm doorway light makes Ara's page 3 green more yellow.
The garment and base-colour judgments do not require identical pixel colours.

The correction comparisons retain the composed gross poses and expressions, but fine facial,
hand and book details vary inside the masks. Page 2 adds a book at Min's walking hand, simplifies
its cover and adds rain/sweat detail to Ara's concerned face. Some hair shape and clothing folds
also vary. The page 3 export retains conspicuous contain-fit whitespace. These limitations are
visible in the exports and reference/mask comparisons and are not a perfect-identity, acting or
finished-manga-quality claim. Explicit clothing-continuity acceptance remains pending.

Baseline final-boundary processing will use the same repaired `outline` function as the current
version, so a crop bug cannot obscure the garment comparison. Its MOSS/Anima generation,
segmentation, assignment, requests and images stay frozen. The verification helper replaces
only that function in the scratch baseline copy, asserts every other AST node is unchanged,
and records before/after source hashes in `baseline-boundary-patch.json`. The old baseline's
overbroad close-up mask still threatens 3,092 protected pixels, including raster-border pixels,
and remains unsafe to crop; the shared protection check is not weakened to finish that example.

The baseline was then operated through the same editor controls in generation-refusing
`--saved-only` mode. Page 1 job 6 completed in 18.529 seconds and page 2 job 7 in 24.414 seconds;
each made exactly three `comic.page_cut` artifacts and reused its original composite (17 and
35 respectively). Both PNGs were downloaded through the production export button and inspected.
Their eight evaluated appearances show zero clear garment/base-colour drift. Page 3 job 8 took
32.143 seconds, reused composite 81, made zero artifacts and remained in `review` with
`frame border cleanup would cut protected artwork; inspect its bounds`. No export was attempted
for that known blocked page. Its six checkpoint appearances include the three clear Min wardrobe
failures and one uncertain Ara trouser-colour case described above. Thus the broader baseline
comparison is three clear failures out of 14 evaluated appearances, with eight from final exports
and six explicitly from a refused checkpoint. These denominators must not be conflated with
14 baseline appearances from completed exports. The current final-export comparison is zero clear failures out
of 14 evaluated appearances.

One baseline image-link popup observation timed out before any job submission. A read-only
browser probe verified the real artifact link, and repeating the ordinary editor clicks opened
it successfully. The failure receipt remains retained; no job was resubmitted or duplicated.
The successful baseline processing and export receipts each record zero browser/HTTP errors.

All five actual final PNGs are 1702 × 2400. The final comparison reader loads both references,
those five exports and the refused baseline checkpoint. Its browser check loaded all eight images,
opened all five reference/current full-resolution links and recorded zero browser errors.
The comparison image is `results/exported-clothing-comparison.png`; the original-resolution
reader is `results/clothing-comparison.html`, beside all individual PNGs and correction sheets.

| Final PNG | SHA256 |
| --- | --- |
| `after-page-1-export.png` | `26a4d79bdadeedf13d9428ee2f6663e22decf15073bb97c284eeef4de5d758d3` |
| `after-page-2-export.png` | `6f8791da18bbd7e3d3bdece7d0a0788b782bd382369d101040c5ddd17c491b40` |
| `after-page-3-export.png` | `4ad631e60b179c1f394dee4c8ef7844006951332643dc7ec2f54c2d7df8645d1` |
| `before-page-1-export.png` | `221099881a04ba6b574b742576b3c43ec045b5fd32c3ff7170d164136692cb76` |
| `before-page-2-export.png` | `a118aaef156da4b41d71ed7b26ce0dd127f573a18c2f1c64d9bc757bbd2cb0e0` |

Final actual usage is two reference jobs, seven page drawing jobs and six saved-stage jobs.
One additionally approved page drawing reservation remains unused. There are still only four
paid requests, 8,614 input tokens and 5,069 output tokens, at $0.015259 total under the approved
$0.50 cap. The local continuation made zero paid calls. No additional work is inferred from
the unused drawing allowance. The final test cleanup audit retained every current regression
and removed none, including the added boundary tests and the helper's passing cap self-check.

### Explicit acceptance, 2026-11-15

All three current rendering routes completed through the production app and final PNG export.
After presentation of the reference comparisons, original-resolution reader and all three
current PNGs, the person submitted both selections:

- `Baseline: Use refused baseline (Recommended)`
- `Clothing: Accept clothing (Recommended)`

The approved evidence requirement is now three current final exports covering composition,
frame redraw and assembly, compared against two baseline final exports plus the safely refused
third baseline checkpoint. The checkpoint remains failed and unexported; its six appearances
are reported separately from the eight appearances in baseline exports. This changes the
before/after acceptance evidence only. The production goal, exclusions, runtime limits,
spending cap, pixel isolation and explicit visual-acceptance requirement remain unchanged.
The completion report must publish this revision with `spec-update` at current revision 1.

The person's clothing acceptance applies to these presented examples, including the intentional
red-jacket change and disclosed lighting and minor face/hand differences. It is not merge
approval or a claim of perfect appearance on every possible page. Final repository verification
remains server-owned. The scratch backend and Vite listeners were stopped by verified process
IDs after all submitted jobs reached terminal states; the comparison reader and original PNGs
remain local.

## Review round 1: durable wardrobes and inspectable runtime evidence

F1 identified a genuine archive-contract defect: populated wardrobes were emitted under
version 1, whose frozen reader forbids those fields. The expanded property covers page-only,
script-only, combined and empty wardrobes against both readers, with all three perimeter states.
Unchanged documents remain version 1. Wardrobe-bearing packages declare version 2; current
imports reject wardrobe fields falsely labelled version 1 and mismatched manifest/document
versions before storing anything. Two document surfaces and both version declarations are
checked separately. Export status reports the archive's actual version, and new export requests
do not reuse older unversioned cache entries; those historical files remain downloadable.

F2 identified a genuine loss mechanism: the base writer rebuilds `sfx` and drops unknown siblings.
Wardrobes now live in independent `stage_state_json.outfits`, with version 1 and per-document
maps. Reads also understand the initial nested form; startup normalizes it once without changing
artwork. Both base page and state writers are tested against six document instances: current
pages, retained pages, the saved panel script, two run results and a replaced script. Current
and retained page reads follow stable panel IDs through base restoration. Explicit clears remain
cleared even when a retained snapshot has another wardrobe, while that snapshot keeps its data.
The existing perimeter/base-restoration property also checks wardrobe preservation. These are
five document classes, with two separate run-result instances, using one shared storage boundary.

F3 reproduced a correction preview containing sheet clothes when the same omitted field was
preserved by save. A shared inheritance function now handles save plus both preview inputs:
the selected draft and the optional complete page list. The property table checks omission,
replacement and explicit clearing in both request forms, including saved readback and identical
resolved requests and input hashes. No new request field or public picker is added.

The first corrected property run passed 23 cases in 337.31 seconds. Subsequent cleanup folds
the old empty-only frozen-reader test into the version/property table and the old save-only
client test into the preview/save table. The former rejection of archive version 2 is replaced
by rejection of an unsupported version, because version 2 is now an intentionally supported
format. Existing safety and rollback tests remain; final focused results belong to the
current-head completion report rather than being inferred from this interim run.

F4 is addressed by the registered `comic-clothing-editor` flow and its tracked contract in
`clothing-local-contract.md`. It reuses the existing committed-source bootstrap, disposable
server/build runtime, cleanup and inline `local-evidence` receipt. Observations contain the
actual head and built frontend, environment/scope/browser identity, six isolated HTTP contract
cases, editor save/reopen actions, versioned archive import, PNG dimensions and its hash. It
uses synthetic imported art and forbids provider/generation jobs. The earlier GPU drawings and
the person's accepted comparison are explicitly reused implementation-owner results; storage,
versioning and preview repairs do not change their prompts, sampling, masks or pixels. They
are not represented as a new current-head GPU run or a server-owned certification. Final
offline commands and runtime observations are reported inline before the review disposition.

The registered clothing flow first passed at `d222b4c`: six HTTP cases, an editor lighting edit
and reopen, a version-2 layered round trip and a 1702 × 2400 PNG download. Its inline receipt
identified Python 3.12.14 and Chromium 149.0.7827.55, with frontend/backend both at that commit,
zero browser/HTTP errors and both owned servers stopped. This is an implementation-owner
runtime receipt, not a server-owned certification. A later harness-only repair adds explicit
scratch-destination assertions and a three-row denial property for both provider entry points,
queue submission and unowned destinations; final-head runtime evidence is reported separately.

The final test cleanup audit covers the export, hybrid API, rollback, outfit and isolated-runtime
test files. It folds the two old narrow test names into stronger property tables, removes the
redundant initial populated-preview assertion from that expanded table and retains current
version-one compatibility, version-two rejection by older readers, unsafe-import, recovery,
mask isolation and rollback coverage. No current guard is weakened or skipped to obtain a pass.

The first browser repeat at `23df2fc` completed its API cases but reached the default 30-second
UI observation deadline before the character prompt appeared. The same retained disposable
store was reopened diagnostically: the selected panel first showed `calculating`, then its
actual preview returned HTTP 200 and exposed the expected character prompt within a 40-second
observation. The fixture had no model weights, and cold catalogue/preview work ran alongside
the focused offline suite. The verifier now waits up to 90 seconds for that actual prompt,
within its existing 180-second browser-command bound, and retains a screenshot and visible text
on failure. It does not supply a fake preview or change product loading, generation or retry
behaviour. This failed attempt remains separate from subsequent passing evidence.

## Review round 2: retain emitted results

F4 recurred because the round-1 response named emitted receipts but did not make their
contents available to the read-only reviewer. Adding a runnable flow was insufficient.
The [tracked execution packet](evidence/clothing/66b57e4/README.md) now retains the three
actual receipts at the reviewed `66b57e4` head, browser action/request records, screenshots,
synthetic exported images and archive, pixel measurements and a fresh focused offline run.
It identifies the implementation owner and preserves each execution's original head.
There are three affected flow receipts, not one wardrobe-only result.

The packet manifest binds supporting bytes and runtime input object identities. A three-row
property test checks complete passing registered observations, matching execution/build
identities, successful HTTP records, retained file hashes and recorded application inputs.
Reuse additionally checks that the current runtime input identities are unchanged.
This round changes evidence packaging and that test only; no application, renderer, model,
retry, fixture or verifier source changes. Fresh final-head executions belong in the repair
response. They remain owner executions pending server certification, not an asserted
replacement for the server's round command or final verification.

## Review round 3: enforce reuse against the reviewed head

Re-analysis of F4 found that the round-2 integrity test resolved each input only at the
historical execution commit. The separate manual comparison against the reviewed head was
absent from the automated gate, so a later application change could reuse stale receipts.
The original regression reproduced this gap in 14 disposable-repository cases: every case
expected refusal after advancing `HEAD`, but the historical-only assertion accepted it.

The shared retained-input assertion now resolves every input at both its recorded commit
and the reviewed `HEAD`. Missing or unequal objects refuse reuse. The denial table covers
changes and removals across all seven recorded input groups. Its control advances `HEAD`
with documentation and wiki changes only and remains accepted. The existing three-flow
packet checks call this same assertion, covering the wardrobe receipt, two other flow
receipts and their retained offline evidence without duplicating a weaker historical check.

Only tests and evidence documentation change in this round. The tracked runtime executions
at `66b57e4` retain their original build, environment and implementation owner; current-head
test results establish whether those exact runtime inputs are still reusable. The fresh
round-2 executions at `6aa2718` and the original accepted real-model artwork remain identified
owner reports, not new executions or independent server certification for this repair.
No provider call, model generation, retry limit or application behaviour changes.

## Server gate repair: legacy hashes and live test polling

The server-owned full run reported 2077 passes and two failures. The legacy staging test
derived its expected historical hash from the current model dump, which now includes an
empty wardrobe extension. Its expected value now comes directly from the independent old
JSON fixture. Four absent/empty prose-and-wardrobe forms must keep that hash, while a
nonempty intentional wardrobe must change it. The standalone untyped empty-map assertion
in the outfit tests is folded into this stronger typed-document property.

The cancellation test polled live SQLite rows from the test thread, outside the queue's
event-loop store contract. A thread-affinity assertion reproduced that violation in both
pending-output and saved-checkpoint cases before the fix. The polling read now runs through
the application portal, returning the run and its artifacts together. Its explicit checkpoint
write also uses the portal and reuses the same artifact snapshot. The two other artifact
inspection sites in that test module run after their jobs settle and remain unchanged.
Both cancellation cases still require exactly two drawings, successful resume without
resampling and unknown timing for the recovered output; no database timeout or retry limit
was increased. These repairs change tests and this record only. Application/runtime inputs
and the accepted artwork remain unchanged; final gate execution remains server-owned.

After the final test cleanup, the focused cancellation cases, legacy staging hash, outfit
unit file, twelve stored-generation hash cases and three retained-evidence checks passed:
`31 passed in 127.22s (0:02:07)`. The server's full suite and chained debt check were not rerun.
