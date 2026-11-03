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
