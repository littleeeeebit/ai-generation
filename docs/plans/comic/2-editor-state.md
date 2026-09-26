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
