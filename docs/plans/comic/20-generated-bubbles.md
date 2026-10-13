# Phase 20 — Optional generated balloon artwork

Goal: offer generated-in-image balloon artwork while retaining editable Korean vector text and a reliable vector fallback.

Prerequisite: [Phase 19.5](19.5-speaker-staging.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Vector bubbles default; generated-in-image optional; Korean SVG lettering remains editable; shapes derive from emotion with no layout/shape LLM call.

## Verified facts (2026-09-27)

- [inpaint_anima.py](../../../backend/studio/pipelines/inpaint_anima.py) provides masked Anima edits; reuse its standard request validation and pipeline registration.
- OpenCV is already installed for threshold/contour/distance-transform operations. No evidence establishes a reliable general manga balloon detector on generated art; constrain detection to requested balloon regions.

## Scope

In: Optional blank-balloon inpainting, ROI interior detection, shape-aware text fit, manual interior correction and per-bubble fallback.

Out: Asking Anima to write Korean dialogue, a new learned detector, overwriting pre-balloon art, mandatory generated bubbles.

## Repository changes

```text
backend/studio/comic/bubbles.py      ROI masks/interior detection
backend/studio/recipes/comic.py      comic.balloon_art
backend/studio/comic/models.py      generated mode and source/interior IDs
frontend/src/comic/EpisodeEditor.tsx generated/vector selector and repair
backend/tests/test_comic_bubbles.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Separate balloon pixels from lettering

Vector mode remains default. Generated mode starts from the final active panel art and phase-19 placement boxes. Create conservative masks inside those boxes, padded within the panel and excluding protected faces/bodies. Prompt for an empty balloon in the emotion shape, with negative text/glyph terms, using the existing inpaint path at strength 0.55, batch 1. Never pass the whole panel to `inpaint.anima`: it samples and saves at `SourceRequest.size()`, whose sides are capped at 2048 (`anima_base.py` `MAX_SIDE`), and phase 21 panels reach 2400 on the long side. Instead cut a comic-owned crop around each ROI (the balloon box plus a 25% context margin, clamped to the panel), resized to a supported size of at most 1 MP with sides multiple of 16, and inpaint that crop with its matching mask. Resize the result back to the crop's native pixel size and composite it into the full-resolution panel inside the feathered mask only; pixels outside the mask stay byte-identical. The composite is a new comic-owned Artifact at the panel's own dimensions, so the chosen upscale and every placement coordinate survive. Snapshot crop rectangle, scale, mask, source, seed and resolved mono-aware prompt. Do not feed dialogue to Anima. User text is overlaid later as SVG.

### 2. Detect only the intended interior

Within each planned ROI, find light low-saturation connected regions bounded by a darker outline; reject regions touching the ROI edge, covering less than 30% of the target box or colliding with protected masks. Use distance transform and the largest interior rectangle for phase-3 font fitting. Store contour/interior coordinates and confidence derived from these explicit checks. Treat candidates as geometry, not semantic proof of a speech balloon.

### 3. Make failure recoverable

If detection or minimum-size fitting fails, offer Draw interior, Retry or Use vector. Default automatic behaviour restores the source ROI and composites the normal vector bubble, recording the fallback; never place unreadable text into guessed art. Manual interior polygons are validated for self-intersection and fit. Preserve pre-balloon art and per-bubble masks so changing mode restores clean pixels rather than stacking balloons.

### 4. Resolve stage ordering

Phase 19 can compute provisional positions first. In generated mode phase 20 paints balloon art and determines interiors, then reruns lettering fit only; it must not move a generated balloon without regenerating its ROI. Future phase-21 upscale occurs before this sequence. Text edits that still fit the stored interior only re-letter; box/shape edits invalidate the affected balloon-art step. Keep a per-bubble mode override.

## Request, response and stored shapes

```text
Bubble {mode:"vector"|"generated", ...,
  generated:{source_id,mask_id,art_id,roi,crop:{rect,scale,crop_id,inpaint_id},
    interior_polygon,seed,
    detection:"accepted"|"manual"|"fallback_vector",reason?}}
POST /comics/{id}/runs {expected_revision,request_id,stage:"balloon_art",bubble_ids:[...]}
```

Generated art and text are separate layers in the page document; phase 22 owns layered export.

## Checks

### Automated

Synthetic outlined balloons, blank regions, open contours, dark fills and protected faces test rejection/fallback. Verify text never enters the inpaint prompt, mode switching restores source pixels and repeated runs do not accumulate old balloons. With a synthetic 1702×2400 upscaled panel and a stub inpaint, assert the inpaint request is at most 1 MP with sides ≤ 2048, the composite keeps 1702×2400, and pixels outside the feathered mask are unchanged. Test a line edit inside/outside existing capacity.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Choose Generated on a scratch bubble, run the job and inspect empty artwork plus editable Korean text. Change the line without regenerating art, manually mark an interior, then test an intentional failed ROI and choose vector fallback. Switch back to Vector and confirm no ghost balloon remains. Export both modes.

## Exit criteria

Generated balloon artwork is a real optional path with editable text, bounded detection and clean fallback. Vector default remains reliable.

## Risks

Anima can still draw pseudo-text or alter adjacent pixels. Inspect each generated ROI, confine masks, and permit restoring the original; no success-rate promise is made before this phase’s live measurements.

## Outcome (2026-10-12)

Implemented with Vector as the default, including documents whose bubbles omit `mode`. Each Generated bubble owns an independent full-resolution artwork layer and its feathered mask, with its clean source retained. The page draws active artwork before editable SVG text. A failed detection or minimum-size fit omits that artwork layer and uses ordinary Vector lettering over the clean source. Retries start from the same clean source and receive a new saved seed.

The stored `roi` and `crop.rect` are native panel pixel bounds `(x0, y0, x1, y1)`. `crop.scale` stores both resize factors. `interior_polygon` uses page fractions; `interior` uses page pixels. The generated block also records the full artifact `size`, actual protected rectangles, resolved prompt, input hash, confidence, inpaint seconds and PyTorch allocation peak. Mask, crop, inpaint and composite artifacts all belong to the comic job. Intermediate balloon images are not tagged. Geometry, source, emotion, monochrome or manual protection edits invalidate the affected artwork. Detector cache writes and fitting line/font edits do not. Place balloons locks existing generated artwork and only re-letters it.

Detection checks light, low-saturation components inside the ROI, closure by a darker boundary, the 30% area floor and ROI edges. The filled contour must lie inside the edited mask and avoid protected regions, including protected holes inside a connected component. The existing distance transform and interior rectangle feed the existing font fit. These checks establish geometry, not semantic recognition of a speech balloon.

Manual correction uses `POST /comics/{id}/bubbles/{bubble_id}/interior` with `expected_revision` and a polygon in page fractions. The inspector shows the raw artwork during repair, accepts clicked corners or keyboard coordinates, and offers Retry, Use vector and cancellation. Polygons must be simple, remain inside the ROI, avoid protected regions and fit the line at the minimum font size. PNG export remains the existing format; its download action now fetches a blob so the editor remains open.

### Scratch app measurements

Backend on 8765 and Vite on 5173, using `artifacts/phase20/data`, an empty scratch env file, model-directory links excluding LoRAs, and `STUDIO_COMPILE=0`. No user gallery, prompts, records or ComfyUI were used. The source is an agent-authored 768 × 1088 park illustration. One scratch episode contains a Korean line, with colour matching, face detail and the unifying pass disabled to isolate balloon art. GPU work ran serially on the RTX 3080 10 GB.

| ROI attempt | Working crop | Inpaint seconds | PyTorch peak MiB | Whole-card peak MiB, sampled each second | Automatic detection |
| --- | --- | --- | --- | --- | --- |
| Initial oval, cold load | 400 × 352 | 68.31 | 8641 | 9757 | `fallback_vector`: interior below 30% of the target |
| Larger oval prompt, cold load | 400 × 352 | 40.84 | 8641 | 9762 | `fallback_vector`: no darker enclosing outline |
| Intentional 2% × 2% ROI, warm model | 256 × 256 | 29.80 | 8672 | 9787 | `fallback_vector`: no usable closed interior |
| Final code, normal ROI, cold load | 400 × 352 | 51.22 | 8641 | 9806 | `fallback_vector`: blank result |

Automatic counts: 0 accepted and 4 fallbacks out of 4 attempts. One outline-less result was manually corrected and lettered successfully. Observed pseudo-text: 0 of 4 raw inpaint results. Every composite retained 768 × 1088 dimensions and changed zero pixels outside its feathered mask. Whole-card peaks include the desktop; the highest left 434 MiB free. Real crops near the 1 MP ceiling were not benchmarked. The 1702 × 2400 panel check uses a synthetic panel and stub inpaint, as scoped; per-panel upscale and new export formats remain phases 21 and 22.

### Browser verification and case grids

Driven in the scratch editor through the Chrome connection, including raw CDP mouse events for the manual polygon. Selected Generated, pressed Generate artwork and Retry, inspected raw empty artwork and fallback states, drew four interior corners and saved them, then exported the manually corrected Generated page. Edited the Korean line and saved/exported again: artwork #11 and inpaint #10 stayed unchanged, with no new generation. Saved an intentionally undersized ROI, ran it and observed automatic Vector fallback, then chose Use vector and exported. The final Vector PNG is 1702 × 2400; the former generated interior contains the original sky pixels, with no ghost balloon. The inspector’s mode field measured 305 × 32 px and its export button 116 × 28 px, using the existing design tokens.

Each grid includes the clean source, magenta mask overlay, generated result and its actual prompt; the lettering cases also show the exported page. The crop views make inspection of pseudo-text possible at working resolution.

![Initial generated ROI and automatic fallback](assets/phase20/first-fallback.png)

![Retried empty artwork and automatic fallback](assets/phase20/retry-fallback.png)

![Manually corrected Generated artwork with editable Korean lettering](assets/phase20/manual-generated.png)

![Line edit reusing the generated artwork](assets/phase20/relettered-generated.png)

![Intentional failed ROI and Vector fallback](assets/phase20/failed-roi.png)

![Vector mode with clean source restored](assets/phase20/vector-restored.png)

![Final code retry with an empty ROI and automatic fallback](assets/phase20/final-fallback.png)

### Verification and test cleanup

Repository gate: `python -m pytest` in the `ai-generation` Conda runtime — 768 passed in 779.37 seconds.

The focused generated/placement module passes 45 cases. It covers outlined, blank, open, coloured-open, dark and protected interiors; protected holes and unedited areas; prompt isolation; capacity edits; independent bubble invalidation; fixed placement; retries and moved ROIs; clean Vector restoration; stale results; manual validation; and the 1702 × 2400 crop/composite contract. The legacy-export fixture excludes the new generated metadata to keep representing the actual historical format. The test cleanup audit retained current placement, lettering, export, post-stage, queue and frontend reconciliation regressions; no obsolete or duplicate tests were removed. Frontend build, lint and all 58 tests pass, with the existing lint/build warnings unchanged.

Cleanup follow-up (2026-10-13). Audited all comic regression modules, `backend/tests/test_api.py`, `backend/tests/test_screens.py`, `backend/tests/test_image_editing.py`, `backend/tests/test_control_detailer.py` and `frontend/src/comic/doc.test.ts`. Current Generated, Vector, legacy document, export, queue and inpaint regressions remain. The direct placement check with an unlocked Generated bubble and the API placement check are both retained: the API can restore the lock before placement, so it does not supersede the direct check.

Removed the obsolete `no layout library imported` skip guards from `test_every_panel_count_fits_the_budget_with_its_frame_positions` and `test_the_shipped_library_is_nonempty_and_matches_its_manifest`. Both tests remain and now assert that the bundled layout library exists; missing shipped geometry must fail these checks. No test cases were deleted.

Re-ran the repository gate in the `ai-generation` Conda runtime: `python -m pytest` passed all 768 tests in 415.64 seconds, followed by `"C:\Users\dasdk\anaconda3\python.exe" "C:\Users\dasdk\PycharmProjects\wiki-agent\tool\debt.py" check` passing with exit 0. The two repaired checks also passed independently. Frontend build, lint and all 58 tests passed again, with the existing warnings. The scratch CDP and RTX 3080 evidence above remains the live acceptance evidence; this cleanup changed only test guards, so those GPU runs were not repeated.

Gate runtime correction (2026-10-13). The connected gate previously inherited the wiki server's Anaconda base Python 3.13, which had neither `studio` installed nor several backend dependencies. The earlier successful checks manually selected the project environment and therefore did not verify that launcher. The committed `.wiki/adapter.toml` now selects the existing `ai-generation` environment explicitly:

```text
"%USERPROFILE%\anaconda3\Scripts\conda.exe" run --no-capture-output -n ai-generation python -m pytest
```

The full pytest suite and the server's appended debt check remain required. `pytest.ini` also adds `backend` to `pythonpath`, so pytest imports this checkout's source. Starting from the server's base interpreter and PATH setup, the configured gate collected all 768 tests, preserved pytest's failure exit 4 for a deliberately missing test path, and passed both server-subprocess checks. The full server-equivalent command then passed all 768 tests in 423.18 seconds and the debt check with exit 0, without manual activation or a project PATH override.

The cleanup audit retained all current tests and the valid platform, GPU and optional-checkpoint skips. This configuration repair removed no tests or skip guards. Frontend and live GPU checks were not repeated because their code is unchanged; the previously recorded evidence remains applicable.

### Review round 1 repairs (2026-10-13)

Reproduced F1–F4 before changing production code. Both accepted and manual interiors stayed
`fallback_vector` after shortening an overflowing line. A polygon wholly outside a shaped
panel's frame, but inside its ROI, returned HTTP 200. Cancellation while the last composite
was already saved ended the job as `done`. Cancellation during the model step returned
`cancelling: false` while the run was still running.

The generated block now retains `interior_detection` separately from the current fit outcome.
Every sync re-fits a retained polygon and restores its accepted/manual status when the text
fits, without changing artwork or inpaint IDs. Older documents recover from their retained
contour and confidence: manual correction recorded confidence 1; enclosed automatic regions
are strictly below 1 because they cannot touch the ROI edge. Empty detection failures remain
Vector fallbacks. Manual correction rasterizes the whole polygon and checks both the native
panel frame and the saved artwork mask, including holes. Missing and mismatched masks fail
validation. Cancellation is checked before adoption, in both store callbacks, and after the
completion callback. The API reads `cancel_requested` only while running; the editor displays
Cancelling and disables repeat cancellation.

The separately counted related locations are:

| Finding | Other places checked | Result |
| --- | --- | --- |
| F1 | Four callers of `sync_balloon_art`: save, preview, artwork adoption and placement; four consumers: placement locks, lettering, SVG art layers and generated-art view | One shared fit-state implementation fixes the callers; consumers continue to use its current detection status |
| F2 | One other interior acceptance path, `detect_interior`; two clipping paths, `balloon_mask` and `page_svg` | Automatic acceptance already checks the filled contour against the saved mask; artwork clipping already removes pixels outside the panel |
| F3 | Six other completion callbacks: `complete`, `complete_script`, `finish_layout`, `finish_colour`, `finish_unify`, `finish_bubbles` | Placement has the same explicit cancellation guard and final check. The other five lack a direct `cancel_requested` guard; their earlier checks and partial-result policies are separate audit targets, unchanged by this balloon-art repair |
| F4 | Six other run-response projections in `service.py`: colour, unify, placement, layout, script and render | All use running status plus `cancel_requested`; no duplicate wrong-key reader remains |

The new regressions cover both interior origins and old documents, shape invalidation,
clipped manual repair, mask holes/missing files/wrong sizes, cancellation after saved
composite and at each store boundary, and pending/terminal cancellation responses. The
store-boundary tests preserve results adopted before cancellation while preventing later
adoption and completion. The final test cleanup audit retained the current generated,
placement, lettering, legacy-document, export, post-stage, API queue and frontend
reconciliation tests. No obsolete cases, superseded duplicates, skips or xfails were removed.

Live verification used a fresh `artifacts/phase20-review1/data` scratch store, a synthetic
1702 × 2400 source, empty detectors and a deterministic stub inpaint through the real app
queue and comic recipes. No model weights or user data were used. In Chrome, selected
Generated and Generate artwork, overflowed and shortened the Korean line, manually saved
an interior and repeated the overflow/recovery. Both recovered with artwork #7 and only
one inpaint request. Drew an outside-frame polygon in the shaped-panel episode: rejected;
changed it to an inside-frame polygon: accepted as manual. Pressed Retry and Cancel artwork
while the model was held: Cancelling appeared with the cancel button disabled, then the
run became cancelled. Held detection after all five job artifacts were saved and cancelled
again: the job/run ended cancelled with zero results installed and artwork #7 unchanged.
All inspected composites changed zero pixels outside the feathered mask; the synthetic
empty ovals contain no pseudo-text. These checks verify recovery and cancellation, not
new RTX 3080 performance measurements; the original GPU measurements above still apply.

![Recovery using the retained generated artwork](assets/phase20-review1/recovery.png)

![Shaped-panel manual interior rejection](assets/phase20-review1/frame-validation.png)

![Pending cancellation acknowledged in the editor](assets/phase20-review1/pending-cancellation.png)

![Cancellation after the final composite preserves prior artwork](assets/phase20-review1/final-composite-cancellation.png)

After the final code and cleanup audit, the configured Conda repository gate passed all
777 tests in 452.31 seconds, including all 54 placement/generated-balloon cases. The
server's debt check returned exit 0. Frontend build and lint passed with the existing
warnings; all 58 frontend tests passed. Clicked Export PNG after recovery and again after
Use vector plus Save: both scratch exports are 1702 × 2400. Browser verification tabs were
closed and both server shells exited; their child-process cleanup is corrected below.

### Review round 2: rollback-compatible episode storage (2026-10-13)

Reproduced F5 before changing production code with the actual PR-base backend at
`e256ff53c4ac608784142d631ea5e1703c1e12e2`. Creating a Vector episode, saving a Vector
episode and saving Generated artwork each made that backend abort during startup recovery:
its strict page model rejected `generated`, and rejected Generated mode as well.

The persisted `pages_json` now remains a valid version 3 Vector document. The full Generated
mode and artwork block live in `stage_state_json.balloon_art`, a version 1 extension indexed
by stable bubble ID. The current reader hydrates the page document before validation, editing,
rendering and export; the base reader sees Vector pages and preserves the extension as unknown
stage metadata. Page projection and extension updates share the existing optimistic SQLite
write, so a rejected stale save cannot change either. Vector mode retains reusable artwork.
Removed-page snapshots also use the projection, and their extension entries remain available
when the base restores a page. Entries absent from both current and retained pages are pruned.
Starting the repaired head normalizes already-written inline branch documents once, retaining
their artwork; those older stores must pass through that startup before rolling back.

Separately counted related locations: 15 existing full-page serialization flows, including
create/save and 13 other flows (`complete`, `reconcile`, `keep`, `set_image`, `balloon_painted`,
`manual_interior`, `start_bubbles`, `finish_bubbles`, `set_mirror`, `_accept_split`,
`_accept_panels`, `restore_pages`, `_upgrade`), plus one retained-page snapshot producer in
`_accept_split`. The two direct page-update bypasses, render completion and placement completion,
now use `_write`. All durable page serialization goes through the same projection boundary;
the API still returns the complete current page model. Startup normalization adds one new
write path through that boundary.

Seven frozen-reader regressions cover actual base startup after create/save/Generated writes,
base save followed by actual current startup, one-time normalization of inline documents,
Vector/Generated reuse and stale-save atomicity, pruning and base restoration of retained
Generated pages. The focused rollback and script checks passed 34 tests. Test cleanup retained
the current phase 1/2 migrations, edit/revision, render recovery, placement, lettering, export,
post-stage and page-split restoration regressions. The create and save rollback cases exercise
different storage entry points, while the retained-page case exercises a separate producer;
none supersedes another. No tests, skips or xfails were removed.

Chrome verification used fresh agent-authored data in `artifacts/phase20-review2/data`, the
same synthetic 1702 × 2400 source and stub inpaint. Created a one-page Vector episode and
saved Korean dialogue through the editor. On a synthetic panel, selected Generated, saved
and generated artwork #7 / inpaint #6. Stopped that backend and started the actual base backend
against the same scratch database: startup completed, the episode opened as Vector, and the
editor saved a changed Korean line. Returned to the repaired head: startup completed and
Generated mode/artwork were restored. Shortened the line and saved: accepted again, with
the same artifact IDs and no regeneration. The Generated PNG exports before and after the
rollback are byte-identical, both 1702 × 2400. Pixels outside the feathered mask are unchanged,
and the inspected synthetic empty oval contains no pseudo-text. This measures storage and
application compatibility; the earlier RTX 3080 model measurements remain unchanged.

The prior shell exits left Windows server child processes running. This verification stopped
the owned backends by verified PID and command line when switching versions; cleanup also
stops the owned frontend process directly.

![Head to base to head rollback preserving Generated artwork](assets/phase20-review2/rollback.png)

After the final code and test cleanup pass, the configured repository gate passed all 784
tests in 551.38 seconds, including all seven frozen-reader rollback cases. The server's
debt check passed with exit 0. Frontend code is unchanged, so its earlier build/lint and
58 passing tests were not repeated; the running browser check above verifies the storage
change through the editor. Verified cleanup left no listeners on ports 8765 or 5173.

### Review round 3: validate restored artwork before exposing pages (2026-10-13)

Reproduced F6 before changing production code by running the actual pinned base backend
against five scratch episodes with accepted artwork. Its saves changed the box, crop,
frame, emotion or source image. All five first current-version reads incorrectly exposed
the old accepted artwork: the new parameterized rollback regression failed five cases
in 53.72 seconds. Shorter dialogue alone preserves the artwork hash and did not exercise
this defect in the prior round's regression.

The shared `pages` reader now synchronizes hydrated artwork against the current inputs
and the actual displayed source, including mirror and post-stage selection, before
returning the page model. A hash mismatch clears the generated block while retaining
Generated mode, so the inspector offers generation and the preview/export use Vector.
Valid interiors are re-lettered for the current text, retaining capacity recovery and
the existing artwork. Reads do not write. Startup persists any changed extension through
the atomic page-projection boundary once before reconciliation; a second recovery leaves
the revision unchanged. Existing artifacts and retained-page history remain available.

Separately counted related paths with an AST scan of production Python: 38 calls to the
canonical page reader, including `view` and 37 other calls; two other raw hydration uses
in retained-snapshot projection and removed-page restoration; four other synchronization
boundaries in save, showing, balloon adoption and placement. The retained snapshots are
historical inputs, not public current pages; their restored pages pass through the same
canonical reader. Existing synchronization boundaries remain necessary for edited drafts
and rendering context. No separate public reader bypass was found.

All 14 frozen-reader cases passed in 421.32 seconds. The five invalidation cases check
the first GET, matching Vector preview, refusal of stale manual-interior repair, read-only
revision behavior, actual current startup, persisted invalidation and idempotent recovery.
Two additional cases preserve temporary capacity failure/recovery without regeneration
and validate against a displayed mirrored source rather than the panel's underlying image.
The focused rollback and balloon run also passed 66 tests before those two cases were added.

After the final code, test cleanup audited the rollback, generated/placement, episode,
script/restoration, staging, post-stage, lettering and API queue regressions, plus the
other comic suites for layout/choice, candidate recovery, continuity, colour, pose and
prompt consumers of the shared reader. Current
save and first-read cases guard different boundaries; create/save/retained-page rollback
cases still guard distinct storage producers. No obsolete routes/formats, superseded
duplicates, invalid skips or xfails were found, and no tests were removed.

Chrome verification used a fresh agent-authored scratch database at
`artifacts/phase20-review3/data`, synthetic 1702 × 2400 panels and the real queue/recipes
with stub inpaint. Generated accepted artwork #7 and #12 in the editor, then ran the
actual base backend against that database. Saved a box X change from 20% to 22% through
the editor. Chrome's extension blocked the source file upload because file access is
disabled; imported the authored replacement through the same scratch API endpoint and
reloaded the editor to verify it. Both base documents saved as Vector at revision 8.

Returned to the current backend: startup completed and each document advanced once to
revision 9. Before any current-version save, both inspectors showed Generated with
Generate artwork enabled, Draw interior disabled and no old accepted/retry state. Both
previews exactly matched explicit Vector previews, and both editor PNG exports were
1702 × 2400. The inspected original empty ovals contained no pseudo-text and changed
zero pixels outside their masks. This verifies rollback state consistency with synthetic
inpaint; the original RTX 3080 measurements remain unchanged. Closed the verification
tab and stopped owned servers by verified PID/command line; ports 8765 and 5173 had no
listeners afterward. Frontend code is unchanged, so its earlier build/lint and 58 passing
tests were not repeated.

![Box edit under base invalidates artwork on the first current read](assets/phase20-review3/box.png)

![Source replacement under base invalidates artwork on the first current read](assets/phase20-review3/source.png)

After the final code and test cleanup pass, the configured Conda repository gate passed
all 791 tests in 885.56 seconds, including the 14 rollback regressions. No test was skipped
or expected to fail.

### Review round 4: draft repair follows validated preview artwork (2026-10-13)

Reproduced F7 in a fresh scratch editor before production edits. Generated an accepted
balloon, moved it with the canvas arrow key and opened Draw interior without saving.
The preview drew Vector while the inspector still said accepted and offered Retry and
manual repair. Save interior saved the geometry, then failed with
`generate current balloon artwork before drawing its interior`. An added pre-save
assertion in the existing two-balloon regression also failed because the preview exposed
no validated artwork metadata.

The preview now returns `balloon_art`, the synchronized generated blocks from the same
drawn page used for its SVG. The inspector receives only that validated projection for
the current preview key. Raw draft artwork remains a cache for undo and text edits;
it cannot authorize status, Retry or manual repair. Pending, failed, missing and older
Vector-only preview responses expose no repairable artwork. The drawing form is bound
to the validated artifact ID and artwork hash, so an obsolete form and its submit action
are unavailable. Generation remains available to create current artwork even if preview
validation fails; its existing save and server validation still decide whether it runs.

The request boundary remains this mounted episode's ID and existing local API connection;
no account, authentication or persistent storage flow was added. The preview key includes
the episode, complete draft page/pages/scenes/settings and server sheet/image/post-stage
context. Existing abort cleanup rejects retired requests, and the key check prevents a
late result from authorizing another draft even before cleanup runs. Preview state is
display-only; saving artwork remains the server's separate optimistic write boundary.

Separately counted related inputs and entrances: three other canvas emitters besides
pointer drag (keyboard movement, transform/rotation and tail movement); ten other draft
input families besides movement (size, rotation, tail, owner, emotion, panel frame, crop,
protected regions, effective colour mode and displayed-source choices); six history/server
landing boundaries (absorb, save, import, undo/redo, Keep mine and reapply stash), using
seven calls to `rebase`, `land` or `withOwned`. Inspector edits, layout changes and server
landings all reach the same preview projection, without copying the backend artwork hash
algorithm into the client. The canvas already renders that authoritative preview; no
other public generated-art control surface was found.

The existing two-balloon test now checks pre-save invalidation and preservation of the
other balloon, then its original save and pixel assertions. One additional backend case
checks nine other draft mutations, capacity overflow/recovery and unchanged persisted
pages/revision/request count. The focused checks passed two tests in 25.79 seconds.
One frontend case checks matching, stale, pending, failed, absent and old Vector-only
metadata, server fallback status, undo reuse and preservation of the private cache.
After final code, build and lint passed with their existing warnings; all 59 frontend
tests passed with no skips or todos.

Test cleanup audited the changed frontend document tests, their current reconciliation,
history, geometry and preview-status cases, the other frontend test files and the comic/API
backend suites that exercise preview, storage, lettering, placement, post-stage and render
recovery. Shared generated fixtures were folded into one helper. Save, first-read and draft
preview regressions guard distinct boundaries. No current behavior or regression case was
removed, no obsolete format or route was found, and no skip/xfail reason needed changing.

Chrome/CDP verification used agent-authored data in `artifacts/phase20-review4/data`,
synthetic 1702 × 2400 art, empty detectors and stub inpaint through the real queue/recipes.
Generated accepted artwork #12 and #17. Pointer-dragged and canvas-resized the first balloon,
changed its width and rotation in the inspector, and moved its line to the other panel.
Before saving, each showed Generate artwork with Draw interior disabled and Vector preview;
the untouched balloon remained accepted with repair available. Undo restored valid artwork.
Held a preview during an open manual repair: moving the balloon immediately hid the form
and blocked repair. Undid the move before releasing the old response: it did not replace
the restored accepted state. Forced a preview failure: repair remained unavailable while
fresh generation stayed available. Browser control later timed out; resumed in a fresh
scratch tab and verified the saved episode still at revision 16. Valid manual repair then
succeeded at revision 17 and its editor PNG export was 1702 × 2400, with unchanged artwork
IDs and two inpaint requests throughout the repaired draft checks.

Both inspected empty artwork composites changed zero pixels outside their masks and
contained no pseudo-text. These are synthetic verification results; the earlier RTX 3080
measurements remain unchanged. Closed the active verification tab and stopped both owned
servers by verified PID/command line; neither port 8765 nor 5173 had a listener afterward.
The retired tab lost its debugger attachment and could not be closed through the browser
API; it remains subject to the browser tool's ephemeral-tab cleanup.

The first full gate passed 791 cases and hit a 60-second frozen-base startup timeout in
the emotion rollback case. After stopping scratch servers, the same case passed in 31.50
seconds with its original deadline. The regression and all assertions were retained;
the complete gate was rerun.

![Draft geometry invalidates repair before saving](assets/phase20-review4/draft-controls.png)

![Pending and failed previews cannot authorize repair](assets/phase20-review4/preview-validation.png)

![Cached companion artwork and valid manual correction](assets/phase20-review4/valid-artwork.png)

After final code and test cleanup, the complete Conda gate rerun passed all 792 tests in
918.44 seconds, including all 14 frozen-reader regressions and all 55 placement/generated
balloon cases. The original startup timeout and every regression assertion remain unchanged.
