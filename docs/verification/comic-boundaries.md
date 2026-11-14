# Comic borders and requested margins

This task preserves the accepted layout through hybrid page assembly. It does not redesign
layouts, change retry limits, repair stored episodes automatically or replace saved originals.
Three real pages and the person's visual acceptance remain required before completion.

## Reproduced causes

The agent-authored sixth-run pages in `artifacts/fifth-run/` supply read-only diagnostic inputs.
The original exports remain unchanged. Their composition resolution is 1024 × 1440; the
canonical preview and exports are 1702 × 2400.

| Observation | Trace | Correction |
| --- | --- | --- |
| Page 5 has thin outer margins | The requested top edge was 72 px, but detection returned 6 px. `build_page` replaced the requested polygons with these raster bounds and disabled vector borders. | Retain requested polygons, border settings, bleed and reading order. Fit panel artwork uniformly inside them. |
| Page 5 has short divider ticks | A frame redraw replaced the interior of a merged raster frame while retaining its sides, including pieces of an obsolete divider. | Replace the whole rectangular raster frame on redraw. The canonical renderer supplies its requested vector border. Historical requests without layout frames and shaped frames retain their former handling. |
| Page 7 includes neighboring artwork along an edge | A detected crop included an adjacent strip; enlarging the whole composite before cutting could mix additional neighboring pixels into the crop. | Use requested-edge evidence to distinguish gutter strips from scene lines. Clean proven rectangular raster outlines after compositing, then cut at source resolution before fitting each panel. |
| White sky and a horizon can resemble a gutter | White rows next to a dark scene line passed the gutter test even when a requested outer frame enclosed them. | Keep white scenery when the nearby requested outer border supplies evidence that it belongs to the scene. |

The final crop requires four enclosing raster sides; a small inspection halo also recognizes
borders that gutter detection excluded from the crop itself. It never expands the returned crop.
Those sides must lie at the detected perimeter, within the inspection halo and the existing
antialias allowance. A rectangular window inset into the scene is not sufficient border evidence.
Confirmed raster outlines are removed from rectangular artwork regardless of borderless or bleed
settings; the canonical vector renderer alone supplies the requested strokes. Shaped artwork is
not trimmed by this rectangular cleanup. The optional
two-pixel antialias padding yields to protected artwork, while the confirmed raster border never
does. A crop through that border that would intersect a protected person mask stops for review.
This distinction preserves the 79 shoe pixels that the padding initially cut on retained page 5;
four rotated regression cases cover the same edge condition without using that page's coordinates.

Head annotations, normalized face/body/fragment detections and speaker anchors move with the
actual crop. The existing canonical SVG performs uniform `contain` fitting, preserving the
complete retained artwork. When detected and requested aspect ratios differ, this can leave
space inside a frame; the visual acceptance must assess that result.

## Geometry evidence

After automatic lettering, `analysis.geometry` records requested and resulting polygon vertices,
art placement, border settings, bleed edges and outer frame margins at 1702 × 2400. It also
records detected polygons and content boxes at the named 1024 × 1440 source resolution.
Polygon coordinates, panel identities, reading order, borders and bleed must match exactly.
Raster edge coverage may differ by one output pixel because of antialiasing; a visible vector
stroke extends half its requested width beyond the polygon edge. No fixed layout margin is imposed.

Focused PNG cases use 3.5% and 9% margins and measure all four outer edges after SVG rasterization.
Further cases cover strips on all four sides, residual divider ticks, truncated detected borders,
edge scene lines, white sky, protected figures, deliberate frame features and annotation transforms.
Panel-center colors in the final PNG verify the right-to-left top pair and the lower tier's order.
The production recipe API cases exercise composition, frame redraw and assembled fallback with
synthetic images; these offline cases do not substitute for live model acceptance.

## Live comparison status

The isolated store is `artifacts/comic-borders/data`, served by the production backend on port
8765 and Vite on port 5173. The agent operates the Comics editor with Playwright; the gallery and
LoRA directory belong to this scratch store. Hosted credentials are excluded from its launch.
Paid provider calls and paid spend are both zero.

