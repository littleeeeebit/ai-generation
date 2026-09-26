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
