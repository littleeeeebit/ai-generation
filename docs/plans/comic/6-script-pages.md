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

## Outcome (2026-09-27)

### As built

| Item | What it is |
| --- | --- |
| Split schema | `models.SplitPage {id, index, side, beat_ids (1–15, unique), continued_beat_ids (at most one, within beat_ids), summary, target_panel_count (1–8), emphasis_hint, turn_hook}` and `PageSplit {version: 1, pages (1–16), source_snapshot_hash}` on `Script.page_split`. `PageSplit` checks index = position, side = parity (index 0 left), a hook only where `models.turns(i, n)` (a left page before the last), unique ids. A blank hook is `null` |
| Partition check | `script.check(split, beat order)`: every beat on a page, in order, on more pages only across consecutive ones, each later page starting with it and marking it continued, the one before ending with it (a big moment may run over several pages); unknown ids refused. Reasons are field paths (`pages.3.beat_ids: …`, `pages: beat 6 is on no page`) |
| Model call | `script.generate` is the shared one-repair runner for beats and the split. `page_messages` sends the accepted beats (`b1`… with scene hint, purpose, cast names), the leads from the beats' cast, the bound locations and a page list ("Page 1: left, ends before a page turn", "Page 2: right, turn_hook null", "Page 4: right, the last page, turn_hook null"). `build_split` refuses a wrong page count, numbering or side and unknown keys, never adds or drops a page, gives page i the episode's page i id and new ids past them |
| `comic.pages` | `ComicPages(ComicBeats)` in `recipes/comic.py`: the same queued JSON-only job, local offload and `free_gpu`, repair and usage record, stage `pages` |
| Stage state | `script.pages {run_id, accepted {hash, beats, revision}, replaced, removed}`. The split is accepted only while its hash and the beats' hash at acceptance both still match, so a beats edit sends it back to review. A result after the beats changed is `stale`. `replaced` works as for beats (up to 10) |
| Accept | `service.split_plan`: a page the split keeps stays as it is when it holds work (`service.worked`: anything that differs from what a new page or panel gets, ids and frames aside, so a crop, an emotion on an empty line, a moved bubble or a restyled sound count) or already has the target panel count; otherwise it becomes `models.scaffold` (rows of two, right to left, an odd last panel spanning the row). New pages are scaffolds. Removing a page with work needs its id in `replace` (409 otherwise); removed edited pages go to `removed` (up to 5) |
| API | `POST /comics/{id}/runs` `stage: pages, input {page_count, provider, model}` (422 without accepted beats); `PUT /comics/{id}/page-split` (422 with field paths); `POST /comics/{id}/stages/pages/accept {…, replace}`; `POST /comics/{id}/removed-pages/{removed_id}/restore` appends the page and renumbers index and side. `EpisodeDoc.script` gains `split`, `split_hash`, `split_status`, `split_edited`, `split_run`, `split_replaced`, `split_errors`, `split_plan`, `split_removed` |
| Frontend | `ScriptEditor.tsx`: `Beats · Page split` stage switch, both mounted; the shared `useStage` hook and `RunRow`, `ReplacedList`, `DocHeader`, `SaveBar` serve both stages. `PagesStage`: page count with the affected-page note, `LlmPicker`, Generate, Write by hand (every beat placed, in order, on the episode's page ids), the run row, replaced splits, removed pages with Put back, and `SplitCards` (panel count, summary, beat chips with automatic carry-over, beat summaries, emphasis and hook lines) or JSON |
| Rebase | `doc.rebase` takes the server document when the draft has no edits of its own, so an accepted split rewriting the pages no longer reports a false conflict in an untouched Pages view |

### Measured in the app

Scratch data dir under the session scratchpad, backend on 8765, Vite on 5173. Sheets "Scratch
Sua", "Scratch Minho" and "Scratch cafe", episodes "Scratch rain" (4 pages) and "Scratch one page",
and every situation and hand edit written by the agent.

| Run | Result |
| --- | --- |
| Gemini `gemini-3.5-flash-lite`, 6 accepted beats, 4 pages | 4 pages in 2.8 s, hooks on pages 1 and 3 only, sides left/right/left/right |
| Gemini, 3 pages over the 4-page episode | 3 pages in 2.3 s; the note "leaves out page 4" and "Accept, removing page 4" |
| Local Gemma-4-E4B Q4_K_M, 4 pages, before the page list said "turn_hook null" | Failed after one repair: both answers hooked page 2, a right page; peak VRAM 5.75 GiB, Ollama `/api/ps` empty afterwards |
| The same, after | 4 pages in 9.9 s, one call, hooks on pages 1 and 3 only; peak VRAM 5.61 GiB over a 1.40 GiB desktop baseline, Ollama empty afterwards |

Flow in Chrome: Script → Page split → Generate; in the list, beat 2 pressed on page 2 (carried
over from page 1) and page 2 set to 5 panels; Save (the generated draft went to Replaced page
splits); Accept made pages with 3/5/2/3 frames, panel 1 top right; reload: still accepted. JSON:
an empty `beat_ids` gave `pages.3.beat_ids: List should have at least 1 item`, a dropped beat
gave `beat 6 is on no page`; Accept hidden, Revert restored. Page 4 given a prompt, a 3-page split
accepted with "Accept, removing page 4": 3 pages; Put back returned page 4 with its prompt. A
one-page episode: hand-written beats, Write by hand gave "left · last page" with no hook line;
summary and 2 panels set, saved and accepted; Pages showed 2 frames. A replaced split's Open
loaded it into JSON as unsaved (Accept hidden); Revert returned to the stored split. 400px
same-origin iframe: `scrollWidth` 396 = its width in List and JSON.

Found and fixed during the run:
- Accepting the split made the untouched Pages view report "saved elsewhere", where Keep mine
  would have overwritten the new pages: `rebase` now takes the server document for a clean draft.
- The Save bar appeared on the first card edit and shifted the cards under the pointer; it now
  shows whenever a split exists.
- Error paths came as `split.pages…` from the partition check and `pages…` from pydantic; both are
  now `pages…`.
- The local model put a hook on a right page twice; the page list now says `turn_hook null` on
  every page without a turn, and the next local run passed first time.

Tests: `test_comic_script.py` 18 (6 new: counts 1/4/16, missing, repeated, backwards and
non-adjacent beats, unknown keys, wrong parity, hooks and panel counts refused; page ids kept and
scaffolds made; a repair keeping the length; a split or beats edit sending the split back to
review with field paths while title, settings, pages and scenes stay; edited pages removed only
when named and put back; a split result after a beats change stale). Backend 406 passed; frontend
`tsc -b` clean, `npm test` 39 passed. Ruff: the touched files pass (the 43 findings elsewhere are
on main unchanged).

Review round 1 (PR #26):
- `worked` listed kinds of work and missed some: a page whose only change was a moved bubble on a
  blank line lost it to a re-frame without confirmation. It now compares every element with
  what the app makes (`blank_page`, an empty panel). Live: a fresh 1-page episode read "re-frames
  page 1"; after dragging its bubble and saving, "adds pages 2, 3 as empty frames" only, and after
  Accept page 1 kept the bubble at 28.9 / 33.9 while page 3 had its 2 frames.
- Write by hand left page 1 empty with more pages than beats. `handSplit` (now in `split.ts`,
  tested over 1–15 beats × 1–16 pages) gives each page one beat then, carrying it over. Live: 2
  beats over 3 pages saved at once with summaries filled.
- A beat on more than two consecutive pages was accepted while the docstring, the prompt and the
  error said two pages at most. The plan allows a beat to span adjacent pages, and a count above
  twice the beats needs it, so the rule stays and the wording now says consecutive pages; a test
  holds a three-page run and refuses a gap.

Review round 2: `worked` compared each element with the app's but not how many there were, so a
second sound left at its defaults was lost to a re-frame. It now also counts: a new page has at
most one bubble (one per line) and one sound, and its line sits in the first panel. Mutation:
each of the seven clauses, dropped in turn, fails the test. Live: a fresh page with a second
sound added through Sounds + and saved (rev 2), then a 1-page split of 4 panels: the note read
"Accepting keeps every page as it is", and after Accept (rev 6) page 1 still had both sounds and
its one panel.

Review round 3: no new findings, merge allowed. Gate after it: backend 407 passed, frontend
`npm test` 40 passed, `tsc -b` clean.

### Deliberate cuts

- Emphasis and the turn hook are read in the list and edited in JSON; the plan asks for summary,
  panel count and assignment by form.
- Put back appends the page after the last one and does not touch the split; the split and the
  page list can then disagree in length until the split is regenerated or edited, and the split
  reads as it was.
- Frames alone are not counted as work, so a page whose only change is its frames can be
  re-framed by an accepted split, and its previous frames are not kept. The Accept note names
  every page it re-frames before the click.
- A page is kept rather than re-framed when it already has the target panel count, even if the
  split's summary changed; phase 7 writes the panel script into those frames.