The agent prepared a three-page bookshop fixture through the comic API, opened `Border comparison`
in Comics, selected each page and panel, and clicked Draw. Page 2's initial two-person portrait
was refused by the existing narrow-frame guard; its undrawn fixture was changed to a solo portrait
without changing the guard. The three accepted submissions are jobs 2, 3 and 4.

Page 1 reached a real frame redraw but stopped after all four redraws failed the existing
proportion check: the last drawing measured 10.7 heads tall against the 8.0 limit. Page 3 also
stopped after four redraws: its last drawing measured 8.8 heads tall. Both queue jobs are `done`,
but their hybrid runs failed and remain in `review`. These are failed acceptance pages. Neither
page exercised assembled fallback; the generation limits and proportion check remain unchanged.

Page 2 completed normal composition and correction. With the final implementation loaded, the
agent reopened Comics, chose `Border comparison`, selected page 2 and its panel, then clicked
`Retry from saved stages`. Job 5 finished with the hybrid run in `done`, reused every saved
artifact and created no new artifacts. The agent waited for the actual canvas artwork, inspected
its preview, opened This page, Advanced, Export, clicked PNG export, and inspected the downloaded
1702 × 2400 page. There were no browser errors. The preview and PNG have clean edges, preserve
the head, body, feet, plants and architectural lines, and retain the requested layout.

Requested polygon margins are 153.18 px left/right and 168 px top/bottom. The first/last dark
raster pixels are x=150/1551 and y=165/2234, within the stated one-pixel raster tolerance after
accounting for the centered 6 px border. Artwork fitting leaves about 15 px of space inside
the top and bottom frame edges. The final-code PNG is byte-for-byte identical to the first
export, showing that recovery did not change unaffected artwork. Evidence is in
`page-2-final-code-preview.png`, `page-2-final-code.png`, `page-2-retry-job.json` and
`page-2-final-code-browser.json` under the scratch artifact directory.

Scratch scripts, API receipts, diagnostics and screenshots remain under `artifacts/comic-borders/`,
outside Git. Artwork-only diagnostic exports reconstructed from retained inputs are explicitly
separate from production-app acceptance. `retained-before-after.png` shows the actual saved
exports for pages 3, 5 and 7, artwork-only diagnostic results, and the protected input masks.
Their diagnostic output margins are 102.12 px left/right and 120 px top/bottom, as requested by
those layouts. Retained page 3 used assembled fallback, and page 5 includes a frame redraw.
All three diagnostic crops now preserve their person masks, including page 5's shoe pixels.

These historical pages already store the detected polygons as their adopted layouts. Their
original requests and `source_page` snapshots retain the earlier requested layout. Retrying the
unchanged saved page would therefore check its adopted layout; editing it back changes the input
hash and correctly refuses to reuse an unrelated saved attempt. No historical page, receipt or
hash has been rewritten to manufacture acceptance. A deliberately reconstructed scratch fixture
would need to be identified as retained-attempt replay rather than fresh generation.

## Fresh route comparison

The person chose fresh local pages rather than reconstructed historical receipts. All new
fixtures use manually authored scripts validated by the production API; generation starts with
the editor's Draw button. The existing limits, models and generation stages are unchanged.

| Fixture and job | Actual route and result | Acceptance |
| --- | --- | --- |
| Original fixture page 2, jobs 3, 5 and 9 | Normal composition; saved-stage reprocessing completed. | Preview and PNG inspected. |
| `Fresh border route comparison` page 1, jobs 6 and 10 | Two page redraws before a readable composition; the middle and bottom panels each passed their first frame redraw. Correction and lettering completed. | Preview and PNG inspected. |
| Same fixture page 2, job 7 | The model returned empty panels and the recipe reported `done`. | Failed visual acceptance; never counted as successful artwork or fallback. |
| `Fresh nested border comparison`, job 8 | First composition found six frames for eight; the next was accepted and completed without assembly. | Does not exercise fallback. |
| `Fresh thin-tier border comparison`, job 11 | All three compositions were refused; the production recipe assembled all four requested frames. Their drawings took 1, 1, 3 and 1 attempts, followed by correction, lettering and final geometry validation. | Preview, corrected result link and PNG inspected; no stray strips or border fragments. |

