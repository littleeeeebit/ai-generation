# Romantic comedy: MOSS and SnapRef v2a-pre2 comparison

## Revised demonstration requirements

The dependency-recovery implementation remains in scope. The person additionally asked for
an actual romantic comedy with approval checkpoints. Their subsequent choices are authoritative:

- Fifteen pages, a high-school first-love story during a casual-clothes weekend date.
- Episode style `@wagashi \(dagashiya\)`; a faceless male lead.
- Anima-generated character references, using Danbooru tags and a portrait 2:3 ratio.
  Natural-language age tags are excluded. The person approved the male and selected female
  candidate 2 from five real Anima candidates.
- The complete 61-panel storyboard and one requested candidate per panel are approved.
  Render page 1 for visual judgment before generating pages 2–15.
- After seeing page 1, the person reported incorrect balloon directions, face overlap and
  reference-style drift. They then requested the same page on Anima with the exact
  [SnapRef v2a-pre2 release](https://huggingface.co/0ppxnhximxr/snapref-v2a-pre2), for comparison.

This does not authorize paid script/layout calls or imply approval of the resulting page.
The remaining fourteen pages and final exports are unfinished at this checkpoint.

## Exact adapter and configuration

The release is an Anima base v1.0 reference adapter, not a MOSS adapter or an ordinary LoRA.
Its BF16 weights retain the existing `anima_ref_kv/1` format and reference/target streams.
Upstream code was read as source only; ComfyUI was not run or modified.

The catalogue pins `0ppxnhximxr/snapref-v2a-pre2` at
`50defbc0454738cdfc5ee104ff9e9649dd64c71e`. The 381,821,960-byte BF16 file, licence and notice
passed the pinned repository's `SHA256SUMS` through `tools/fetch_models.py`. The weights are
under the CircleStone Labs Non-Commercial License v1.2. No FP8 weights were used.

`STUDIO_SNAPREF_VERSION=v2a-pre2` explicitly selects the preview at backend startup. The
default remains `v1a`; invalid values are refused, and each version has its own model path.
The existing Settings screen exposes the choice and restart requirement. No adapter is
downloaded by changing this setting. Job timing notes identify the actual adapter filename,
mode and strength. The Anima conditioning algorithm is unchanged.

The running scratch backend used `artifacts/romcom-approved/data`, an empty agent-created
provider env file, `STUDIO_COMPILE=0` and port 8765; Vite used 5173. The scratch `controlnet`
junction was renamed to `controlnet-shared` and replaced by an owned directory before the
download. Thus the new adapter was installed only below the scratch data directory, without
overwriting the repository's model files or the normal installation's v1a.

## Actual browser and GPU results, 2026-11-03

The original fifteen-page MOSS episode is `912acb8c-e847-4cf2-9d3e-5a6e305ad04a`.
The separate one-page Anima comparison is `b5ce3cc5-0414-4e25-9b31-645b10b71a2d`.
Both use the approved references: male artifact 8 and female artifact 10, sheets 1 and 2.
Only agent-created records, prompts and pictures were inspected.

The agent clicked the actual editor's Draw button for each of four Anima panels and watched
jobs 20–23 complete. All four used Anima engine 2, 1 MP, 30 steps, CFG 4.5, CFG end 1,
the exact artist tag, SnapRef `cs`, strength 0, reference size 1 MP and no reference guidance.
The two-person panels received `[8, 10]`, stitched left to right by the existing adapter.
The single-person panels received `[8]` and `[10]`. No automatic identity retry ran.
No face detail, colour match, unifying pass, upscale or paid provider was involved.

The layout and Korean dialogue are the same. Anima receives dictionary-checked Danbooru
scene tags, while the earlier MOSS renders used natural-language scene descriptions.
Seeds differ. This is a practical renderer comparison, not an experiment isolating the
adapter's effect from the base model and prompt format.

| Panel | Anima job / artifact | Seconds | Peak allocated VRAM, GiB | Visual observation |
| --- | --- | --- | --- | --- |
| 1 | 20 / 18 | 52.111, cold | 7.31 | Faceless boy holding paper; reference colours and linework retained; small figure in a wide station view |
| 2 | 21 / 19 | 20.838 | 7.35 | Girl waves; reference face, denim and green trousers retained; unwanted inner frame and white margin |
| 3 | 22 / 20 | 21.545 | 7.34 | Two leads in the expected order and clothes; unwanted inner frame and white margin |
| 4 | 23 / 21 | 20.996 | 7.35 | Unusable: duplicated people, swapped clothing and model-drawn garbled balloons |

The earlier MOSS jobs 15–18 took 285.287, 173.434, 172.235 and 158.361 seconds.
Anima's style is visibly closer to the approved Anima references, but panel 4 is not an
acceptable comic panel. Its tagger agreement was nevertheless 0.818: agreement does not
detect duplicated characters, role swaps or unwanted lettering. No quality pass is claimed.

The initial balloons were locked at provisional speaker coordinates. The agent corrected
anchors from the actual rendered heads, added protected head rectangles, unlocked placement
and clicked Place balloons for MOSS job 19 and Anima job 24. This uses the existing placement
algorithm; it is an editorial repair of this fixture, not a general balloon-algorithm fix.
The original flawed MOSS SVG was retained before the repair. The model-drawn balloons inside
Anima panel 4 remain visible and explicitly labelled as a failure in the comparison.

One `Failed to fetch` page error occurred during the first Anima browser run. All four jobs
and artifacts completed. Its original receipt is retained; no cause is asserted. A fresh
browser then opened Settings, verified the selected preview and its three options, opened
the comparison episode, placed balloons and reloaded the editor. It recorded zero page
errors, failed requests or HTTP errors; artifacts 18–21 persisted after reload.

The visible comparison window shows both complete 1702 × 2400 lettered pages, the two
approved references, all four original panel pairs, timings and the failed fourth panel.
It remains open for the person's judgment. Neither page has been visually approved, and
pages 2–15 remain unrendered.

Evidence and assert-based browser helpers remain outside Git under
`artifacts/romcom-approved/`. In particular, `results/snapref-v2-comparison/` holds
`manifest.json`, `report.json`, `browser-recheck.json`, `setting.png`, the four originals,
canonical SVG/PNG page, `comparison.html` and `comparison-screen.png`.

## Focused checks and cleanup

All Python commands ran through the existing `ai-generation` conda environment.

- `python -m pytest backend/tests/test_snapref.py -q`: 16 passed in 18.02 seconds.
- `python -m pytest backend/tests/test_screens.py::test_snapref_preview_is_explicit_and_uses_its_own_pinned_files backend/tests/test_comic_identity.py -q`:
  23 passed in 62.35 seconds after the final startup validation change.
- `npm run gen:api`: passed against the scratch backend; the generated API schema has no diff.
- `npm run build`: passed; existing Vite configuration and chunk-size warnings remain.
- `python -m pytest backend/tests/test_snapref.py backend/tests/test_screens.py -q`:
  49 passed in 31.23 seconds after the cleanup audit, with production code final.

The cleanup audit covered `test_snapref.py`, `test_screens.py` and `test_comic_identity.py`,
plus the new assert-based scratch browser checks. The synthetic preview-header case guards
the alternate metadata key and checksum filename; the settings case guards the unchanged
default, explicit preview, path/catalogue agreement, API presentation and invalid input.
The updated timing-note assertion still checks the exact memory fallback message. Existing
identity, reference-free and settings regressions remain relevant. No test, skip or xfail
was removed or weakened. Repository-wide final verification remains server-owned and pending.

## Refinement after the person's Anima choice

The person chose the Anima direction, reported strange backgrounds, proportions and flatness,
and clarified that the girl is short and the boy is tall. This updates the creative brief;
it does not approve a new character design or the first page.

Diagnosis began with what actually ran. The original paired prompts had no height difference,
inherited `male focus` from the male sheet, and used the ordinary Anima negative prompt without
exclusions for generated dialogue, repeated views or inner frames. The fixture also assigned
no scene, so the app's normal left/right staging hint never ran. Upstream's pinned
`workflows/snapref_v2a_pre2_two_characters.json` explicitly describes the left and right people.
Omitting that hint was a setup error in the comparison, not evidence that Anima cannot stage
two characters.

Diagnostic job 25 repeated job 23's prompt, seed 2520677792 and sampling settings with only
SnapRef removed. It still generated garbled balloons and extra figures (artifact 22,
16.731 seconds). Thus the adapter alone cannot explain those defects. This API diagnostic
followed an observed app failure; it is not final comic acceptance.

The next actual editor run used a separate one-page fixture,
`68336f98-508a-483a-b42e-276483442761`. It retained references 8 and 10, added dictionary-checked
`tall male`, `short girl` and `height difference`, removed the compositional `male focus` from
the agent-owned male sheet, and specified street/sidewalk perspective, sunlight and shadows.
The saved sheets retain their original reference files. Only these agent-created sheets
were edited. The original MOSS episode keeps its frozen sheet copies and art.

The scratch trial additionally excluded `text, speech bubble, comic, multiple views, border,
framed, letterboxed, chibi`. Jobs 26–29 took 66.220, 20.279, 20.992 and 21.221 seconds.
Their artifacts are 23–26. The garbled balloons disappeared, but panel 4 still duplicated
the boy. These intermediate originals remain in the evidence; they are not accepted results.

The paired panels then restored the existing scene staging, girl right and boy left, and
added an explicit composition caption binding each person's height and clothing to their side
and asking for the same ground plane. Character reference generation remains Danbooru-tag-only;
this panel caption restores the normal comic staging mechanism rather than adding age tags.
The actor descriptions and scene hints are retained verbatim in `report-staged.json`.

| Final displayed panel | Job | Artifact | Seconds |
| --- | --- | --- | --- |
| 1 | 26 | 23 | 66.220 |
| 2 | 27 | 24 | 20.279 |
| 3, staging restored | 30 | 27 | 21.993 |
| 4, staging restored | 31 | 28 | 22.180 |

The latest paired panels show two distinct people in their expected clothes and sides, with
the boy taller than the girl. The copied boy and garbled balloons are absent. Perspective
and cast shadows read more clearly, but the paired poses are stiff and panel 4 exaggerates
the height difference. These are still material visual limitations, not a quality pass.
The person must judge the height gap before further acting/crop refinement and page approval.

The agent confirmed the new head positions, updated protected rectangles and clicked Place
balloons (job 32). The new canonical page is again 1702 × 2400. A fresh browser reload retained
artifacts 23, 24, 27 and 28, with no page errors, failed requests or HTTP errors during that
placement/reload check. The actual visible review window shows the full old/new pages and
the original panel pairs. Pages 2–15 are still unrendered.

The render helper continued to record intermittent `Failed to fetch` errors from editor
reloads after successful GPU jobs, including when it stayed in one editor. All jobs completed,
and the later fresh reload passed. The earlier errors were not erased or diagnosed as solved.

### Scope and regression limits of the trial

The exclusions above were tried by temporarily changing the scratch backend's Anima comic
render defaults. Shipping that global default would invalidate existing render hashes and
broke two frozen-reader keep/resume regressions: the focused three-file run returned
`2 failed, 76 passed in 199.77s`. That implementation and its newly added exclusion test were
reverted, rather than weakening the frozen-reader checks. Production source is unchanged
from `4a832d2`; no global negative-prompt change is committed. The already running isolated
backend retains the trial's loaded defaults until it is stopped. A restart returns to the
committed defaults, so this experiment does not establish persistent normal-app support for
the refined negative prompt. Each actual job still stores its concrete negative prompt.

After reverting, the affected command
`python -m pytest backend/tests/test_comic_identity.py::test_a_group_the_pr_base_carries_into_a_new_run_keeps_its_checks_and_retry -q`
returned `2 passed in 35.99s`. The cleanup audit covered `test_comic_prompts.py` and
`test_comic_identity.py`. The only removed intermediate test was
`test_anima_comic_art_excludes_lettering_and_inner_frames_without_changing_standalone`, which
tested the abandoned global default; all existing regression tests remain unchanged.
This refinement adds documentary evidence only to the committed source.

New evidence is outside Git in `artifacts/romcom-approved/results/anima-refinement/`:
the controlled diagnostic request/result, intermediate originals, staged originals,
`report.json`, `report-staged.json`, `browser-review.json`, canonical page SVG/PNG and
`review.html`/`review-screen.png`. The trial patch is retained there for audit. No paid
provider, private gallery, ComfyUI execution or user model modification was involved.
