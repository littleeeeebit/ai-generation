# Comic clothing continuity

Status: implementation and focused verification in progress. Real three-page exported artwork
and the person's explicit clothing-continuity acceptance are still required. Prompt readback,
synthetic transport checks and character assignment do not establish visual acceptance.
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

The extension uses the existing stage-metadata storage pattern so base page and script JSON
remain readable by the prior schema. Explicit `{}` restores sheet defaults. An older page
client omitting `outfits` retains the saved entries for people it still draws. The editor
prunes entries when their cast member is removed. Empty maps preserve historical document
hashes. Populated maps enter the shared hybrid page hash; compiler version 5 prevents a resume
from reusing incompatible earlier clothing prompts or corrections. Saved originals are retained.
Layered exports omit empty maps for compatibility with the frozen version-1 reader; populated
outfit fields require the updated reader and survive its export/import round trip.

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

Prepare a capped verification proposal naming the provider/model, rates, expected usage and
maximum spend before any paid call. Record every physical provider request and actual returned
token usage, including retries; unknown usage keeps its reserved cost. Obtain renewed approval
before exceeding the approved cap.

Operate three agent-owned pages through the production editor on scratch data, with the same
cast, covering ordinary composition, frame redraw and assembled fallback. Compare references,
before/after outputs and final exported appearances by garment type and base-colour identity.
Count drifted appearances against every evaluated appearance and explain lighting differences.
Also inspect identity, expression, pose and pixels outside correction masks. A route that did
not actually execute cannot be counted as covered; a blocked page remains a failed example.
Present the reference comparisons and exported pages to the person and obtain explicit visual
acceptance before a done report or PR publication.