The window regression first failed with a proposed crop of `(25, 25, 375, 275)` on a 400 × 300
scene whose window begins 20 px inside its edge. After restricting border evidence to the
detected perimeter, all 21 geometry cases passed. The agent restarted the isolated backend
and used Retry from saved stages for jobs 9 and 10, then downloaded their PNGs in the editor.
Both reprocessing jobs created zero artifacts; both exported PNGs are byte-for-byte identical
to their earlier versions. This verifies recovery and unchanged artwork under the final fix.

The redraw page's requested margins are 102.12 px left/right and 144 px top/bottom at
1702 × 2400. Its first/last dark raster pixels are x=99/1602 and y=141/2258, within one pixel
after accounting for the centered 6 px border. The inspected preview and export have clean
edges, preserved heads, hands and architectural lines, correct reading order, and two correctly
placed dialogue balloons. Uniform fitting leaves visible space inside several frames because
the detected artwork's aspect ratios differ from the requested frames. The person accepted
that appearance with the three-page comparison.

Final-code evidence is `page-2-perimeter-final.png`,
`fresh-episode-page-1-perimeter-final.png`, `tier-episode-page-1-final-code.png` and their
corresponding preview images and browser receipts under `artifacts/comic-borders/`.
The agent also opened each page's corrected result from its editor link; all three loaded
at 1024 × 1440 with no browser errors. The empty-page export is explicitly named
`fresh-episode-page-2-failed-blank.png`. Paid calls and paid spend remain zero.

The assembled page preserves its narrow tiers, clean frame edges, window mullions, plants,
retained figures and hands, and the final dialogue balloon. Its requested margins are 102.12 px
left/right and 120 px top/bottom at 1702 × 2400. The measured dark raster bounds are
`[99, 117, 1602, 2282]`, within the same one-pixel tolerance for the centered 6 px border.
Its existing MOSS stages made three refused whole-page compositions and six frame drawings;
the existing Anima stage made four character corrections. No generation stage or limit changed.

`fresh-three-route-comparison.png` presents the three selected routes, and the adjacent JSON
records each job, actual export hash, measured raster bounds and requested/resulting geometry.
The Before column reconstructs the frozen `d368c3c` page renderer on the same final composite,
including its detected polygons and lettering transforms. It demonstrates the renderer's
geometry change without introducing a different drawing; it is explicitly an offline
reconstruction, not a second live run of the old generator. The After column contains the actual
PNGs downloaded in the production editor. Each exported PNG was also compared pixel-for-pixel
with the current canonical renderer, and all requested/resulting frame vertices match exactly.
The earlier actual historical exports remain available in `retained-before-after.png` and the
unchanged `before-p3-export.png`, `before-p5-export.png` and `before-p7-export.png` diagnostics.

The three production routes completed visual inspection by the agent. On 2026-11-14, the person
explicitly accepted the linked comparison and all three exported pages by selecting
`Accept these pages (Recommended)`, including the redraw page's visible inside-frame white space.
Final server verification remains pending. No PR has been published.
After acceptance, the agent confirmed that no scratch jobs remained active and stopped the
task-owned backend and Vite servers. The scratch comparison artifacts remain available for review.

## Focused checks and test cleanup

The final focused checks cover geometry, hybrid recovery, production recipe routes and exports:

```text
C:/Users/dasdk/anaconda3/envs/ai-generation/python.exe -m pytest backend/tests/test_comic_boundaries.py backend/tests/test_comic_hybrid.py backend/tests/test_comic_hybrid_api.py backend/tests/test_comic_export.py -q
156 passed in 320.90s (0:05:20)
```

The final geometry file also passed on its own:

```text
C:/Users/dasdk/anaconda3/envs/ai-generation/python.exe -m pytest backend/tests/test_comic_boundaries.py -q
21 passed in 2.43s
```

The server owns the repository-wide pytest gate; it has not been duplicated by this
implementation session. No `verification.toml` is present. Three-page visual acceptance is
complete; final server verification remains pending.

The cleanup audit covers `test_comic_boundaries.py`, `test_comic_hybrid.py`,
`test_comic_hybrid_api.py` and `test_comic_export.py`. Every retained case guards current behavior
or a possible regression, including historical receipt recovery and shaped-frame handling.
No obsolete, superseded or duplicate cases, stale skips or stale xfails were found; none were removed.

