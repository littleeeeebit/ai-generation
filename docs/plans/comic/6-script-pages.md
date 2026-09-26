# Phase 6 — Beats to page split

Goal: turn accepted beats into an editable, exact-length sequence of RTL pages with explicit page-turn intent.

Prerequisite: [Phase 5](5-script-beats.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Second of three LLM calls; a review gate after page split; 1–16 pages, default 4; left/right awareness without spreads; fixed B5 ratio.

## Verified facts (2026-09-27)

- The [overview](0-overview.md) fixes an explicit RTL parity convention: page 1 is left, odd pages end before a turn. This is a product convention, not inferred from dataset coordinates.
- [engine/llm.py](../../../backend/studio/engine/llm.py) supplies the transports reused by phase 5; no image generation is needed for page splitting.

## Scope

In: Page-assignment schema, complete beat coverage, panel-count intent, turn metadata and the second script gate.

Out: Panel-level prompts/dialogue until phase 7; physical book imposition, covers and spreads.

## Repository changes

```text
backend/studio/comic/script.py       PageSplit schema and prompt
backend/studio/recipes/comic.py      comic.pages
backend/studio/comic/service.py      page split acceptance
frontend/src/comic/ScriptEditor.tsx  page cards and JSON edit
backend/tests/test_comic_script.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Specify an exact partition

Each requested page has index, side, beat references, summary, target panel count (1–8), emphasis hint and optional turn hook. Every accepted beat appears on at least one page. A beat may span adjacent pages only when explicitly marked continued; no unknown or backwards references. Derive side server-side and validate model output against it.

### 2. Make the second call

Send accepted beats, page count, selected cast/location summaries and the exact page schema. Ask for a hook on odd pages except the final page. This is narrative intent, not a mandatory cliffhanger or a second spread layout. One repair retry follows the phase-5 policy; do not silently add or remove pages to repair a response.

### 3. Review and edit assignments

Display pages in reading sequence, with side and turn labels. Allow editing summary, target panel count and beat assignment by form or JSON. Validate the whole split before accepting. Keep page UUIDs when editing content or reordering existing pages; new pages get new IDs. Updating page count invalidates the split and downstream work, with an affected-page preview.

### 4. Preserve manual output

Accepted split creates page scaffolds but does not overwrite existing rendered pages without explicit replacement. Store superseded page documents in a bounded previous-revision snapshot or retain their assets in run history, so replacement is recoverable. The phase-2 undo surface handles the local edit; persistent prior run outputs remain available.

## Request, response and stored shapes

```text
PageSplit {pages:[{id, index, side:left|right, beat_ids:[],
  continued_beat_ids:[], summary, target_panel_count:1..8,
  emphasis_hint, turn_hook?}]}
POST /comics/{id}/runs {expected_revision, request_id, stage:"pages"}
POST /comics/{id}/stages/pages/accept {expected_revision, run_id, input_hash}
```

The model emits page indices and beat keys; the server derives UUIDs and parity. Response is a queued run envelope, then the canonical stored split.

## Checks

### Automated

Test exact counts 1/4/16, missing/duplicate/nonadjacent beat assignments, unknown references, incorrect parity and invalid panel counts. Assert retry does not change the requested length. Changing a summary invalidates panels but does not mutate unrelated episode settings.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Generate a 4-page split from scratch beats, inspect the left/right and odd-page hook labels, edit one assignment and panel count, Accept, reload and inspect. Enter an invalid missing-beat JSON draft and confirm field errors prevent acceptance. Use a one-page manual split to confirm the final page does not demand a turn hook.

## Exit criteria

Every accepted beat has a valid place in exactly the requested page sequence. The user can edit and accept page splitting independently of panel scripting.

## Risks

Narrative pacing remains subjective; the editable gate owns that judgment. Parity must be kept consistent across layout order, page navigation and export rather than reversed again in later phases.
