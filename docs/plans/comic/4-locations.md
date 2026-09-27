# Phase 4 — Location sheets and render snapshots

Goal: reuse location sheets and stable cast/location snapshots across an episode’s panel renders.

Prerequisite: [Phase 3](3-lettering.md). The [overview](0-overview.md) defines shared persistence, privacy and verification contracts.

## Decisions this phase rests on

Locations contain tags and LoRAs with human reference images; leads use character sheets; extras are episode-local tags; snapshots reproduce old renders after sheets change.

## Verified facts (2026-09-27)

- [cast.py](../../../backend/studio/pipelines/cast.py) already resolves character tags and LoRAs. [Store](../../../backend/studio/jobs/store.py) has Character CRUD patterns.
- [Anima requests](../../../backend/studio/pipelines/anima_base.py) accept up to three leads and existing LoRA validation. Location images must not enter Anima conditioning.

## Scope

In: Location CRUD in Comics, scene bindings, validated LoRA merging and immutable render snapshots for existing character/location data.

Out: LLM-created extras until phase 7; location LoRA training; image-reference conditioning.

## Repository changes

```text
backend/studio/jobs/store.py         Location table and CRUD
backend/studio/comic/models.py       scene bindings and snapshots
backend/studio/comic/prompts.py      resolve leads/location/scene
backend/studio/api/comic.py          /locations and binding endpoints
backend/studio/recipes/comic.py      use resolved requests
frontend/src/comic/Locations.tsx     sheets and selector
frontend/src/comic/EpisodeEditor.tsx scene inspector
backend/tests/test_comic_prompts.py
```

Paths below existing directories are additions unless described as changes. Reuse the preceding phase’s modules rather than introducing parallel services.

## Work items

### 1. Add the smallest sheet model

Mirror Character CRUD with unique trimmed location name, tags, Anima LoRAs, up to nine image reference IDs and note. Reference IDs must exist and be images; deletion removes only the sheet. List deleted/missing references as warnings without deleting rendered episode data. A scene names a location and stable lighting/time-of-day tags.

### 2. Resolve once per run

Capture selected character rows and location content under one store read, plus their hashes, when forming the queued run snapshot. Resolve prompt layers in order: explicit panel tags, lead identity tags, extra tags when available, location tags, scene lighting, shot/action. Preserve existing weighted syntax. Merge exact LoRA names with explicit > lead order > location precedence and validate count/strength/family. A later sheet edit does not mutate a queued snapshot.

### 3. Prevent double application

Pass fully resolved prompt and LoRAs to inline Anima calls with `characters: []`; retain lead IDs and sheet content in comic metadata for provenance. Expansion, introduced into this path where used, receives locked merged identity/location tags. Phase 8 adds the final monochrome transformation after expansion. Missing sheets at initial resolution fail clearly; deleted sheets after resolution do not break replay of saved concrete params.

### 4. Bind and refresh in the editor

Location management lives within Comics and scene selection. Show references for the person only. Offer explicit Refresh sheet snapshot with a stale preview listing affected panels; acceptance invalidates those renders and continuation descendants. Never silently refresh a saved episode on open.

## Request, response and stored shapes

```text
Location {id, name, tags, loras:{anima:[LoraRef]}, references:[artifact_id], note}
Scene {id, location_id?, lighting_tags, time_tags}
RenderSnapshot {version, leads:[{id,hash,tags,loras}], location?, extras:[],
  prompt, negative_prompt, loras, seed, controls:[], source_id?, hash}
POST /locations; PATCH /locations/{id}; DELETE /locations/{id}
POST /comics/{id}/refresh-sheets {expected_revision, scene_ids?, lead_ids?}
```

Return resolved warnings and affected panel IDs before committing a refresh.

## Checks

### Automated

Synthetic sheets cover duplicate LoRAs, precedence, missing family, more than eight merged LoRAs, more than three leads, missing references and concurrent sheet edits. Assert concrete requests contain each tag once and no location reference image. Replay remains stable after deleting a source sheet.

### Live in the app

Use the scratch app and agent-authored data under the overview’s verification contract. Create a scratch café location with agent-written tags, bind two panels and select a scratch character. Render both, change location lighting/tags, reopen the episode and confirm old images remain current until explicit Refresh. Refresh and rerender only affected panels. Inspect resolved parameter summaries without opening real LoRA metadata.

## Exit criteria

Location sheets are usable through the frontend and render requests are deterministic snapshots. Reference images stay human-only; stale sheet changes are explicit.

## Risks

Existing cast resolution at both submit and execution can duplicate tags unless comic requests clear character IDs after snapshotting. Missing external LoRA files can still block replay and must report the exact missing reference.

## Outcome (2026-09-27)

### As built