## Review round 4 repair

Historical evidence: the round-5 explicit-intent repair below supersedes this gutter-based
classification. See `boundary-local-contract.md` for the current F1/F3 contract and recheck.

F3 reproduced a false crop of legitimate four-sided perimeter scene detail with no protected
people. Four long dark sides alone cannot establish a raster frame. Final cleanup now also
requires exterior evidence: a requested-edge-qualified neighboring strip already removed by
`_trim_strips`, or an adjoining white gutter outside the detected outline, at the existing
resolution-relative gutter width. Without it the original crop stays intact. Borderless and
bleed settings still do not exempt proven scaffolding from cleanup.

The property `test_scene_rectangles_without_exterior_gutters_keep_every_pixel` covers flush
and inset rectangles, page-edge and offset crop origins, and eight border/bleed combinations.
The flush case failed against the prior implementation before repair. The stronger property
folds in the old inset-window test. Scaffolding export, residual-tick and antialias-protection
fixtures now include an exterior gutter, supplying the evidence absent from the scene case;
their clean-pixel and protected-artwork assertions remain. The fragment production fixture
also supplies gutters in both fresh and recovered runs. A separate production-recipe test
checks unchanged scene pixels and final content bounds for flush and near-edge rectangles.

The shared cleanup has one production caller. Two other consumers of `outline` were audited
separately: `pad` changes synthesized padding and copies the source picture back intact;
the shaped/legacy redraw path replaces the interior while retaining the original perimeter.
Neither performs the final crop fixed here. Requested layout, reading order, render stages,
retained-attempt recovery and `FRAME_REDRAWS = 4` are unchanged.

The test cleanup audit covers the four affected geometry, hybrid, hybrid API and export test
files. The inset-window test is folded into the scene-rectangle property; the other tests
guard distinct current behavior. No stale skips or expected failures were found.

Focused validation after the final code and cleanup audit:

```text
C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output -n ai-generation python -m pytest backend/tests/test_comic_boundaries.py backend/tests/test_comic_hybrid.py backend/tests/test_comic_hybrid_api.py backend/tests/test_comic_export.py --tb=short -q
261 passed in 493.80s (0:08:13)
```

The development editor check ran with
`conda run --no-capture-output -n ai-generation python -I artifacts/comic-borders/f3-dev.py`
on code commit `b5c8905c8d6ba370c7ddf0c05429ba0687a1ea32`. It reused the isolated synthetic
engine and three-route browser fixture, then operated Draw, preview reload and PNG export
for two additional scene rectangles. Both retained every source pixel and their complete
1024 by 1440 content bounds. All five 1702 by 2400 exports matched their previews pixel for
pixel; the three route pages also matched the intended clean render with their own requested
margins and edge styles. The agent inspected all previews and the export comparison visually.
The retained scene outlines are intentional test detail; the route fixtures contain no
residual raster scaffolding. These are geometry fixtures, not a new illustration-quality or
narrative acceptance run.

`artifacts/comic-borders/f3-current-head-nmiji_qx/` contains `development-observation.json`,
`scene-observations.json`, per-page previews/exports and `f3-export-comparison.png`.
Both browser runs reported zero errors. Hosted calls were disabled, paid calls were zero,
and both owned servers stopped. This is development evidence; server-owned final verification
remains pending.

## Review round 5: explicit perimeter intent

The exterior-gutter heuristic from round 4 is superseded. Correct-outcome regressions
reproduced both remaining defects: raster frames survived borderless/full-bleed exports
without gutters, and scene rectangles were cropped with gutters. Identical pixels cannot
establish their semantic origin. The person selected explicit marking on 2026-11-14.

Each panel now stores `edge_intent` (`unclassified`, `raster`, `scene`) and `edge_source`, the
inspected hybrid composite artifact. Existing documents default to unclassified. The selected
panel's processing record offers Perimeter artwork beside the correction-result link. A scene
mark preserves the crop; a raster mark permits perimeter cleanup independently of exterior
gutters and requested vector border/bleed settings. A candidate destructive crop pauses while
unclassified, or when a mark belongs to another image. A fresh drawing therefore needs a new
inspection. Shaped frames remain intact and the existing protection mask can still refuse a
raster crop that intersects a head, body or recognized fragment.

