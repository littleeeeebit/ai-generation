# Phase 2 — Page editing and durable stage state

Goal: edit multi-panel pages safely, rerun only affected work, and resume an interrupted episode without losing manual changes.

Prerequisite: [Phase 1](1-manual-episode.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Editable JSON and react-konva canvas; stage review gates; per-stage reruns; persistent episode state; borderless/bleed support is completed in phase 10.

## Verified facts (2026-09-27)

- [queue.py](../../../backend/studio/jobs/queue.py) serializes GPU execution and saves step Artifacts before final recipe completion; episode state must reconcile those outputs.
- [Page editor choice](0-overview.md) requires persistent document edits, not a generated image editor. No browser or GPU behaviour is claimed as measured in this phase plan.

## Scope

In: Multi-panel manual documents, selection/transform/crop, undo/redo, revision conflicts, stage acceptance, dependency invalidation and restart reconciliation.

Out: Automatic script/layout/render sequencing until phase 23; polygon edge editing until phase 10.

## Repository changes

```text
backend/studio/comic/models.py       typed stage and dependency fields
backend/studio/comic/service.py      accept, invalidate, reconcile
backend/studio/api/comic.py          run/accept/cancel endpoints
frontend/src/comic/PageCanvas.tsx    selection and transforms
frontend/src/comic/EpisodeEditor.tsx inspector, gates, history
frontend/src/Comics.tsx              editor integration
backend/tests/test_comic.py          conflict/recovery checks
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Expand the manual page document

Permit 1–8 panels per page with normalized rectangles, order and stable IDs. Add/move/delete pages within 1–16. Start with equal rows and right-to-left cells; retain explicit reading order rather than sorting by x each render. Add panel crop focal point, fit mode, bubble box/tail and SFX transforms. Clamp transforms to the trim rectangle in this phase.

### 2. Implement durable stage transitions

Record input hashes over only stage dependencies, including schema/model versions. Before each child step, persist its target panel/candidate, pipeline, concrete request hash, seed and input parent IDs; afterward record its output IDs. Recovery matches saved Artifacts under the outer job against this planned-step manifest, including derived-output parent relationships. An ambiguous match stays interrupted for explicit repair instead of guessing or regenerating automatically. State changes and revision increments share a transaction. Stage acceptance locks an output revision, not the entire document. An edit marks dependent outputs stale but keeps them visible with a badge until replaced. A failed job never makes a stage accepted.

### 3. Guard concurrent edits and recovery

On 409 show a reload/compare choice and retain the unsaved local draft. Completion checks its input hash; unrelated text edits must not discard a valid panel render. Reconcile attempts against persisted job status and saved output IDs at startup and when opening an episode. Never resubmit an uncertain external call automatically. If a job died after saving an Artifact, attach the recorded complete step once; incomplete steps remain retryable.

### 4. Make editing useful

Konva handles pan/zoom, selection and drag/resize. Keep a bounded 50-command local undo history; saved document state is authoritative on reload. Group one drag into one command. Add keyboard inspector controls for every transform, candidate/source display and stage Accept/Rerun/Cancel actions. Stage buttons only expose implemented capabilities.

## Request, response and stored shapes

```text
Page {id, index, side:left|right, panels:[Panel], bubbles:[], sfx:[]}
Panel {id, order, polygon:[[x,y],...], crop:{mode:cover, focal:[x,y]}, ...}
StageRun {id, stage, targets, input_hash, job_id?, status, outputs, error?}
POST /comics/{id}/stages/{stage}/accept
  {expected_revision, run_id, input_hash}
```

All coordinates are finite; reject degenerate polygons, duplicate IDs and references to missing panels. `GET /comics/{id}` returns reconciled state and attention messages. Cancellation is idempotent.

## Checks

### Automated

Use fake pipelines to reproduce edit-during-render, unrelated edit, cancel after first saved output, process restart, duplicated completion and stale accept. Assert unaffected panel IDs and image IDs remain stable. Test one drag undo and validation of NaN/duplicate IDs.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Open the scratch episode, add two panels, render them, drag a bubble, change only its text and confirm no image job runs. Change one panel crop and inspect the stale badges. Start a render, edit its prompt while queued, then verify the late result does not replace the edit. Restart the scratch backend after a saved step and open the episode to reconcile. Use keyboard controls for selection and sizing.

## Exit criteria

Manual multi-panel editing, acceptance and reruns work without silent overwrites. Restart/cancel preserve completed work, and stale results are visible without becoming current.

## Risks

Overly broad hashes waste renders; overly narrow hashes reuse incorrect art. Keep a tested dependency table in the service rather than a generic workflow graph framework. Local undo is intentionally not a persistent editing audit log.

## Outcome (2026-09-27)

### As built

| Item | What it is |
| --- | --- |
| Schema | `schema_version` 2. A panel has `order` (a permutation of 0..n-1 per page), `polygon` (four corners clockwise from the top left, a rectangle until phase 10, each side at least `MIN_SIDE` 0.02) and `crop` (`cover`/`contain`, focal point). A bubble has an optional `tail` tip. Up to 8 panels and 3 lines per panel on a page. Phase 1 episodes are upgraded at startup (`box` becomes `polygon`; runs rebuilt from the job request) |
| Input hash | `service.input_hash`: `HASH_VERSION`, pipeline, model (`ANIMA`), prompt, the size t2i generates at, and the settings. Crop, lettering, position and other panels are left out: a move that keeps the generated size keeps the image valid, and a crop only recomposes the page |
| Stage state | `stages.runs[run_id]` with a step manifest (target, pipeline, request hash, seed, parents, outputs); `stages.panels[pid]` holds the current `run_id` and the `accepted` run. A completion only lands on a `running` run, so a duplicated completion changes nothing; a result for a run that is no longer current, or whose hash no longer matches, is kept as a late result and never replaces the panel's image |
| Recovery | `recover` at startup and `reconcile` on GET. The job's saved artifacts are matched against the manifest by pipeline, seed and parent: one match is attached once with an attention note; none takes the job's status and error (a killed job reads `failed · interrupted`); more than one is left failed with an attention note, for the user to repair |
| Accept / cancel | `POST /comics/{id}/stages/render/accept {expected_revision, run_id, input_hash}` refuses a missing, superseded, stale, unfinished or out-of-date run (409 or 422) and is idempotent for an accepted run. `POST /comics/{id}/runs/{run_id}/cancel` is idempotent; on a running job it stores `cancel_requested` on the run, so every view reads `cancelling: true` until the job stops at its next step |
| Stage view | Per panel: `status` as the saved panel reads it, `run_status` (the run's own), the run's `input_hash`, `image_hash` (the hash of the render that made the panel's image; none for an import) and `image_stale`. A failed or cancelled rerun thus still says the image on the panel no longer fits it |
| Draft state | `POST /comics/{id}/preview` returns `{svg, input_hashes}`: the backend's hash of every draft panel. `doc.panelState` reads the stage against it, so an unsaved prompt or frame edit shows stale at once and undoing it shows the panel current again; the hash is never recomputed in the frontend |
| Crop | `render.placement`: where the image overflows the frame (cover) the focal point is centred as far as the frame stays covered; where it has room to spare (contain) the focal point divides the spare room, as CSS `object-position`. Focus 0 shows the start of the image and 1 its end in both modes |
| Frontend | `EpisodeEditor.tsx`: draft, base and history; 50-step undo whose snapshots keep server-owned images (`withOwned`); a 409 shows the field differences with Keep mine / Load theirs, and Load theirs keeps the draft to restore. `PageCanvas.tsx`: Konva stage in page pixels, zoom 100–400 % at the pointer, pan when zoomed, drag and resize committed once per gesture, SFX rotate, a tail handle, per-panel stage badges (`failed · stale`, `cancelled · stale` and `cancelling` included), and arrow keys (Shift ×10) for the selection |
| Exports | Each export records the `page_hash` it was drawn from; the list marks it stale once the page changes |

### Measured in the app

Scratch data dir under the session scratchpad (model folders as junctions, empty `loras`, own
env file), backend on 8766; prompts written by the agent.

| Item | Value |
| --- | --- |
| Panel render, 1216 × 864, 30 steps | 157 s cold (load and first compile at this shape), then about 35–40 s warm |
| Peak VRAM, whole card, during renders | 8955 MiB of 10240 |
| Cancel during a cold model load | Lands at the first denoising step (20–60 s after the click); the panel reads cancelling at once, after a page reload too, then Cancelled with its image kept |

Flow in Chrome: new episode → add a panel (undo and redo it) → two prompts → render panel 2,
queue panel 1 → edit panel 1's prompt while it was queued and save: the late result stayed "late,
kept" and the panel showed stale with the edit → render again → Accept. Typed a line, turned on its
tail and dragged the balloon and the tip, saved: no job was created. Exported page 1, then
changed panel 1's focus: the panel stayed accepted and the export became stale. Sized panel 2 from
the keyboard (height 40 %), saved: panel 2 stale, its image kept. Started panel 2's render and
killed the backend mid-job; after the restart the run read `failed · interrupted`, the old image
still on the panel. Keyboard: Enter on the object list selects, Shift+Up moves 5 %, Ctrl+Z undoes,
Escape clears. A second window saving the title gave the first a conflict with the title
difference; Load theirs, Restore it, Save and Keep mine each did what they say.

Second pass, after the user asked whether everything seen was right. Three gaps from the first
pass were closed and one bug found by looking at the exports:

- After a failed or cancelled rerun the badge said only `failed`, hiding that the image on the
  panel was older than its frame; it now reads `cancelled · stale` (seen on the canvas, in the list
  and as `Cancelled · image stale` in the inspector).
- Badges followed only the saved document; an unsaved prompt edit now turns the accepted panel
  `stale` as it is typed, and Undo turns it back to `accepted`.
- The cancel row showed "Rendering 0%" for up to a minute after ✕; it now shows `cancelling`
  at once and after a reload, until the job stops.
- Crop, checked on exported PNGs of a narrow frame (30 % × 40 %) over a wide image: cover with
  focus X 0 and 100 showed the image's left and right ends, matching the canvas. Contain with
  focus Y 0 put the image at the bottom of the frame; the placement had centred the focal point
  and clamped, which inverts for contain, and the first pass had adjusted its unit test to that
  output. Fixed as above; focus Y 0 and 100 now put it at the top and the bottom, canvas and export
  alike.

Tests after the second pass: backend 346 passed (32 in `test_comic.py`, including the preview
hashes and the cancelling → cancelled · stale sequence); frontend `doc.test.ts` 35 passed.

### Review (PR #22, three rounds)

- Round 1: a phase 1 box narrower than `MIN_SIDE`, and a phase 1 run still running whose job row
  was gone, each aborted backend startup in `recover`; `_upgrade` now widens the box in place
  and `_recover` fails a run with no planned step. Found alongside: the frame validator refused
  2 % frames at 2835 of 9800 four-decimal positions by float error; it allows 1e-9. Delete panel
  could leave more lines than the remaining panels allow; by the user's choice empty lines go
  with the panel, and written ones block the delete with a note.
- Round 2: a preview's hash kept an edited panel shown accepted until the next preview, or for
  good when the preview failed; `doc.draftHash` uses a preview hash only for the prompt and frame
  it was made from.
- Round 3: no new findings.

Final: backend 347 passed, frontend 37 passed. Live, on the scratch data dir: a phase 1 episode
with a 0.01-wide frame and an orphaned run opened after startup as a 2 % frame and "Failed: the
job is gone"; Delete panel dropped an empty line, and was disabled with its note when all lines
were written; with the preview failing, an edited accepted panel read stale.