| Item | What it is |
| --- | --- |
| Location sheet | `location` table beside `character`, `/locations` GET/POST/PATCH/DELETE in `api/comic.py`: unique trimmed name (409), tags, `loras: {anima: [LoraRef]}` validated as a request's, up to 9 references (each must exist and be an image), note. Deleting removes only the row. The list and the editor carry warnings: a removed LoRA file, a deleted reference |
| Sheet ids | Both sheet tables are `AUTOINCREMENT`, so a deleted sheet's id is never handed to a new one (an episode's copies are keyed by id). A table from before this phase is rebuilt in place at startup, rows kept |
| Scenes and leads | `Script {scenes ≤ 32, sheets}` in the episode's `script_json`. `Scene {id, location_id?, lighting_tags, time_tags}`; a panel has `leads` (≤ 3 character ids, no repeats) and `scene_id?` |
| Sheet copies | The first save that names a sheet copies it into the episode (`Sheet {id, name, tags, loras, hash}`); the copy changes only through `POST /comics/{id}/refresh-sheets`. Opening, previewing or saving never re-reads a sheet it already holds. A missing sheet at binding is refused (`character #N does not exist`) |
| Resolution | `comic/prompts.py`: panel prompt → lead tags in lead order → location tags → scene lighting → time of day; a top-level comma split keeps weighted groups and escapes whole, `tags.normalise` removes repeats. A panel with nothing bound keeps its prompt verbatim, so its input hash is unchanged from phase 3. LoRAs: leads in order, then the location; the first of a name wins; more than 8 merged is refused before the queue, naming the sheets |
| Run snapshot | `start_render` resolves once and stores `run.snapshot {version, leads, location, scene, extras: [], prompt, negative_prompt, loras, seed, controls: [], source_id: null, hash}`; the queued `t2i.anima` request is that prompt and those LoRAs with `characters: []` and no references. Replay reads the stored request, so deleting a sheet does not touch it |
| Input hash | Covers the resolved prompt, plus the LoRAs when any; a sheet or scene edit that reaches a panel's request stales it, any other does not |
| Refresh | `refresh-sheets {expected_revision, scene_ids?, lead_ids?, apply}`: without `apply` it returns the changes (`tags or LoRAs` vs `name only`), warnings and affected panels and writes nothing; with it, a revision check (409) and one write. A deleted sheet warns and keeps its copy |
| Preview | `/comics/{id}/preview` takes the draft's `scenes` and returns `resolved` per panel (prompt and LoRAs, or the error), bound into a copy that is never stored |
| Frontend | Comics gets `Episodes · Locations`. `Locations.tsx`: the card grid and a sheet editor mirroring Characters. Episode editor: Scenes and "Sheets, as the episode keeps them" (live state `changed` / `deleted`) in the left column; a scene inspector (location, reference thumbs for the person, the tags the render gets, lighting, time, Delete scene); in the panel inspector a Scene select, lead chips and "Renders with"; the refresh review in the inspector |

`recipes/comic.py` did not change: it runs the `image` request `start_render` hands it, which is now
the resolved one.

### Measured in the app

Scratch data dir under the session scratchpad, backend on 8766, Vite on 5173. The two LoRAs were
synthetic zero-delta files at Anima's real layer shapes (`cafe_light`, `aoi_style`); every tag and
prompt written by the agent.

| Item | Value |
| --- | --- |
| Panel render, 1 lead + location, 2 LoRAs | 48 s first (model load), then 29–37 s; 6 renders |
| Peak VRAM during a render | 9133 / 10240 MiB |

Flow in Chrome: "Scratch café" (tags, one reference, `cafe_light`) and the character "Scratch Aoi"
(`aoi_style`) made in the UI. An episode with one scene at the café (`window light, soft
lighting`, `afternoon`) and two panels, panel 1 with Aoi as lead, panel 2 `no humans`. "Renders
with" showed the layered prompt and both LoRAs before the first save; both panels rendered
("to review"). The café's tags gained `rain, rain on window, night`; after reopening, both panels
stayed "to review" and the sheet read `changed`. The review listed page 1 panels 1 and 2; Refresh
staled both; both rerendered as a rainy night café. Then Aoi gained `round glasses`: the review
listed panel 1 only, panel 2 stayed "to review", and only panel 1 rerendered (glasses drawn). A
rename was `name only` with no panel to render again. Deleting the café in Locations turned it
`deleted`; the review warned the episode keeps its copy, and panel 2 rerendered from it. Scene
edits staled their panels while unsaved, and undo restored them. Parameters were checked through
"Renders with" and the stored snapshot, never through LoRA metadata.

Found and fixed during the run:
- After an applied refresh the editor kept "to review" because the draft hash of an unchanged draft
  was reused. The preview is now keyed on the sheet copies' hashes too.
- SQLite handed a deleted location's id to the next new one, so the scene showed "Scratch park" and a
  refresh would have swapped a different place in. Fixed with `AUTOINCREMENT` (and the
  migration), and a scene now shows its copy's name first.
- The synthetic LoRAs first had toy shapes and failed the load. They were rebuilt at real shapes
  (a test-data problem, not a product one).

Tests: backend 387 passed (`test_comic_prompts.py` 15: layer order and single tags with weights
kept, verbatim prompts, LoRA precedence, location CRUD and warnings, the request having no characters
or references, refresh waiting and staling, refresh by scene, replay after deleting sheets, missing
sheets and scenes, a fourth or repeated lead, more than 8 LoRAs, a missing family and a removed file,
draft preview, scene staling, id reuse and the table rebuild); frontend 38 passed.

### Deliberate cuts

- Panels have no explicit LoRAs yet, so precedence is lead > location. The panel prompt is both
  the explicit tags and the shot/action, and it leads the prompt.
- `extras` is always `[]` until phase 7. Continuation descendants arrive with continuity in
  phase 14, so a refresh stales only the panels themselves.
- Expansion is not in the comic render path yet, so it gets no locked tags.
- Sheet copies are never pruned when the last scene or lead stops using them. Refresh needs them,
  and a copy is a few hundred bytes.

### Review (PR #24, two rounds)

- Round 1: the AUTOINCREMENT rebuild ran rename, create and copy as separately committed
  steps (pysqlite commits each DDL on its own), so a start stopped between them would hide the
  sheets in `<name>_old`. It is now one explicit transaction on a plain sqlite3 connection; a
  copy that fails leaves the old table whole. And a sheet edited between the refresh review and
  apply was written unseen: the review now returns a digest of the copies it would write, and
  apply must send it back (409 otherwise). Live: an edit from another client during the review
  made apply say "a sheet changed after the review; review the refresh again"; a second review
  applied it.
- Round 2: no new findings, merge allowed.

Final: backend 388 passed (`test_comic_prompts.py` 16), frontend 38 passed.