Markings are excluded from the generation hash. Saving a classification and using saved-stage
processing reuses the retained composition, segmentation and correction checkpoints. The
applied marking is recorded with each final panel output. Changing a marking makes that
output stale for acceptance and export until it is reprocessed; the previous image remains
stored. No model stage, generation limit, saved original or historical episode is rewritten.
The final geometry record includes intent and inspected source alongside the unchanged pixel
boundary and reading-order checks.

The same destructive cleanup has one production caller. The other two outline consumers
remain padding synthesis (which copies the source back intact) and shaped/legacy redraw
interior replacement (which retains the original perimeter). Final-output freshness also
reaches stage display, acceptance and export through their shared applied-marking check.

The raster export property covers guttered and full-canvas images across ten border/bleed
styles. The scene property covers the same styles, four insets and three exterior conditions.
The guard property covers absent and stale scene/raster markings against those exterior and
edge-style tables. Production API cases cover classification persistence, retained-stage
recovery without drawing or body detection, new-image invalidation, and stale acceptance/export
refusal. The earlier gutter-authorization, scene-only-without-gutters and raster-only-with-gutters
tests are folded into these stronger current properties. Fragment and other geometry/export
regressions remain.

The shared lifecycle fixture now supplies horizontal tier separators rather than an ambiguous
four-sided outline. Its existing lifecycle assertions are unchanged; explicit image fixtures
own perimeter classification. Frontend blank-panel defaults match the backend's unclassified
intent and null source, so saving an empty panel does not make it appear to hold work when
choosing a smaller layout. The existing layout-conflict test also guards retained markings.

Development browser evidence on code commit `1fcc9cfc00c4e35d46a02e2af7c3146c6f5b1c8d` is in
`artifacts/comic-borders/f5-current-head-8wurvv37/`. The command was
`conda run --no-capture-output -n ai-generation python -I artifacts/comic-borders/f5-dev.py`.
The three production rendering routes passed again. Four additional scratch pages covered
full-canvas borderless and full-bleed raster frames, and scene rectangles with and without
gutters. Each ambiguous page paused before cuts. The browser opened the correction result,
selected the matching intent, processed saved stages, reopened the episode and exported PNG.
Each extra page made exactly one synthetic drawing call, including its retained-stage retry.
All seven 1702 by 2400 downloads matched preview and canonical-render pixels. The agent inspected
the source/export comparison visually. Source outlines disappeared only in raster-marked cases;
scene-marked outlines remained. Browser errors and paid calls were zero; both owned servers stopped.

`explicit-edge-comparison.png` places inspected retained source images above the actual editor
exports. It is a synthetic geometry comparison, not new real illustration acceptance.
`development-observation.json`, `edge-observations.json`, previews, source screenshots and PNGs
retain the measurements and actions. The extra blank-panel browser check on `f680141` used
`python -I artifacts/comic-borders/f5-defaults-dev.py` in the same conda environment. Its results
are in `artifacts/comic-borders/f5-defaults-__ajkfyn/`: Add panel, Save, Reload and Reopen preserved
two panels with unclassified intent and null inspected source. No generation ran, no browser
error occurred, and its owned servers stopped.

Focused checks after cleanup:

| Check | Result |
| --- | --- |
| `python -m pytest backend/tests/test_comic_boundaries.py -k 'marked_scene_edges or ambiguous_unclassified or reject_invalid' --tb=short -q` | 214 passed, 47 deselected in 5.05s |
| `python -m pytest backend/tests/test_comic_boundaries.py -k marked_raster_exports --tb=short -q` | 20 passed, 241 deselected in 41.69s |
| `python -m pytest backend/tests/test_boundary_local_verification.py --tb=short -q` | 9 passed in 61.13s |
| `python -m pytest backend/tests/test_comic.py backend/tests/test_comic_candidates.py backend/tests/test_comic_prompts.py backend/tests/test_comic_layouts.py backend/tests/test_comic_export.py backend/tests/test_comic_hybrid_api.py --tb=short -q` | 247 passed and one SQLite database-lock failure in 1074.55s |
| `python -m pytest backend/tests/test_comic.py::test_an_export_keeps_a_run_started_while_it_rendered --tb=short -q` | Unchanged isolated rerun: 1 passed in 114.68s |
| `python -m pytest backend/tests/test_comic_runner.py::test_run_to_end_goes_from_the_situation_through_every_export[1] backend/tests/test_comic_runner.py::test_repeated_resume_keeps_validated_masks_and_never_repeats_reference_corrections backend/tests/test_comic_runner.py::test_partial_segmentation_resume_keeps_the_saved_init_choice --tb=short -q` | 3 passed in 448.11s |
| Installed Node: `node --test src/comic/doc.test.ts` in `frontend/` | 44 passed, zero failed or skipped |
| `npm run build`; `npm run lint` in `frontend/` | Passed; existing Vite size/config notices and six unrelated lint warnings |

Every Python command above ran through `C:/Users/dasdk/anaconda3/Scripts/conda.exe run
--no-capture-output -n ai-generation`. An earlier four-file geometry/hybrid/API/export run
passed 425 cases and exposed one lifecycle-fixture failure, repaired by the separator fixture
change. A broad seven-file follow-up entered the unrelated 16-page end-to-end case and was
stopped after more than 18 minutes; no passing result is claimed for that interrupted command.
The table gives the replacement focused checks and preserves the database-lock failure as a
limit, alongside its passing isolated rerun. No store locking, timeout or assertion was weakened.
The complete repository gate and final verification remain owned by the server and were not run.

`npm run gen:api` ran against the scratch backend on port 8765. Its generated schema had no
semantic change because episode pages are dictionary payloads in OpenAPI; the explicit
frontend panel type, defaults and conflict fields were updated in `doc.ts`.

The final test cleanup audit includes the shared fixture and its seven consuming files,
the geometry/hybrid/verifier files, and `frontend/src/comic/doc.test.ts`. Superseded gutter
authorization and incomplete scene/raster properties were folded into the marked, unclassified
and stale-source properties. The temporary pre-decision probes were removed in favor of those
committed cases. Existing current-behavior checks, including fragment protection and historical
recovery, remain. No stale skips or expected failures were found. Renewed visual acceptance
of the explicit-marking flow remains pending; this repair does not claim overall task completion.

## Review round 6 repair

F4's marking mismatch is now a hard export blocker, independently of generic attention and
cache reuse. Run to End resumes the retained hybrid checkpoints when only perimeter intent has
changed. The applied marking must be current before its crop can be accepted automatically.
The rule and separately counted consumers are in `boundary-local-contract.md`.

All commands below used `C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output
-n ai-generation` before `python`:

| Focused command | Result |
| --- | --- |
| Before repair: `python -m pytest backend/tests/test_comic_hybrid_api.py -k perimeter_reclassification --tb=short -q` | 2 failed, 59 deselected in 15.34s; preflight failed to block both accepted-state transitions |
| `python -m pytest backend/tests/test_comic_hybrid_api.py -k 'perimeter_reclassification or earlier_perimeter_marking' --tb=short -q` | 4 passed, 57 deselected in 98.58s |
| `python -m pytest backend/tests/test_comic_runner.py -k accepted_perimeter_changes --tb=short -q` | 2 passed, 51 deselected in 104.63s |
| `python -m pytest backend/tests/test_comic_export.py -k 'request_repeats or active_image_stales or attention_needs' --tb=short -q` | 3 passed, 9 deselected in 27.84s |

The final code's test cleanup audited `test_comic_hybrid_api.py`, `test_comic_runner.py` and
`test_comic_export.py`. The fresh-drawing source guard, accepted reclassification API property,
complete runner recovery and generic overridable-attention/cache checks protect distinct current
behavior. No tests, skips or expected failures were removed. The server's repository gate and
final verification remain pending; this focused repair does not repeat either.

Development browser evidence on code commit `468c53c373ff021ce1e3c664e86e63dc87f1a7ca`
is in `artifacts/comic-borders/f6-current-head-6d3knel8/`. The command was
`conda run --no-capture-output -n ai-generation python -I artifacts/comic-borders/f6-dev.py`.
The production editor and full runner used an isolated scratch store, synthetic reference and
engine images, fake local provider replies and synthetic detectors. No paid or external provider
call ran. TypeScript and the Vite build passed; the build identity matched the code commit.

The browser saved an initial raster marking and retried the stopped run to completion, then
changed the accepted artwork to scene and back to raster. Each change displayed the hard
perimeter blocker; checking the attention override left PNG export disabled, and a forced API
request returned 422. Clicking Run to End applied the new crop, accepted it and produced a ready
export. Both transitions kept composite artifact 7 and exactly one drawing plus one reference
correction overall. Scene output recovered every original perimeter pixel; raster output contained
only the fixture scene color. Each 1702 by 2400 PNG matched its canonical preview pixel for pixel.
The editor screenshots and downloaded exports were inspected. There were zero browser errors.
Both owned servers stopped, and neither port 8765 nor 5173 remained listening.

The first disposable attempt lost its local HTTP connection before drawing and supplies no
passing evidence. A second attempt recorded requests and process status and completed all checks;
no production code, assertions or time limits were changed to obtain that result. This is focused
development evidence, separate from the server's pending final verification and user acceptance.

## Review round 7 repair

F5 reproduced with the actual frozen schema-3 startup reader at
`e256ff53c4ac608784142d631ea5e1703c1e12e2`, and the frozen version-1 package importer at
`468fb953e0bfdb0f3114fbd4b2e19d76c3d6d2aa`. Both rejected the two perimeter fields as forbidden
page fields. Perimeter markings now use the existing stage-extension storage pattern; current
and retained pages keep their declared schema. Finished layered crops omit source-bound markings.
The complete property and separately counted producers/readers are in `boundary-local-contract.md`.

Every command below used `C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output
-n ai-generation` before `python`:

| Command | Result |
| --- | --- |
| Before repair: `python -m pytest backend/tests/test_comic_rollback.py -k 'base_startup_reads_current_episode and create-vector' --tb=short -q` | 1 failed, 19 deselected in 8.53s; the frozen startup reader rejected perimeter fields |
| Before repair: `python -m pytest backend/tests/test_comic_export.py -k 'frozen_v1_reader and raster' --tb=short -q` | 1 failed, 14 deselected in 11.50s; the frozen importer rejected perimeter fields |
| `python -m pytest backend/tests/test_comic_rollback.py backend/tests/test_comic_export.py -k 'base_startup_reads_current_episode or perimeter or frozen_v1_reader or generated_extension_survives or vector_storage_keeps or base_can_restore_removed or layered_package_round_trips' --tb=short -q` | 14 passed, 6 failed, 25 deselected in 212.25s; six new test comparisons needed correction as explained below |
| `python -m pytest backend/tests/test_comic_rollback.py backend/tests/test_comic_export.py -k 'inline_perimeter_storage and retained or frozen_v1_reader' --tb=short -q` | Corrected checks: 6 passed, 39 deselected in 72.18s |
| `python -m pytest backend/tests/test_comic_hybrid_api.py -k 'perimeter_reclassification or marked_scene_detail or earlier_perimeter_marking' --tb=short -q` | 8 passed, 53 deselected in 114.66s |

The failed comparisons were in new tests: retained storage JSON omits model defaults, so it must
be hydrated and validated before comparing complete page models; rendered fixture colors can
differ from ideal input colors by one byte. The latter check now compares exported PNG bytes
before and after package import exactly, including page order. An earlier run also exposed a
wrong import-response key in the new test; it now fetches the returned episode ID. No production
behavior, guard or tolerance was weakened to obtain a pass. All 20 selected storage/export cases
and eight perimeter API cases passed across the bounded runs on the final production code.

The final test cleanup audited `test_comic_rollback.py`, `test_comic_export.py` and
`test_comic_hybrid_api.py`. Creation, save, base edit, removed-page restoration, inline
normalization, extension reset/pruning and layered import protect distinct boundaries. Existing
generated-artwork cases still exercise the shared projection. No obsolete or duplicate tests,
stale skips or expected failures were removed. The complete server gate, final verification and
renewed user acceptance remain pending; this repair does not claim overall task completion.

Development browser evidence is in `artifacts/comic-borders/f7-current-head-lz56jdwv/`.
On code commit `930c49db573b4332c0c39372bc360cff738935e0`, the scratch production editor
saved source-bound markings, reopened them, blocked stale exports and completed both accepted
reclassification directions through Run to End. Both 1702 by 2400 exports matched their previews
pixel for pixel; the total remained one synthetic drawing and one synthetic reference correction.
TypeScript and the Vite build passed. All images, references and provider responses were owned
fixtures, with zero paid or external provider calls.

The same store and frontend build then exercised layered export, download, upload/import and
opening the imported episode on documentation-only commit `743faf60e3b18e59a5ac21c1ecaa04f21661c712`.
The imported crop dimensions and decoded pixels matched exactly, with unclassified perimeter
metadata and no source ID. Its loaded canvas was inspected. There were zero browser errors and
neither owned port, 8765 or 5173, remained listening afterward. The observation and browser JSON
files distinguish the two source identities; their production code is identical.

Commands used the conda prefix above with `python -I artifacts/comic-borders/f7-dev.py`,
then `python -I artifacts/comic-borders/f7-resume.py` and
`python -I artifacts/comic-borders/f7-open-dev.py`. The initial browser harness stopped after a
successful import because it treated an episode summary as a full document. Its next comparison
incorrectly required raw crop PNG bytes to match even though import records new PNG provenance.
The completed check compares every decoded pixel and dimension instead, and explicitly waits
for the imported canvas pixels before visual inspection. Rechecks reused the same scratch
artwork with generation pipelines disabled; they did not repeat drawing or correction. These
are development observations, separate from server-owned final verification and user acceptance.

## Server gate repair: runner expectations

The server's full run reported 1984 passed and six failures in 3458.99s. Five variants of the
frame-redraw regression still required preservation of the rectangular raster outline. The
current rectangular redraw path replaces the complete detected frame; the canonical vector
renderer supplies the requested border. That test now requires the full replacement box and
checks scene pixels at all four perimeter sides. Its five people-failure variants still check
redraw seeds, reference handling, prompts, working size, checkpoints and successful recovery.

The balloon regression's stopped run reported a collision at placement validation. Its drag
helper chose direction against the page's right edge, rather than the owning panel. The initial
balloon already used permitted horizontal overhang; moving it farther right broke placement,
while pulling it fully left into the frame overlapped a face (the saved placement record reported
`face: 0.0765`). The helper now moves vertically within the owning panel and asserts vertical
containment, leaving the valid horizontal position intact. The existing checks
still require the stale artwork to be discarded, a second artwork request, a complete run and no
artwork-failure attention. Failure diagnostics now show the placement record.

Every command used `C:/Users/dasdk/anaconda3/Scripts/conda.exe run --no-capture-output
-n ai-generation` before `python`:

| Focused command | Result |
| --- | --- |
| Before repair: `python -m pytest backend/tests/test_comic_runner.py -k 'failed_frame_redraws_once or a_balloon_moved_while' --tb=short -q` | 6 failed, 47 deselected in 169.13s; reproduced all reported failures |
| Same command after the redraw assertion update | 5 passed, 1 failed, 47 deselected in 176.56s; the remaining fixture move failed its new containment assertion |
| `python -m pytest backend/tests/test_comic_runner.py -k a_balloon_moved_while --tb=short -q` | Final vertical move: 1 passed, 52 deselected in 30.99s |

Two diagnostic balloon-only runs exposed the collision stop (1 failed in 55.20s) and the face
overlap after horizontal containment (1 failed in 62.21s). The final vertical move retains the
original recovery assertions, and all six reported cases pass across these bounded checks.
Only tests and this evidence changed; production behavior, generation limits and guards are
unchanged. No new browser run was needed for this test-only repair. The complete gate and debt
check remain server-owned and were not rerun here.

The final cleanup audited `backend/tests/test_comic_runner.py`: the obsolete raster-retention
assertion was replaced with the current four-edge replacement property. All five redraw variants
and the stale-artwork recovery case remain. No duplicate tests, obsolete routes, stale skips or
expected failures were found; no tests were removed.
